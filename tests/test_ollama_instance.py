"""podcastifiator runs its own `ollama serve` and stops it when it quits or exits. Uses a fake `ollama` on PATH,
and the real one when it is installed."""

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

import pytest

from podcastifiator import contentorder, localai
from podcastifiator.webui import Workspace, server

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
from podcastifiator import cli, localai
cli._exit_on_signals()
assert localai.ensure(lambda m: None) != localai.NOT_RUNNING
print(localai.PROC.pid, flush=True)
if sys.argv[1] == "wait": time.sleep(60)
"""


def _port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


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
    e = {**os.environ, "PODCASTIFIATOR_OLLAMA": f"http://127.0.0.1:{_port()}", "HOME": str(tmp_path)}
    if request.param == "fake":
        (tmp_path / "ollama").write_text(FAKE)
        (tmp_path / "ollama").chmod(0o755)
        e["PATH"] = f"{tmp_path}{os.pathsep}{e['PATH']}"
    elif not shutil.which("ollama"):
        pytest.skip("ollama not installed")
    return e


@pytest.mark.parametrize("how", ["exit", "SIGTERM", "SIGHUP"])
def test_own_ollama_stops_when_podcastifiator_ends(env, how):
    p = subprocess.Popen([sys.executable, "-c", CHILD, "exit" if how == "exit" else "wait"], env=env,
                         stdout=subprocess.PIPE, text=True)
    pid = int(p.stdout.readline())
    if how != "exit":
        p.send_signal(getattr(signal, how))
    p.wait(20)
    assert _gone(pid), f"ollama serve {pid} still runs after podcastifiator ended ({how})"


def test_quit_stops_our_ollama(monkeypatch, env):
    monkeypatch.setattr(os, "environ", env)
    monkeypatch.setattr(contentorder, "OLLAMA", env["PODCASTIFIATOR_OLLAMA"])
    monkeypatch.setattr(contentorder, "llm_unavailable", REAL_UNAVAILABLE)
    monkeypatch.setattr(localai, "serve", REAL_SERVE)
    assert localai.ensure(lambda m: None) != localai.NOT_RUNNING
    pid = localai.PROC.pid
    srv = server(port=0, ws=Workspace(Path(env["HOME"])))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    req = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}/api/quit", json.dumps({}).encode(), method="POST")
    with urllib.request.urlopen(req) as r:
        assert json.load(r) == {"stopped": True}
    assert _gone(pid)
