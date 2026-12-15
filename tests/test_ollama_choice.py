"""Choosing the Ollama instance and model in Settings, against a fake Ollama server: list, test, pull, remove, the
environment override and that a change applies to the next AI job without a restart."""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from podcastificator import contentorder, localai, settings


class Fake:
    """An Ollama: its models by name, the requests it got, and what /api/pull streams."""

    def __init__(self, models):
        self.models, self.seen, self.chat_model = dict(models), [], None
        self.on_pull = None   # called while /api/pull is being served, before it answers
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, obj, code=200, stream=False):
                data = b"".join(json.dumps(o).encode() + b"\n" for o in obj) if stream else json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                fake.seen.append(("GET", self.path))
                if self.path == "/api/version":
                    return self._send({"version": "0.99.0"})
                if self.path == "/api/tags":
                    return self._send({"models": [{"name": n, "size": s} for n, s in fake.models.items()]})
                self._send({}, 404)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or "{}")
                fake.seen.append(("POST", self.path, body))
                if self.path == "/api/pull":
                    if fake.on_pull:
                        fake.on_pull()
                    if body["model"] == "nope:1b":
                        return self._send([{"status": "pulling manifest"}, {"error": "pull model manifest: file does not exist"}],
                                          stream=True)
                    fake.models[settings.tag(body["model"])] = 4_000_000_000   # Ollama adds :latest
                    steps = [{"status": "pulling manifest"}] + [
                        {"status": "pulling abc", "digest": "abc", "total": 100, "completed": c} for c in (10, 40, 100)
                    ] + [{"status": "success"}]
                    return self._send(steps, stream=True)
                if self.path == "/api/chat":
                    fake.chat_model = body["model"]
                    return self._send({"message": {"content": "[]"}})
                self._send({}, 404)

            def do_DELETE(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or "{}")
                fake.seen.append(("DELETE", self.path, body))
                if fake.models.pop(settings.tag(body["model"]), None) is None:
                    return self._send({"error": "not found"}, 404)
                self._send({})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def ollama():
    f = Fake({"llama3.2:3b": 2_000_000_000, "qwen2.5:7b": 4_700_000_000})
    yield f
    f.close()


@pytest.fixture(autouse=True)
def real_ollama_unavailable(monkeypatch):
    """conftest fakes llm_unavailable; these tests want the real check, and the app's own instance not started."""
    monkeypatch.setattr(contentorder, "llm_unavailable", contentorder.ollama_unavailable)
    monkeypatch.setattr(contentorder, "OLLAMA", None)


def test_the_default_is_the_apps_own_instance_and_model():
    assert settings.load()["ollama"] is None and contentorder.own_instance()
    assert contentorder.model() == contentorder.MODEL and contentorder.ollama_url() is None
    st = localai.status()
    assert st["instance"] == "own" and st["ollamaModel"] == contentorder.MODEL and st["instanceEnv"] is None


def test_the_instance_choice_is_checked_and_normalised():
    assert settings.save({"ollama": "http://10.0.0.5:11434/"})["ollama"] == "http://10.0.0.5:11434"
    assert settings.save({"ollama": "own"})["ollama"] is None
    assert settings.save({"ollama": "system"})["ollama"] == "system"
    for bad in ("ftp://x", "localhost:11434", "http://", 3, "http://user:pw@host:11434", "http://host:11434/api/x",
                "http://host?x=1", "http://host#f", "http://host:99999", "file:///etc/passwd", "http://a b"):
        with pytest.raises(ValueError, match="ollama"):
            settings.save({"ollama": bad})
    with pytest.raises(ValueError, match="ollama_model"):
        settings.save({"ollama_model": "bad name"})


def test_test_reports_reachable_with_the_version_or_not(ollama):
    assert localai.test()["ok"] is False                           # the app's own: not started yet
    settings.save({"ollama": ollama.url})
    assert localai.test() == {"ok": True, "url": ollama.url, "version": "0.99.0"}
    settings.save({"ollama": "http://127.0.0.1:1"})
    gone = localai.test()
    assert gone["ok"] is False and "cannot reach" in gone["error"]
    with pytest.raises(TypeError):
        localai.test("http://169.254.169.254")                     # no address comes from the caller


