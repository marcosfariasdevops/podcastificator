"""`podcastificator web`: the projects home creates a project, takes its audio, prepares and exports it over HTTP."""

import json
import threading
import time
import urllib.error
import urllib.request

import pytest

from podcastificator.config import Format
from podcastificator.webui import Workspace, server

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

    assert call("/api/projects", {"title": "x", "format": "bom-dia-cuite", "date": "2026-02-30"})[0] == 400

    new = {"title": "Feira", "format": "bom-dia-cuite", "date": "2026-11-06"}
    code, p = call("/api/projects", new)
    assert code == 200 and p["name"] == "feira-06-11-2026" and p["stage"] == "audio"
    assert p["title"] == "Feira" and p["date"] == "2026-11-06"
    name = p["name"]
    assert call("/api/projects", new)[1]["name"] == name + "-2"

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


def ready_project(call, tmp):
    name = call("/api/projects", {"title": "Feira", "format": "bom-dia-cuite"})[1]["name"]
    for i, spk in ((1, "Host"), (2, "Guest")):
        tone(tmp / f"{i:03d}_{spk}.wav", 300 + 100 * i)
        call(f"/api/projects/{name}/upload", (tmp / f"{i:03d}_{spk}.wav").read_bytes(), {"X-Filename": f"{i:03d}_{spk}.wav"})
    call(f"/api/projects/{name}/audio", {})
    call(f"/api/projects/{name}/prepare", {})
    assert done(call, name)["stage"] == "edit"
    return name


def test_a_changed_format_still_opens_the_editor_on_the_last_prepare(web, monkeypatch):
    call, ws, tmp = web
    name = ready_project(call, tmp)
    real = Format.chain_for
    monkeypatch.setattr(Format, "chain_for", lambda self, spk, measure=None: [*real(self, spk, measure), "volume=0.9"])
    p = call(f"/api/projects/{name}")[1]
    assert p["stage"] == "edit" and p["outdated"]
    assert call(f"/p/{name}/")[0] == 200 and call(f"/p/{name}/api/state")[1]["outdated"]

    call(f"/api/projects/{name}/prepare", {})
    assert not done(call, name)["outdated"]
    monkeypatch.setattr(Format, "chain_for", real)
    assert not call(f"/api/projects/{name}")[1]["outdated"]      # the first prepare is still there to go back to


def test_a_render_maps_each_played_word_to_its_time(web):
    call, ws, tmp = web
    name = ready_project(call, tmp)
    call(f"/api/projects/{name}/export", {})
    out = done(call, name)["renders"][0]["name"]
    code, tl = call(f"/p/{name}/api/timeline/{out}")
    assert code == 200 and [w[2:] for w in tl] == [["001", 0], ["002", 0]]
    assert 0 <= tl[0][0] < tl[0][1] < tl[1][0] < tl[1][1]
    assert call(f"/p/{name}/api/timeline/nope.mp3")[0] == 404


def test_local_ai_settings_api(web, monkeypatch):
    from podcastificator import localai, settings
    call, _, tmp_path = web
    monkeypatch.setattr(localai.contentorder, "llm_unavailable", lambda: "model not pulled")
    started = []
    monkeypatch.setattr(localai, "install", lambda log: started.append(1))
    code, s = call("/api/local-ai")
    assert code == 200 and s["reason"] == "model not pulled" and s["answer"] is None
    code, s = call("/api/local-ai", {})
    assert code == 200 and s["running"]
    for _ in range(100):   # let the thread save the answer before monkeypatch restores it
        if not localai.JOB["running"]:
            break
        time.sleep(0.02)
    assert started and settings.get("local_ai") == "yes"


