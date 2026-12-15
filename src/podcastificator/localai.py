"""First run: ask once whether to set up the local AI (Ollama + contentorder.MODEL) and install it on yes.

The answer is kept in ~/.config/podcastificator/local-ai. The web UI's Settings view runs the setup again (start()).
In the Flatpak, Ollama is the official release, downloaded into the app's data folder (fetch()), as Alpaca does.
"""

from __future__ import annotations

import atexit
import os
import platform
import socket
import shutil
import subprocess
import sys
import tarfile
import threading
import time
import urllib.request
from pathlib import Path

from . import aiprovider, contentorder

MARKER = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "podcastificator" / "local-ai"
FLATPAK = bool(os.environ.get("FLATPAK_ID"))
# Where fetch() puts Ollama: the Flatpak's own data folder (~/.var/app/<id>/data/ollama).
OWN = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "ollama"
RELEASE = "https://github.com/ollama/ollama/releases/latest/download/ollama-linux-{arch}.tar.zst"


def first_run(confirm, log=print, run=subprocess.run) -> None:
    """Ask on an interactive first run; on yes install Ollama, start it and pull the model."""
    if MARKER.exists() or not sys.stdin.isatty():
        return
    if not confirm(f"Use the local AI features? This installs Ollama and the {contentorder.MODEL} model (~2 GB)."):
        _save("no")
        log("Skipped. Turn it on later in Settings (podcastificator web).")
        return
    try:
        install(log, run)
    except (OSError, subprocess.CalledProcessError, RuntimeError) as e:
        log(f"Local AI setup failed ({e}); you will be asked again next run.")
        return
    _save("yes")
    log(f"Local AI ready: {contentorder.MODEL} via Ollama.")


NOT_RUNNING = "ollama not running (ollama serve)"


def startable(reason: str | None) -> bool:
    """True when the only thing missing is a running Ollama, which ensure() can start."""
    return reason == NOT_RUNNING and bool(binary())


def binary() -> str | None:
    """The `ollama` on PATH, else the one fetch() downloaded."""
    own = OWN / "bin/ollama"
    return shutil.which("ollama") or (str(own) if own.is_file() else None)


PROC: subprocess.Popen | None = None   # our own `ollama serve`, stopped by stop() and when podcastificator exits


def models_dir() -> Path | None:
    """A models folder that already holds contentorder.MODEL: OLLAMA_MODELS, the user's, or a system service's
    (dnf: /var/lib/ollama, install.sh: /usr/share/ollama). None: the default ~/.ollama/models, where pull goes."""
    name, _, tag = contentorder.MODEL.partition(":")
    for d in (os.environ.get("OLLAMA_MODELS"), Path.home() / ".ollama/models", "/var/lib/ollama/.ollama/models",
              "/usr/share/ollama/.ollama/models"):
        try:
            if d and (Path(d) / "manifests/registry.ollama.ai/library" / name / (tag or "latest")).is_file() \
                    and os.access(Path(d) / "blobs", os.R_OK | os.X_OK):
                return Path(d)
        except OSError:   # a service's folder we may not read
            pass
    return None


