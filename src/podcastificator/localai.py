"""First run: ask once whether to set up the local AI (Ollama + contentorder.MODEL) and install it on yes.

The answer is kept in settings.json (settings.local_ai). The web UI's Settings view runs the setup again (start()).
In the Flatpak, Ollama is the official release, downloaded into the app's data folder (fetch()), as Alpaca does.
"""

from __future__ import annotations

import atexit
import json
import os
import platform
import re
import socket
import shutil
import subprocess
import sys
import tarfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import aiprovider, contentorder, settings

FLATPAK = bool(os.environ.get("FLATPAK_ID"))
# Where fetch() puts Ollama: the Flatpak's own data folder (~/.var/app/<id>/data/ollama).
OWN = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "ollama"
RELEASE = "https://github.com/ollama/ollama/releases/latest/download/ollama-linux-{arch}.tar.zst"


def first_run(confirm, log=print, run=subprocess.run) -> None:
    """Ask on an interactive first run; on yes install Ollama, start it and pull the model."""
    if not settings.ai_enabled() or settings.get("local_ai") or not sys.stdin.isatty():
        return
    if not confirm(f"Use the local AI features? This installs Ollama and the {contentorder.model()} model (~2 GB)."):
        _save("no")
        log("Skipped. Turn it on later in Settings (podcastificator web).")
        return
    try:
        install(log, run)
    except (OSError, subprocess.CalledProcessError, RuntimeError) as e:
        log(f"Local AI setup failed ({e}); you will be asked again next run.")
        return
    _save("yes")
    log(f"Local AI ready: {contentorder.model()} via Ollama.")


NOT_RUNNING = "ollama not running (ollama serve)"


def startable(reason: str | None) -> bool:
    """True when the only thing missing is a running Ollama, which ensure() can start."""
    return reason == NOT_RUNNING and bool(binary()) and contentorder.own_instance()


def binary() -> str | None:
    """The `ollama` on PATH, else the one fetch() downloaded."""
    own = OWN / "bin/ollama"
    return shutil.which("ollama") or (str(own) if own.is_file() else None)


PROC: subprocess.Popen | None = None   # our own `ollama serve`, stopped by stop() and when podcastificator exits


def models_dir() -> Path | None:
    """A models folder that already holds the model in use: OLLAMA_MODELS, the user's, or a system service's
    (dnf: /var/lib/ollama, install.sh: /usr/share/ollama). None: the default ~/.ollama/models, where pull goes."""
    name, _, tag = contentorder.model().partition(":")
    for d in (os.environ.get("OLLAMA_MODELS"), Path.home() / ".ollama/models", "/var/lib/ollama/.ollama/models",
              "/usr/share/ollama/.ollama/models"):
        try:
            if d and (Path(d) / "manifests/registry.ollama.ai/library" / name / (tag or "latest")).is_file() \
                    and os.access(Path(d) / "blobs", os.R_OK | os.X_OK):
                return Path(d)
        except OSError:   # a service's folder we may not read
            pass
    return None


def _models_env() -> dict:
    """The models folder our `ollama` uses, as environment variables: the one that already holds the model in use
    when there is one. Needs no running instance."""
    env = {}
    if d := models_dir():
        env["OLLAMA_MODELS"] = str(d)
        if not os.access(d, os.W_OK):
            env["OLLAMA_NOPRUNE"] = "1"   # another user's folder: read it, never clean it up
    elif FLATPAK:
        env["OLLAMA_MODELS"] = str(OWN / "models")   # the sandbox cannot write ~/.ollama
    return env


def _folder(env: dict) -> str:
    return env.get("OLLAMA_MODELS") or os.environ.get("OLLAMA_MODELS") or str(Path.home() / ".ollama/models")