def test_settings_api_moves_the_episodes_folder(web, monkeypatch):
    from podcastificator import settings
    call, ws, tmp = web
    monkeypatch.setenv("XDG_MUSIC_DIR", str(tmp / "music"))
    monkeypatch.chdir(tmp)
    (tmp / "episodes").rename(tmp / "first")   # no ./episodes here, so the default is Music/Podcastificator
    ws.root = tmp / "first"

    def put(body, lang=None):
        req = urllib.request.Request(ws_base(call) + "/api/settings", json.dumps(body).encode(), method="PUT",
                                     headers={"Accept-Language": lang} if lang else {})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    code, g = call("/api/settings")
    assert code == 200 and g["episodes"] == str(tmp / "first") and g["episodesFixed"] is None
    call("/api/projects", {"title": "Old", "format": "bom-dia-cuite", "date": "2026-11-06"})
    code, g = put({"episodes": str(tmp / "elsewhere" / "shows")})
    assert code == 200 and g["episodes"] == str(tmp / "elsewhere" / "shows") and (tmp / "elsewhere" / "shows").is_dir()
    assert settings.load()["episodes"] == str(tmp / "elsewhere" / "shows")
    assert call("/api/projects")[1]["projects"] == [] and any((tmp / "first").iterdir())   # the old folder stays
    code, g = put({"episodes": None})
    assert code == 200 and g["episodes"] == str(tmp / "music" / "Podcastificator")
    assert put({"nope": 1})[0] == 400 and put({"episodes": "relative"})[0] == 400
    assert call("/api/settings", {"episodes": "/x"})[0] == 405   # POST is not how settings change
    ws.fixed = settings.COMMAND_LINE   # worded from the catalogue, not shown as the marker
    code, err = put({"episodes": str(tmp / "other")})
    assert code == 400 and "command line" in err["error"] and "cli" not in err["error"] and not (tmp / "other").exists()
    assert "linha de comando" in put({"episodes": str(tmp / "other")}, "pt-BR")[1]["error"]
    assert call("/api/settings")[1]["episodesFixedText"] == "Set on the command line."
    ws.fixed = "PODCASTIFICATOR_EPISODES"   # an environment variable is named as it is
    code, err = put({"episodes": str(tmp / "other")})
    assert code == 400 and "PODCASTIFICATOR_EPISODES" in err["error"] and not (tmp / "other").exists()
    assert call("/api/settings")[1]["episodesFixedText"] == "Set by PODCASTIFICATOR_EPISODES."


def test_the_transcription_settings_api_saves_the_defaults_and_removes_a_model(web):
    from podcastificator import config, whispermodels
    from podcastificator.config import load_format
    call, ws, tmp = web
    model = whispermodels.folder("medium") / "snapshots" / "a"
    model.mkdir(parents=True)
    (model / "model.bin").write_bytes(b"x" * 5000)

    def put(body):
        req = urllib.request.Request(ws_base(call) + "/api/settings", json.dumps(body).encode(), method="PUT")
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    assert call("/api/settings")[1]["transcription"] == {"model": "small", "language": "pt"}
    code, g = put({"whisper_model": "base", "language": "auto"})
    assert code == 200 and g["transcription"] == {"model": "base", "language": "auto"}
    assert put({"whisper_model": "nope"})[0] == 400
    # the New project form starts from the defaults, except where the base format names its own
    D = call("/api/projects")[1]
    assert (D["defaults"]["language"], D["defaults"]["transcription.model"]) == ("auto", "base")
    bdc = next(f for f in D["formats"] if f["name"] == "bom-dia-cuite")["settings"]
    assert (bdc["language"], bdc["transcription.model"]) == ("pt", "base")   # it names the language, not the model
    code, made = call("/api/formats", {"name": "Novo", "base": "", "language": "auto", "transcription.model": "base"})
    assert code == 200 and made["settings"]["language"] == "auto" and made["settings"]["transcription.model"] == "base"
    assert "model: base" in (config.formats_dir() / "novo.yaml").read_text()
    for bad in ({"transcription.model": "/etc"}, {"transcription.model": "someone/repo"}, {"language": "zz"}):
        assert call("/api/formats", {"name": "Bad", "base": "", **bad})[0] == 400
    assert not (config.formats_dir() / "bad.yaml").exists()
    # an episode already made keeps its transcription whatever the setting says
    put({"whisper_model": "large-v3", "language": "en"})
    assert load_format("bom-dia-cuite").transcription.model == "small"
    code, w = call("/api/whisper-models")
    assert code == 200 and {m["name"]: m["bytes"] for m in w["models"]}["medium"] == 5000
    code, r = call("/api/whisper-models/remove", {"name": "medium"})
    assert code == 200 and r["freed"] == 5000 and not whispermodels.folder("medium").exists()
    assert call("/api/whisper-models/remove", {"name": "x"})[0] == 400
    call("/api/projects", {"title": "Busy", "format": "bom-dia-cuite", "date": "2026-11-06"})
    lock = ws._lock(next(iter(ws.projects()["projects"]))["name"])
    with lock:   # a job is running: it might be using the model
        code, err = call("/api/whisper-models/remove", {"name": "base"})
    assert code == 400 and "a job is running" in (err if isinstance(err, str) else err.decode() if isinstance(err, bytes) else err["error"])