def _env() -> dict:
    """Points `ollama` at our instance (contentorder.OLLAMA), on the models already downloaded when there are some."""
    env = {**os.environ, "OLLAMA_HOST": contentorder.OLLAMA.split("://")[-1]}
    if d := models_dir():
        env["OLLAMA_MODELS"] = str(d)
        if not os.access(d, os.W_OK):
            env["OLLAMA_NOPRUNE"] = "1"   # another user's folder: read it, never clean it up
    elif FLATPAK:
        env["OLLAMA_MODELS"] = str(OWN / "models")   # the sandbox cannot write ~/.ollama
    return env


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def serve(log=print) -> None:
    global PROC
    if not os.environ.get("PODCASTIFICATOR_OLLAMA"):
        # shortcut: the port is free when picked but could be taken before ollama binds it; serve then fails once
        contentorder.OLLAMA = f"http://127.0.0.1:{_free_port()}"
    log("Starting ollama serve...")
    PROC = subprocess.Popen([binary() or "ollama", "serve"], env=_env(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            start_new_session=True)   # own session: Ctrl+C reaches podcastificator, which then stops it
    for _ in range(30):
        time.sleep(1)
        if PROC.poll() is not None:
            raise RuntimeError(f"ollama serve exited with {PROC.returncode}")
        if contentorder.llm_unavailable() != NOT_RUNNING:
            return
    stop()
    raise RuntimeError("ollama serve did not start")


def ensure(log=print) -> str | None:
    """Why the AI provider cannot answer, after starting Ollama when it is the provider and is installed but not
    running; None when ready. A cloud provider needs no start."""
    reason = contentorder.llm_unavailable()
    if startable(reason):
        serve(log)
        reason = contentorder.llm_unavailable()
    return reason


def stop() -> None:
    """Stop our `ollama serve`, if it runs; any other Ollama on the machine is left alone."""
    if PROC is not None and PROC.poll() is None:
        PROC.terminate()
        try:
            PROC.wait(10)
        except subprocess.TimeoutExpired:
            PROC.kill()
            PROC.wait()
    if not os.environ.get("PODCASTIFICATOR_OLLAMA"):
        contentorder.OLLAMA = None   # the next ensure() starts a fresh one


atexit.register(stop)


def _unzstd(raw):
    from compression import zstd   # Python 3.14, which the Flatpak runtime has
    return zstd.ZstdFile(raw)


class _Progress:
    """Reads through to raw, logging every 10% of total."""

    def __init__(self, raw, total: int, log):
        self.raw, self.total, self.log, self.done, self.shown = raw, total, log, 0, 0

    def read(self, n=-1):
        chunk = self.raw.read(n)
        self.done += len(chunk)
        if self.total and (pct := self.done * 100 // self.total // 10 * 10) > self.shown:
            self.shown = pct
            self.log(f"Downloading Ollama... {pct}%")
        return chunk


def fetch(log=print, url: str | None = None, unzstd=_unzstd) -> Path:
    """Download the official Ollama release into OWN, unpacking as it streams (no 1.7 GB file on disk first)."""
    arch = {"x86_64": "amd64", "aarch64": "arm64"}.get(platform.machine(), platform.machine())
    url = url or RELEASE.format(arch=arch)
    tmp = OWN.with_name(OWN.name + ".part")
    shutil.rmtree(tmp, ignore_errors=True)
    log(f"Downloading Ollama from {url}")
    with urllib.request.urlopen(url) as r:
        stream = unzstd(_Progress(r, int(r.headers.get("Content-Length") or 0), log))
        with tarfile.open(fileobj=stream, mode="r|") as tar:
            tar.extractall(tmp, filter="data")
    if not (tmp / "bin/ollama").is_file():
        shutil.rmtree(tmp, ignore_errors=True)
        raise RuntimeError(f"no bin/ollama in {url}")
    (tmp / "bin/ollama").chmod(0o755)
    if (OWN / "models").is_dir():   # keep the models already pulled
        (OWN / "models").rename(tmp / "models")
    shutil.rmtree(OWN, ignore_errors=True)
    tmp.rename(OWN)
    return OWN / "bin/ollama"


def install(log=print, run=subprocess.run) -> None:
    if not binary():
        log("Installing Ollama...")
        if FLATPAK:
            fetch(log)
        elif shutil.which("dnf"):
            run(["sudo", "dnf", "install", "-y", "ollama"], check=True)
        else:
            run(["sh", "-c", "curl -fsSL https://ollama.com/install.sh | sh"], check=True)
    if contentorder.llm_unavailable() == NOT_RUNNING:
        serve(log)
    if contentorder.llm_unavailable():
        log(f"Downloading {contentorder.MODEL}...")
        run([binary() or "ollama", "pull", contentorder.MODEL], check=True, env=_env())


def _save(answer: str) -> None:
    MARKER.parent.mkdir(parents=True, exist_ok=True)
    MARKER.write_text(answer + "\n")


JOB: dict = {"running": False, "log": [], "error": ""}   # the one web-started setup


def status() -> dict:
    """The local AI's setup, whichever provider the AI features use."""
    reason = contentorder.llm_unavailable() if aiprovider.provider() == "ollama" else contentorder.ollama_unavailable()
    return {"model": contentorder.model_label(), "ollamaModel": contentorder.MODEL, "answer": MARKER.read_text().strip() if MARKER.exists() else None,
            "ready": reason is None, "reason": reason, **JOB, "log": list(JOB["log"])}


def start() -> dict:
    """Run the setup in a thread; a second call while it runs does nothing."""
    if not JOB["running"]:
        first = [] if FLATPAK else ["sudo may ask for your password in the terminal running podcastificator web."]
        JOB.update(running=True, log=first, error="")

        def run():
            try:
                install(JOB["log"].append)
                _save("yes")
                JOB["log"].append("Done.")
            except (OSError, subprocess.CalledProcessError, RuntimeError) as e:
                JOB["error"] = str(e)
            finally:
                JOB["running"] = False

        started = status()   # snapshot first: a fast install would otherwise report running=False
        threading.Thread(target=run, daemon=True).start()
        return started
    return status()