def test_models_lists_name_and_size_and_marks_the_ones_the_app_pulled(ollama):
    settings.save({"ollama": ollama.url, "ollama_pulled": {ollama.url: ["qwen2.5:7b"], "own": ["llama3.2:3b"]}})
    assert localai.models() == [{"name": "llama3.2:3b", "size": 2_000_000_000, "pulled": False},
                                {"name": "qwen2.5:7b", "size": 4_700_000_000, "pulled": True}]
    settings.save({"ollama": "http://127.0.0.1:1"})
    with pytest.raises(RuntimeError, match="cannot reach"):
        localai.models()


def test_pull_streams_progress_into_the_log_and_remembers_what_it_added(ollama):
    settings.save({"ollama": ollama.url})
    log = []
    localai.pull_model("phi4:14b", log.append)
    assert ("POST", "/api/pull", {"model": "phi4:14b", "stream": True}) in ollama.seen
    assert log[0].startswith("Pulling phi4:14b") and "pulling abc 40%" in log and log[-1] == "phi4:14b is ready."
    assert settings.get("ollama_pulled") == {ollama.url: ["phi4:14b"]}
    localai.pull_model("llama3.2:3b", log.append)                   # already there: not the app's to remove
    assert settings.get("ollama_pulled") == {ollama.url: ["phi4:14b"]}


def test_a_model_pulled_without_a_tag_is_recorded_and_removed_as_name_latest(ollama):
    settings.save({"ollama": ollama.url})
    localai.pull_model("mistral", lambda m: None)                   # Ollama lists it as mistral:latest
    assert settings.get("ollama_pulled") == {ollama.url: ["mistral:latest"]}
    assert [m["pulled"] for m in localai.models() if m["name"] == "mistral:latest"] == [True]
    settings.save({"ollama_model": "mistral"})
    with pytest.raises(ValueError, match="in use"):
        localai.remove_model("mistral:latest")                      # the in-use check normalises too
    settings.save({"ollama_model": None})
    localai.remove_model("mistral")
    assert "mistral:latest" not in ollama.models and settings.get("ollama_pulled") is None


def test_the_pulled_record_is_per_instance_so_another_instances_copy_is_never_removed(ollama):
    other = Fake({"qwen2.5:7b": 1})
    try:
        settings.save({"ollama": ollama.url})
        localai.pull_model("qwen2.5:7b", lambda m: None)            # already on this one: not recorded
        settings.save({"ollama": other.url, "ollama_pulled": {ollama.url: ["qwen2.5:7b"]}})
        assert [m["pulled"] for m in localai.models()] == [False]   # other's own copy is not offered for Remove
        with pytest.raises(ValueError, match="not pulled by podcastificator"):
            localai.remove_model("qwen2.5:7b")
        assert not [r for r in other.seen if r[0] == "DELETE"]
    finally:
        other.close()


def test_a_pull_is_recorded_under_the_instance_it_started_on_even_if_the_choice_changes_meanwhile(ollama):
    other = Fake({"phi4:14b": 1})   # the other instance already has the model
    try:
        settings.save({"ollama": ollama.url})
        ollama.on_pull = lambda: settings.save({"ollama": other.url})    # the user switches during the pull
        localai.pull_model("phi4:14b", lambda m: None)
        assert settings.get("ollama_pulled") == {ollama.url: ["phi4:14b"]}
        assert localai.pulled() == [] and [m["pulled"] for m in localai.models()] == [False]   # on other: not removable
        with pytest.raises(ValueError, match="not pulled by podcastificator"):
            localai.remove_model("phi4:14b")
        assert not [r for r in other.seen if r[0] == "DELETE"]
    finally:
        other.close()


def test_the_own_instance_is_keyed_by_its_models_folder_not_its_port(monkeypatch, tmp_path):
    monkeypatch.setattr(localai, "_models_env", lambda: {"OLLAMA_MODELS": str(tmp_path / "a")})
    a = localai.instance_key()
    monkeypatch.setattr(localai, "_models_env", lambda: {"OLLAMA_MODELS": str(tmp_path / "b")})
    assert a == f"own:{tmp_path / 'a'}" and localai.instance_key() == f"own:{tmp_path / 'b'}" != a
    monkeypatch.setattr(contentorder, "OLLAMA", "http://127.0.0.1:5555")      # another port, same folder: same key
    assert localai.instance_key() == f"own:{tmp_path / 'b'}"
    settings.save({"ollama": "system"})
    assert localai.instance_key() == "system"