def ws_base(call):
    """The test server's base URL, from the call closure."""
    return next(c.cell_contents for c in call.__closure__ if isinstance(c.cell_contents, str) and c.cell_contents.startswith("http"))


def test_date_falls_back_to_the_title_then_the_folder_name(web):
    call, ws, tmp = web
    from podcastificator.episode import Episode
    Episode.create(tmp / "episodes" / "a", "bom-dia-cuite", [], "Bom dia Cuité Consciência Negra 17/11/2026")
    Episode.create(tmp / "episodes" / "bdc-dignidade-16-11-2026", "bom-dia-cuite", [], "Dignidade")
    Episode.create(tmp / "episodes" / "c", "bom-dia-cuite", [], "Sem data 31/02/2026")
    dates = {p["name"]: p["date"] for p in call("/api/projects")[1]["projects"]}
    assert dates["a"] == "2026-11-17" and dates["bdc-dignidade-16-11-2026"] == "2026-11-16"
    assert dates["c"] == time.strftime("%Y-%m-%d")   # an impossible date reads as the day it was made


def test_new_project_writes_a_format_from_a_base_and_the_form(web, tmp_path, monkeypatch):
    from podcastificator import config
    call, ws, tmp = web
    base = next(f for f in call("/api/projects")[1]["formats"] if f["name"] == "bom-dia-cuite")
    assert base["settings"]["max_duration"] == 720 and base["settings"]["output.format"] == "mp3"
    assert call("/api/projects")[1]["defaults"]["max_duration"] is None

    form = {"name": "Entrevistas da Semana", "base": "bom-dia-cuite", "max_duration": "1800", "edit.gap": "0.5",
            "output.format": "m4a", "vocabulary": "Cuité, rádio"}
    code, f = call("/api/formats", form)
    assert code == 200 and f["name"] == "entrevistas-da-semana" and f["label"] == "Entrevistas da Semana"
    fmt = config.load_format("entrevistas-da-semana")
    assert fmt.max_duration == 1800 and fmt.edit.gap == 0.5 and fmt.output.format == "m4a"
    assert fmt.chains == config.load_format("bom-dia-cuite").chains   # the rest comes from the base
    assert "Entrevistas da Semana" in [x["label"] for x in call("/api/projects")[1]["formats"]]
    code, p = call("/api/projects", {"title": "Prefeito", "format": "entrevistas-da-semana", "date": "2026-11-20"})
    assert code == 200 and p["format"] == "Entrevistas da Semana"

    assert call("/api/formats", form)[0] == 400                                       # name taken
    assert call("/api/formats", {"name": "X", "output.format": "ogg"})[0] == 400       # the format would not load
    assert call("/api/formats", {"name": "Y", "edit.gap": "abc"})[0] == 400
    assert call("/api/formats", {"name": "Z", "base": "../x"})[0] == 400
    assert call("/api/formats", {"name": " "})[0] == 400
    assert sorted(f.stem for f in config.FORMATS_DIR.glob("*.yaml")) == ["bom-dia-cuite", "entrevistas-da-semana", "interview", "solo"]
    code, f = call("/api/formats", {"name": "Bare", "max_duration": ""})                # no base: the defaults
    assert code == 200 and config.load_format("bare").max_duration is None


def test_quit_asks_while_a_job_runs_then_stops_ollama_and_the_server(web, monkeypatch):
    from podcastificator import localai
    call, ws, tmp = web
    stopped = []
    monkeypatch.setattr(localai, "stop", lambda: stopped.append(True))
    ws._lock("ep").acquire()                       # a job running on project "ep"
    code, j = call("/api/quit", {})
    assert code == 409 and json.loads(j)["running"] == ["ep"] and not stopped
    assert call("/api/quit", {"force": True}) == (200, {"stopped": True}) and stopped


