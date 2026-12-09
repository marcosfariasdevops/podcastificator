"""First run: ask once whether to set up the local AI (Ollama + contentorder.MODEL) and install it on yes.

The answer is kept in ~/.config/podcastificator/local-ai. The web UI's Settings view runs the setup again (start()).
"""

from __future__ import annotations

import atexit
import os
import socket
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import contentorder

MARKER = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "podcastificator" / "local-ai"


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
    return reason == NOT_RUNNING and bool(shutil.which("ollama"))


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
    PROC = subprocess.Popen(["ollama", "serve"], env=_env(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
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
    """Why the local AI cannot run, after starting Ollama when it is installed but not running; None when ready."""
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


def install(log=print, run=subprocess.run) -> None:
    if not shutil.which("ollama"):
        log("Installing Ollama...")
        if shutil.which("dnf"):
            run(["sudo", "dnf", "install", "-y", "ollama"], check=True)
        else:
            run(["sh", "-c", "curl -fsSL https://ollama.com/install.sh | sh"], check=True)
    if contentorder.llm_unavailable() == NOT_RUNNING:
        serve(log)
    if contentorder.llm_unavailable():
        log(f"Downloading {contentorder.MODEL}...")
        run(["ollama", "pull", contentorder.MODEL], check=True, env=_env())


def _save(answer: str) -> None:
    MARKER.parent.mkdir(parents=True, exist_ok=True)
    MARKER.write_text(answer + "\n")


JOB: dict = {"running": False, "log": [], "error": ""}   # the one web-started setup


def status() -> dict:
    reason = contentorder.llm_unavailable()
    return {"model": contentorder.MODEL, "answer": MARKER.read_text().strip() if MARKER.exists() else None,
            "ready": reason is None, "reason": reason, **JOB, "log": list(JOB["log"])}


def start() -> dict:
    """Run the setup in a thread; a second call while it runs does nothing."""
    if not JOB["running"]:
        JOB.update(running=True, log=["sudo may ask for your password in the terminal running podcastificator web."], error="")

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