def test_the_own_instance_not_started_says_not_running_instead_of_crashing(monkeypatch):
    monkeypatch.setattr(localai, "binary", lambda: None)             # not installed either: nothing can start it
    assert contentorder.ollama_url() is None
    with pytest.raises(RuntimeError, match="ollama not running"):
        localai.pull_model("phi4:14b", lambda m: None)
    with pytest.raises(ValueError, match="not pulled"):               # nothing recorded: no need to start anything
        localai.remove_model("phi4:14b")
    settings.save({"ollama_pulled": {localai.instance_key(): ["phi4:14b"]}})
    with pytest.raises(RuntimeError, match="ollama not running"):    # recorded, but not installed: cannot be started
        localai.remove_model("phi4:14b")
    assert localai.instance_key().startswith("own:")                 # no crash with OLLAMA unset
    localai.start_pull("phi4:14b")
    while localai.JOB["running"]:
        time.sleep(0.01)
    assert "ollama not running" in localai.JOB["error"]


def test_a_started_own_instance_is_keyed_by_the_folder_it_was_started_on(monkeypatch, tmp_path):
    class Running:
        def poll(self):
            return None

    monkeypatch.setattr(localai, "PROC", Running())
    monkeypatch.setattr(localai, "OWN_FOLDER", str(tmp_path / "started"))
    monkeypatch.setattr(localai, "_models_env", lambda: {"OLLAMA_MODELS": str(tmp_path / "now")})   # what a new start would use
    assert localai.instance_key() == f"own:{tmp_path / 'started'}"


def test_the_pulled_record_cannot_be_set_through_the_settings_api():
    from podcastificator import webui
    with pytest.raises(ValueError, match="kept by the app"):
        webui.save_settings(None, {"ollama_pulled": {"own": ["x:1"]}})
    assert settings.get("ollama_pulled") is None


def test_setup_on_another_instance_installs_and_runs_nothing_and_only_pulls(ollama, monkeypatch):
    fake = Fake({})
    try:
        settings.save({"ollama": fake.url})
        monkeypatch.setattr(localai, "binary", lambda: None)        # no ollama anywhere
        monkeypatch.setattr(localai, "FLATPAK", True)
        monkeypatch.setattr(localai, "fetch", lambda *a, **k: pytest.fail("downloaded Ollama"))
        monkeypatch.setattr(localai, "serve", lambda *a, **k: pytest.fail("started Ollama"))
        ran = []
        log = []
        localai.install(log.append, run=lambda *a, **k: ran.append(a))
        assert ran == [] and "Installing Ollama..." not in log
        assert [r[1] for r in fake.seen if r[0] == "POST"] == ["/api/pull"]
        assert fake.seen[-1][2]["model"] == contentorder.model()
        monkeypatch.setattr(localai, "FLATPAK", False)               # outside the Flatpak start() warns about sudo...
        monkeypatch.setattr(localai, "install", lambda log: None)
        assert not any("sudo" in m for m in localai.start()["log"])   # ...but not for an instance of someone else
        while localai.JOB["running"]:
            time.sleep(0.01)
        settings.save({"ollama": None})
        assert any("sudo" in m for m in localai.start()["log"])         # the app's own: it may install, so it warns
        while localai.JOB["running"]:                                   # its thread must end before monkeypatch undoes install
            time.sleep(0.01)
    finally:
        fake.close()


def test_a_failed_pull_says_why_and_a_bad_name_is_refused(ollama):
    settings.save({"ollama": ollama.url})
    with pytest.raises(RuntimeError, match="file does not exist"):
        localai.pull_model("nope:1b", lambda m: None)
    assert settings.get("ollama_pulled") is None
    with pytest.raises(ValueError):
        localai.pull_model("a b; rm", lambda m: None)