def test_a_project_or_format_name_cannot_leave_its_folder(tmp_path):
    (tmp_path / "episodes" / "ok").mkdir(parents=True)
    (tmp_path / "secret").mkdir()
    (tmp_path / "secret" / "episode.yaml").write_text("format: bom-dia-cuite\n")
    ws = Workspace(tmp_path / "episodes")
    for bad in ("../secret", str(tmp_path / "secret"), ".", "..", "ok/../../secret", ""):
        with pytest.raises(LookupError):
            ws.episode(bad)
    for bad in ("../formats/bom-dia-cuite", "/etc/passwd", ".hidden"):
        with pytest.raises(ValueError):
            ws.create("x", bad)


def test_settings_save_the_ai_provider_without_sending_the_key_back(web):
    call, ws, tmp = web
    body = {"provider": "anthropic", "model": "claude-opus-5-5", "key": "sk-ant-secret"}
    code, s = call("/api/ai-provider", body, {"Content-Type": "application/json"})
    assert code == 200 and s["provider"] == "anthropic" and s["cloud"]["anthropic"]["saved"]
    code, s = call("/api/ai-provider")
    assert code == 200 and b"sk-ant-secret" not in json.dumps(s).encode()
    assert call("/api/ai-provider", {"provider": "gemini"})[0] == 400
    assert call("/api/ai-provider/models?provider=ollama")[0] == 400


def test_settings_choose_the_ollama_instance_and_model_and_the_api_lists_pulls_and_removes(web):
    from podcastificator import localai
    from test_ollama_choice import Fake
    call, ws, tmp = web
    fake = Fake({"llama3.2:3b": 2_000_000_000})

    def put(body):
        req = urllib.request.Request(ws_base(call) + "/api/settings", json.dumps(body).encode(), method="PUT")
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    try:
        code, s = put({"ollama": fake.url, "ollama_model": "llama3.2:3b"})
        assert code == 200 and s["saved"]["ollama"] == fake.url
        assert put({"ollama": "gopher://x"})[0] == 400
        assert call("/api/local-ai")[1]["url"] == fake.url
        assert call("/api/local-ai/test")[1] == {"ok": True, "url": fake.url, "version": "0.99.0"}
        assert call("/api/local-ai/test?instance=http://127.0.0.1:1")[1]["url"] == fake.url   # a query is ignored
        assert [m["name"] for m in call("/api/local-ai/models")[1]["models"]] == ["llama3.2:3b"]
        assert call("/api/local-ai/pull", {"model": "bad name;"})[0] == 400
        assert call("/api/local-ai/pull", {"model": "phi4:14b"})[0] == 200
        for _ in range(200):
            if not localai.JOB["running"]:
                break
            time.sleep(0.02)
        assert [m["name"] for m in call("/api/local-ai/models")[1]["models"]] == ["llama3.2:3b", "phi4:14b"]
        assert call("/api/local-ai/delete", {"model": "llama3.2:3b"})[0] == 400      # not pulled by the app
        assert put({"ollama_pulled": {"own": ["x:1"]}})[0] == 400                    # the app's own bookkeeping
        code, r = call("/api/local-ai/delete", {"model": "phi4:14b"})
        assert code == 200 and [m["name"] for m in r["models"]] == ["llama3.2:3b"]
    finally:
        fake.close()


def test_project_page_reports_the_same_recording_twice_in_raw(web):
    """raw/ can come to hold a clip twice (copied there by hand, an older upload): the project page says so
    before prepare, not only after."""
    call, ws, tmp = web
    name = call("/api/projects", {"title": "Dup", "format": "bom-dia-cuite", "date": "2026-11-06"})[1]["name"]
    raw = tmp / "episodes" / name / "raw"
    raw.mkdir(exist_ok=True)
    tone(raw / "001_Host.wav", 300)
    tone(raw / "002_Guest.wav", 400)
    tone(raw / "003_Host.wav", 300)
    p = call(f"/api/projects/{name}")[1]
    assert "003_Host.wav is the same file as 001_Host.wav; delete one" in p["warnings"]


def test_tinyasr_language_choice(web, monkeypatch):
    from podcastificator import tinymodels
    monkeypatch.setattr(tinymodels, "find_spec", lambda name: True)
    call, _, _ = web
    catalog = call("/api/projects")[1]["tinyasr"]
    assert catalog["pt"]["pack"] == catalog["en"]["pack"]
    form = {"name": "Tiny", "transcription.model": "tinyasr", "language": "haw"}
    assert call("/api/formats", form)[0] == 400
    code, saved = call("/api/formats", dict(form, language="ky"))
    assert code == 200 and saved["settings"]["language"] == "ky"
    assert saved["settings"]["transcription.model"] == "tinyasr"


