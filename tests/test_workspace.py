"""`podcastifiator web`: the projects home creates a project, takes its audio, prepares and exports it over HTTP."""

import json
import threading
import time
import urllib.error
import urllib.request

import pytest

from podcastifiator.webui import Workspace, server

from test_prepared import FakeTranscriber, tone


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):
        return None


@pytest.fixture
def web(tmp_path):
    ws = Workspace(tmp_path / "episodes", transcriber=FakeTranscriber())
    (tmp_path / "episodes").mkdir()
    srv = server(port=0, ws=ws)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    opener = urllib.request.build_opener(NoRedirect)

    def call(path, body=None, headers=None):
        data = body if isinstance(body, bytes) else None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(base + path, data, headers or {}, method="POST" if data is not None else "GET")
        try:
            with opener.open(req) as r:
                raw = r.read()
                return r.status, json.loads(raw) if r.headers["Content-Type"] == "application/json" else raw
        except urllib.error.HTTPError as e:
            return e.code, e.headers.get("Location") or e.read()

    yield call, ws, tmp_path
    srv.shutdown()


def done(call, name):
    for _ in range(600):
        p = call(f"/api/projects/{name}")[1]
        if not p["busy"]:
            return p
        time.sleep(0.05)
    raise AssertionError("job never finished")


def test_create_add_audio_prepare_edit_and_export(web):
    call, ws, tmp = web
    code, home = call("/api/projects")
    assert code == 200 and home["projects"] == [] and "bom-dia-cuite" in [f["name"] for f in home["formats"]]
    assert call("/api/projects", {"title": "x", "format": "../formats/bom-dia-cuite"})[0] == 400

    code, p = call("/api/projects", {"title": "Bom dia Cuité, feira", "format": "bom-dia-cuite"})
    assert code == 200 and p["name"] == "bom-dia-cuite-feira" and p["stage"] == "audio"
    name = p["name"]
    assert call("/api/projects", {"title": "Bom dia Cuité, feira", "format": "bom-dia-cuite"})[1]["name"] == name + "-2"

    for i, spk in ((1, "Host"), (2, "Guest")):
        tone(tmp / f"{i:03d}_{spk}.wav", 300 + 100 * i)
        code, r = call(f"/api/projects/{name}/upload", (tmp / f"{i:03d}_{spk}.wav").read_bytes(),
                       {"X-Filename": f"..%2F{i:03d}_{spk}.wav"})
        assert code == 200 and r["file"] == f"{i:03d}_{spk}.wav"
    assert call(f"/api/projects/{name}/upload", b"hi", {"X-Filename": "notes.txt"})[0] == 400
    code, r = call(f"/api/projects/{name}/audio", {})
    assert code == 200 and [c["id"] for c in r["project"]["clips"]] == ["001", "002"]
    assert r["project"]["stage"] == "prepare" and not (tmp / "episodes" / name / ".upload").exists()

    assert call(f"/p/{name}/") == (303, f"/#{name}")             # the editor waits for prepare
    assert call(f"/p/{name}/api/preview", {})[0] == 409

    code, j = call(f"/api/projects/{name}/prepare", {})
    assert code == 200 and j["kind"] == "prepare"
    p = done(call, name)
    assert p["job"]["error"] is None and p["stage"] == "edit"

    assert call(f"/p/{name}") == (301, f"/p/{name}/")
    code, st = call(f"/p/{name}/api/state")
    assert code == 200 and set(st["clips"]) == {"001", "002"}
    assert call(f"/p/{name}/")[0] == 200

    code, j = call(f"/api/projects/{name}/export", {})
    assert code == 200 and j["kind"] == "export"
    p = done(call, name)
    out = f"{name}-v1.mp3"
    assert p["job"]["error"] is None and p["stage"] == "done" and p["renders"][0]["name"] == out
    code, mp3 = call(f"/p/{name}/out/{out}")
    assert code == 200 and len(mp3) > 1000
    assert {q["name"] for q in call("/api/projects")[1]["projects"]} == {name, name + "-2"}


def test_unknown_or_escaping_names_are_not_found(web):
    call, ws, tmp = web
    (tmp / "secret").mkdir()
    (tmp / "secret" / "episode.yaml").write_text("format: bom-dia-cuite\n")
    for path in ("/api/projects/nope", "/api/projects/..", "/p/..%2Fsecret/api/state", "/p/nope/out/x.mp3"):
        assert call(path)[0] == 404, path
    assert call("/api/projects/nope/prepare", {})[0] == 404