def _env() -> dict:
    """The environment of an `ollama` command for our own instance: always pointed at it (contentorder.OLLAMA), so
    the CLI never falls back to its default, 127.0.0.1:11434, the system's. RuntimeError(NOT_RUNNING) when ours has not
    been started: ensure_own() first."""
    if not contentorder.OLLAMA:
        raise RuntimeError(NOT_RUNNING)
    return {**os.environ, **_models_env(), "OLLAMA_HOST": contentorder.OLLAMA.split("://")[-1]}


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


_SERVE = threading.Lock()


def serve(log=print) -> None:
    """Start our own `ollama serve` and wait until it answers (not until the AI provider can: that may be a cloud one)."""
    with _SERVE:   # two callers (a pull and a job) must not start two servers
        if PROC is not None and PROC.poll() is None and contentorder.ollama_unavailable() != NOT_RUNNING:
            return   # the other caller has just started it
        _serve(log)


def _serve(log) -> None:
    global PROC, OWN_FOLDER
    if not contentorder.own_instance():
        raise RuntimeError("serve() starts the app's own Ollama, and another instance is chosen")
    if not os.environ.get("PODCASTIFICATOR_OLLAMA"):
        # shortcut: the port is free when picked but could be taken before ollama binds it; serve then fails once
        contentorder.OLLAMA = f"http://127.0.0.1:{_free_port()}"
    log("Starting ollama serve...")
    env = _env()
    OWN_FOLDER = _folder(env)
    PROC = subprocess.Popen([binary() or "ollama", "serve"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            start_new_session=True)   # own session: Ctrl+C reaches podcastificator, which then stops it
    for _ in range(30):
        time.sleep(1)
        if PROC.poll() is not None:
            raise RuntimeError(f"ollama serve exited with {PROC.returncode}")
        if contentorder.ollama_unavailable() != NOT_RUNNING:   # answering: the model may still be missing
            return
    stop()
    raise RuntimeError("ollama serve did not start")


OFF = "the AI is off in Settings"


def _require_on() -> None:
    """The setup, a pull and a removal start the app's own ollama serve, which the whole-AI switch keeps stopped."""
    if not settings.ai_enabled():
        raise ValueError(f"{OFF}: turn it on first")


def ensure_own(log=print) -> None:
    """The rule for anything aimed at the app's own Ollama (an `ollama` command, a pull or a removal): start it first,
    or fail with NOT_RUNNING when it is not installed. Another instance (the system's, a URL) is left alone."""
    if not settings.ai_enabled() and contentorder.own_instance():
        raise RuntimeError(OFF)
    if contentorder.own_instance() and contentorder.ollama_unavailable() == NOT_RUNNING:
        if not binary():
            raise RuntimeError(NOT_RUNNING)
        serve(log)


def ensure(log=print) -> str | None:
    """Why the AI provider cannot answer, after starting Ollama when it is the provider and is installed but not
    running; None when ready. A cloud provider needs no start."""
    if not settings.ai_enabled():
        return OFF   # the app's own ollama serve is not started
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
    if not contentorder.own_instance():   # someone else's Ollama: nothing to install or start, only the model to pull
        reason = contentorder.ollama_unavailable()
        if reason and reason.startswith("ollama not reachable"):
            raise RuntimeError(reason)
        if reason:
            pull_model(contentorder.model(), log)
        return
    if not binary():
        log("Installing Ollama...")
        if FLATPAK:
            fetch(log)
        elif shutil.which("dnf"):
            run(["sudo", "dnf", "install", "-y", "ollama"], check=True)
        else:
            run(["sh", "-c", "curl -fsSL https://ollama.com/install.sh | sh"], check=True)
    ensure_own(log)   # the Ollama just installed, or already there, answers before the model is pulled
    if contentorder.ollama_unavailable():
        log(f"Downloading {contentorder.model()}...")
        run([binary() or "ollama", "pull", contentorder.model()], check=True, env=_env())


def _save(answer: str) -> None:
    settings.save({"local_ai": answer})


JOB: dict = {"running": False, "log": [], "error": ""}   # the one web-started setup


def status() -> dict:
    """The local AI's setup, whichever provider the AI features use."""
    reason = contentorder.llm_unavailable() if aiprovider.provider() == "ollama" else contentorder.ollama_unavailable()
    return {"model": contentorder.model_label(), "ollamaModel": contentorder.model(), "answer": settings.get("local_ai"),
            "aiOn": settings.ai_enabled(), "instance": settings.get("ollama") or "own", "url": contentorder.ollama_url(),
            "instanceEnv": settings.overridden("ollama"), "modelEnv": settings.overridden("ollama_model"),
            "note": size_note(contentorder.model()), "ready": reason is None, "reason": reason, **JOB,
            "log": list(JOB["log"])}


def start() -> dict:
    """Run the setup in a thread; a second call while it runs does nothing. ValueError while the AI is off."""
    _require_on()
    if not JOB["running"]:
        first = [] if FLATPAK or not contentorder.own_instance() else ["sudo may ask for your password in the terminal running podcastificator web."]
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


# --- the instance and the model chosen in Settings ---------------------------------------------------------------

def size_note(name: str) -> str | None:
    """A word on a model's size for the AI features, from the parameter count in its name (llama3.2:3b), else None."""
    m = re.search(r"(?<![\w.])(\d+(?:\.\d+)?)b\b", name.lower())
    if not m:
        return None
    b = float(m[1])
    if b <= 4:
        return f"{name} is small: fast, but it misses more retakes and orders worse than a larger model."
    if b <= 9:
        return f"{name} is a good balance: better answers than a 3B model, slower on a CPU."
    return f"{name} is large: the best answers, but slow and memory-hungry on a CPU; an AI job can take many minutes."


def _json(url: str, path: str, body: dict | None = None, method: str | None = None, timeout: float = 5):
    req = urllib.request.Request(url + path, None if body is None else json.dumps(body).encode(),
                                 {"Content-Type": "application/json"}, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
    return json.loads(raw) if raw.strip() else {}


def test() -> dict:
    """Is the instance saved in settings reachable, and which version? Takes no address from the caller: the URL was
    checked when it was saved. Never raises for an unreachable server: {"ok": False, "error": ...}."""
    url = contentorder.ollama_url()
    if url is None:
        return {"ok": False, "url": None, "error": "the app's own Ollama starts with the next AI job; there is nothing to reach yet"}
    try:
        return {"ok": True, "url": url, "version": str(_json(url, "/api/version").get("version", "?"))}
    except (OSError, ValueError) as e:
        return {"ok": False, "url": url, "error": f"cannot reach Ollama at {url} ({e.__class__.__name__})"}


OWN_FOLDER: str | None = None   # the models folder our running `ollama serve` was started on


def own_folder() -> str:
    """The models folder the app's own Ollama serves from: the running one's, else the one _env() would start it on
    (_models_env())."""
    if OWN_FOLDER and PROC is not None and PROC.poll() is None:
        return OWN_FOLDER
    return _folder(_models_env())


def instance_key() -> str:
    """How the instance in use is named in settings.ollama_pulled: "system", its URL, or for the app's own
    "own:<models folder>" (not its port, which changes on every start; the folder, because two own instances on one
    folder share their models, and one on another folder does not)."""
    return settings.get("ollama") or f"own:{own_folder()}"


def pulled(key: str | None = None) -> list[str]:
    """The models (name:tag) this app pulled into an instance (default: the one in use)."""
    return (settings.get("ollama_pulled") or {}).get(key or instance_key(), [])


def _record(key: str, names: list[str]) -> None:
    allp = dict(settings.get("ollama_pulled") or {})
    allp[key] = names
    settings.save({"ollama_pulled": allp})


def models() -> list[dict]:
    """The models the instance in use has (/api/tags): name, size in bytes, and whether this app pulled it (so Settings
    may remove it). RuntimeError when the instance cannot be reached."""
    url = contentorder.ollama_url()
    if url is None:
        raise RuntimeError(NOT_RUNNING)
    try:
        tags = _json(url, "/api/tags").get("models", [])
    except (OSError, ValueError) as e:
        raise RuntimeError(f"cannot reach Ollama at {url} ({e.__class__.__name__})") from e
    mine = set(pulled())
    return sorted(({"name": m["name"], "size": m.get("size", 0), "pulled": settings.tag(m["name"]) in mine} for m in tags),
                  key=lambda m: m["name"])


MODEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/:@-]*")


def pull_model(name: str, log=print) -> None:
    """Pull a model into the instance in use, streaming /api/pull into log (every 10% of a layer). A model that was not
    there before is remembered as pulled by the app. RuntimeError on a refusal or a broken stream."""
    if not MODEL_NAME.fullmatch(name):
        raise ValueError(f"{name!r} is not a model name such as llama3.2:3b")
    ensure_own(log)
    url = contentorder.ollama_url()
    if url is None:
        raise RuntimeError(NOT_RUNNING)
    key = instance_key()   # with the url, now: the choice may change while a pull runs
    before = {settings.tag(m["name"]) for m in models()}
    log(f"Pulling {name} from {url}...")
    req = urllib.request.Request(url + "/api/pull", json.dumps({"model": name, "stream": True}).encode(),
                                 {"Content-Type": "application/json"})
    shown: dict[str, int] = {}
    try:
        with urllib.request.urlopen(req, timeout=900) as r:   # a read: Ollama is silent while it checks a big model's digest
            for line in r:
                if not line.strip():
                    continue
                msg = json.loads(line)
                if msg.get("error"):
                    raise RuntimeError(f"ollama: {msg['error']}")
                digest, total = msg.get("digest", ""), msg.get("total") or 0
                if total and "completed" in msg:
                    pct = msg["completed"] * 100 // total // 10 * 10
                    if pct > shown.get(digest, -1):
                        shown[digest] = pct
                        log(f"{msg.get('status', 'pulling')} {pct}%")
                elif msg.get("status") and digest not in shown:
                    log(msg["status"])
    except (OSError, ValueError) as e:
        raise RuntimeError(f"pull of {name} failed ({e.__class__.__name__}: {e})") from e
    if settings.tag(name) not in before and settings.tag(name) not in pulled(key):
        _record(key, [*pulled(key), settings.tag(name)])
    log(f"{name} is ready.")


def remove_model(name: str) -> None:
    """Remove a model this app pulled into the instance in use (never one the user had before, nor one pulled into
    another instance). ValueError for any other, or the one in use."""
    _require_on()
    name, key = settings.tag(name), instance_key()
    if name not in pulled(key):
        raise ValueError(f"{name} was not pulled by podcastificator into this instance; remove it with ollama rm")
    if name == settings.tag(contentorder.model()):
        raise ValueError(f"{name} is the model in use; choose another first")
    ensure_own()
    url = contentorder.ollama_url()
    if url is None:
        raise RuntimeError(NOT_RUNNING)
    try:
        _json(url, "/api/delete", {"model": name}, method="DELETE")
    except urllib.error.HTTPError as e:
        if e.code != 404:   # already gone
            raise RuntimeError(f"ollama refused to remove {name} ({e.code})") from e
    except (OSError, ValueError) as e:
        raise RuntimeError(f"cannot reach Ollama ({e.__class__.__name__})") from e
    _record(key, [n for n in pulled(key) if n != name])


def start_pull(name: str) -> dict:
    """Pull in a thread, logging into JOB like the setup (one job at a time; a call while one runs does nothing).
    Starts the app's own Ollama first when that is the instance and it is installed."""
    _require_on()
    if not MODEL_NAME.fullmatch(name):
        raise ValueError(f"{name!r} is not a model name such as llama3.2:3b")
    if JOB["running"]:
        return status()
    JOB.update(running=True, log=[], error="")

    def run():
        try:
            pull_model(name, JOB["log"].append)
        except (OSError, RuntimeError, ValueError) as e:
            JOB["error"] = str(e)
        finally:
            JOB["running"] = False

    started = status()
    threading.Thread(target=run, daemon=True).start()
    return started