def test_tinyasr_unavailable(web, monkeypatch):
    from podcastificator import tinymodels
    monkeypatch.setattr(tinymodels, "find_spec", lambda name: None)
    call, _, _ = web
    assert not call("/api/projects")[1]["tinyasr"]
    assert call("/api/formats", {"name": "Tiny", "transcription.model": "tinyasr"})[0] == 400


def test_import_invalidates_editor_and_refuses_busy_project(tmp_path, prepared_guest):
    from io import BytesIO
    from podcastificator.webui import Busy

    name = prepared_guest(tmp_path).name
    ws = Workspace(tmp_path, transcriber=FakeTranscriber())
    ws.editor(name)
    tone(tmp_path / "008_Host.wav", 780)
    data = (tmp_path / "008_Host.wav").read_bytes()
    with ws._lock(name), pytest.raises(Busy):
        ws.upload(name, "008_Host.wav", BytesIO(data), len(data))
    assert not (tmp_path / name / ".upload").exists()
    ws.upload(name, "008_Host.wav", BytesIO(data), len(data))
    with ws._lock(name), pytest.raises(Busy):
        ws.add_uploads(name)
    assert name in ws._editors
    assert ws.add_uploads(name)["project"]["stage"] == "prepare"
    assert name not in ws._editors


def test_cancel_library_job_rejects_stale_token(web):
    from podcastificator import jobs

    call, ws, tmp = web
    name = ws.create("Demo", "solo")["name"]
    started, resume = threading.Event(), threading.Event()

    def work(ep, log):
        log("start")
        started.set()
        assert resume.wait(10)
        jobs.checkpoint()
        log("end")

    job = ws._start(name, "prepare", work)
    assert started.wait(5)
    route = f"/api/projects/{name}/cancel"
    assert call(route, {"token": "old"}) == (200, {"accepted": False})
    assert call(route, {"token": job["token"]}) == (200, {"accepted": True})
    resume.set()
    state = done(call, name)["job"]
    assert state["cancelled"] and state["log"] == ["start"]


def test_summary_keeps_polling_if_preparation_finishes_during_discovery(tmp_path, monkeypatch):
    from podcastificator import projects

    ws = Workspace(tmp_path)
    name = ws.create("Demo", "solo")["name"]
    resume = threading.Event()

    def work(ep, log):
        assert resume.wait(10)

    def discover(*args, preparing):
        resume.set()
        with ws._lock(name):
            return {"stage": "prepare" if preparing else "edit"}

    ws._start(name, "prepare", work)
    monkeypatch.setattr(projects, "summary", discover)
    pending = ws.summary(name)
    assert pending["busy"] and not pending["job"]["done"]
    finished = ws.summary(name)
    assert not finished["busy"] and finished["job"]["done"] and finished["stage"] == "edit"


def test_web_prompt_updates_share_native_revisions(web):
    from podcastificator import prompts, settings

    call, _, _ = web
    original = call("/api/settings")[1]["aiPrompts"]
    names = original["names"]["revision"]
    order = original["order"]["revision"]
    # A native settings window saves a different prompt after the browser read.
    native = settings.save_instruction("names", {"instruction": "Native names.", "revision": names})
    status, saved = call("/api/settings/instruction/order", {"instruction": "Web order.", "revision": order})
    assert status == 200 and saved["instruction"] == "Web order."
    assert settings.load()["ai_prompts"] == {"names": "Native names.", "order": "Web order."}
    # A stale web save or reset of the same prompt cannot erase the native change.
    for text in ("Stale web names.", None):
        status, _ = call("/api/settings/instruction/names", {"instruction": text, "revision": names})
        assert status == 400
        assert settings.ai_prompt("names") == "Native names."
    status, saved = call("/api/settings/instruction/names", {"instruction": None, "revision": native["revision"]})
    assert status == 200 and saved["instruction"] == prompts.DEFAULTS["names"]
    assert settings.load()["ai_prompts"] == {"order": "Web order."}
    assert call("/api/settings/instruction/unknown", {"instruction": "x", "revision": names})[0] == 400
