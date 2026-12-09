"""podcastificator runs its own `ollama serve` and stops it when it quits or exits. Uses a fake `ollama` on PATH,
and the real one when it is installed."""

import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

import pytest

from podcastificator import contentorder, localai
from podcastificator.webui import Workspace, server

REAL_SERVE, REAL_UNAVAILABLE = localai.serve, contentorder.llm_unavailable   # conftest stubs them per test

FAKE = f"""#!{sys.executable}
import http.server, os
host, port = os.environ["OLLAMA_HOST"].rsplit(":", 1)
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(s):
        s.send_response(200); s.end_headers(); s.wfile.write(b'{{"models": []}}')
    def log_message(*a): pass
http.server.HTTPServer((host, int(port)), H).serve_forever()
"""

CHILD = """import sys, time
from podcastificator import cli, localai
cli._exit_on_signals()
assert localai.ensure(lambda m: None) != localai.NOT_RUNNING
print(localai.PROC.pid, flush=True)
if sys.argv[1] == "wait": time.sleep(60)
"""


def _gone(pid: int) -> bool:
    for _ in range(50):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.1)
    return False


@pytest.fixture(params=["fake", "real"])
def env(request, tmp_path):
    e = {k: v for k, v in os.environ.items() if k not in ("PODCASTIFICATOR_OLLAMA", "OLLAMA_MODELS")}
    e["HOME"] = str(tmp_path)   # ours picks a free port itself
    if request.param == "fake":
        (tmp_path / "ollama").write_text(FAKE)
        (tmp_path / "ollama").chmod(0o755)
        e["PATH"] = f"{tmp_path}{os.pathsep}{e['PATH']}"
    elif not shutil.which("ollama"):
        pytest.skip("ollama not installed")
    return e


@pytest.mark.parametrize("how", ["exit", "SIGTERM", "SIGHUP"])
def test_own_ollama_stops_when_podcastificator_ends(env, how):
    p = subprocess.Popen([sys.executable, "-c", CHILD, "exit" if how == "exit" else "wait"], env=env,
                         stdout=subprocess.PIPE, text=True)
    pid = int(p.stdout.readline())
    if how != "exit":
        p.send_signal(getattr(signal, how))
    p.wait(20)
    assert _gone(pid), f"ollama serve {pid} still runs after podcastificator ended ({how})"


def test_quit_stops_our_ollama(monkeypatch, env):
    monkeypatch.setattr(os, "environ", env)
    monkeypatch.setattr(contentorder, "OLLAMA", None)
    monkeypatch.setattr(contentorder, "llm_unavailable", REAL_UNAVAILABLE)
    monkeypatch.setattr(localai, "serve", REAL_SERVE)
    assert localai.ensure(lambda m: None) != localai.NOT_RUNNING
    pid, first = localai.PROC.pid, contentorder.OLLAMA
    srv = server(port=0, ws=Workspace(Path(env["HOME"])))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    req = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}/api/quit", json.dumps({}).encode(), method="POST")
    with urllib.request.urlopen(req) as r:
        assert json.load(r) == {"stopped": True}
    assert _gone(pid) and contentorder.OLLAMA is None
    assert first != "http://127.0.0.1:11434"


def test_busy_port_never_blocks_ours(monkeypatch, env):
    """Whatever holds a port (another Ollama on 11434, an earlier instance), ours binds a free one."""
    import socket
    monkeypatch.setattr(os, "environ", env)
    monkeypatch.setattr(contentorder, "OLLAMA", None)
    monkeypatch.setattr(contentorder, "llm_unavailable", REAL_UNAVAILABLE)
    monkeypatch.setattr(localai, "serve", REAL_SERVE)
    with socket.socket() as held:
        held.bind(("127.0.0.1", 0)); held.listen()
        taken = held.getsockname()[1]
        assert localai.ensure(lambda m: None) != localai.NOT_RUNNING
        assert not contentorder.OLLAMA.endswith(f":{taken}")
    localai.stop()


def test_models_already_downloaded_are_reused(monkeypatch, tmp_path):
    name, _, tag = contentorder.MODEL.partition(":")
    have = tmp_path / "service-models"
    (have / "manifests/registry.ollama.ai/library" / name).mkdir(parents=True)
    (have / "manifests/registry.ollama.ai/library" / name / tag).write_text("{}")
    (have / "blobs").mkdir()
    monkeypatch.setattr(localai.Path, "home", lambda: tmp_path / "nobody")
    monkeypatch.setenv("OLLAMA_MODELS", str(tmp_path / "empty"))
    assert localai.models_dir() in (None, localai.Path("/var/lib/ollama/.ollama/models"),
                                    localai.Path("/usr/share/ollama/.ollama/models"))   # this machine's service, if any
    monkeypatch.setenv("OLLAMA_MODELS", str(have))
    monkeypatch.setattr(contentorder, "OLLAMA", "http://127.0.0.1:1")
    assert localai.models_dir() == have and localai._env()["OLLAMA_MODELS"] == str(have)
    have.chmod(0o555)
    try:
        assert localai._env()["OLLAMA_NOPRUNE"] == "1"   # read-only: another user's folder
    finally:
        have.chmod(0o755)