def test_start_pull_runs_in_the_job_log(ollama):
    settings.save({"ollama": ollama.url})
    assert localai.start_pull("phi4:14b")["running"]
    for _ in range(200):
        if not localai.JOB["running"]:
            break
        time.sleep(0.02)
    assert localai.JOB["error"] == "" and localai.JOB["log"][-1] == "phi4:14b is ready."
    localai.start_pull("nope:1b")
    for _ in range(200):
        if not localai.JOB["running"]:
            break
        time.sleep(0.02)
    assert "file does not exist" in localai.JOB["error"]


def test_only_a_model_the_app_pulled_can_be_removed(ollama):
    settings.save({"ollama": ollama.url, "ollama_pulled": {ollama.url: ["qwen2.5:7b"]}})
    with pytest.raises(ValueError, match="not pulled by podcastificator"):
        localai.remove_model("llama3.2:3b")
    settings.save({"ollama_model": "qwen2.5:7b"})
    with pytest.raises(ValueError, match="in use"):
        localai.remove_model("qwen2.5:7b")
    settings.save({"ollama_model": None})
    localai.remove_model("qwen2.5:7b")
    assert ("DELETE", "/api/delete", {"model": "qwen2.5:7b"}) in ollama.seen
    assert "qwen2.5:7b" not in ollama.models and settings.get("ollama_pulled") is None


def test_switching_instance_or_model_applies_to_the_next_job_without_a_restart(ollama):
    other = Fake({"qwen2.5:7b": 1})
    try:
        settings.save({"ollama": ollama.url})
        assert contentorder.llm_unavailable() is None
        contentorder.default_ask("hi")
        assert ollama.chat_model == "llama3.2:3b"
        settings.save({"ollama_model": "qwen2.5:7b"})
        assert contentorder.model_label() == "qwen2.5:7b" and contentorder.llm_unavailable() is None
        contentorder.default_ask("hi")
        assert ollama.chat_model == "qwen2.5:7b"
        settings.save({"ollama": other.url})                       # the other instance has qwen only
        contentorder.default_ask("hi")
        assert other.chat_model == "qwen2.5:7b"
        settings.save({"ollama_model": "llama3.2:3b"})
        assert contentorder.llm_unavailable() == "model not pulled (ollama pull llama3.2:3b)"
    finally:
        other.close()


def test_the_system_instance_is_the_default_ollama_port():
    settings.save({"ollama": "system"})
    assert contentorder.ollama_url() == "http://127.0.0.1:11434" and not contentorder.own_instance()
    assert not localai.startable(localai.NOT_RUNNING)              # never started by the app


def test_an_unreachable_other_instance_is_not_started_and_says_where(monkeypatch):
    settings.save({"ollama": "http://127.0.0.1:1"})
    assert contentorder.llm_unavailable() == "ollama not reachable at http://127.0.0.1:1"
    monkeypatch.setattr(localai.shutil, "which", lambda n: "/usr/bin/ollama")
    assert not localai.startable(contentorder.llm_unavailable())


def test_the_environment_still_overrides_the_saved_choice(ollama, monkeypatch):
    other = Fake({"phi4:14b": 1})
    try:
        settings.save({"ollama": "http://127.0.0.1:1", "ollama_model": "llama3.2:3b"})
        monkeypatch.setenv("PODCASTIFICATOR_OLLAMA", other.url)
        monkeypatch.setenv("PODCASTIFICATOR_LLM", "phi4:14b")
        st = localai.status()
        assert st["url"] == other.url and st["ollamaModel"] == "phi4:14b" and st["ready"]
        assert st["instanceEnv"] == "PODCASTIFICATOR_OLLAMA" and st["modelEnv"] == "PODCASTIFICATOR_LLM"
        assert contentorder.own_instance()                          # the env names where the app starts its own
    finally:
        other.close()


def test_a_note_on_the_size_of_the_model():
    assert "small" in localai.size_note("llama3.2:3b")
    assert "balance" in localai.size_note("qwen2.5:7b") and "balance" in localai.size_note("llama3.1:8b")
    assert "large" in localai.size_note("phi4:14b") and "large" in localai.size_note("llama3.3:70b")
    assert localai.size_note("mistral:latest") is None
