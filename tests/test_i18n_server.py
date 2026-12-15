"""The server's user-facing errors are catalogue keys: English as text, the language of the request on the wire."""
import json
import threading
import urllib.error
import urllib.request

import pytest

from podcastificator import i18n, localai, notices, settings
from podcastificator.webui import Busy, Workspace, server


@pytest.fixture
def api(tmp_path):
    (tmp_path / "episodes").mkdir()
    srv = server(port=0, ws=Workspace(tmp_path / "episodes"))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def call(method, path, body=None, lang=None):
        headers = {"Accept-Language": lang} if lang else {}
        req = urllib.request.Request(base + path, None if body is None else json.dumps(body).encode(), headers, method=method)
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            raw = e.read().decode()
            return e.code, json.loads(raw) if e.headers["Content-Type"] == "application/json" else {"error": raw}   # a page's 404 is text

    yield call
    srv.shutdown()


def test_a_coded_error_is_english_as_text_and_translated_on_request():
    e = i18n.Invalid("err.no_project", value=repr("x"))
    assert str(e) == "no project 'x'" and isinstance(e, ValueError)
    assert e.message("en") == "no project 'x'"
    assert e.message("pt-BR") == "Projeto 'x' não encontrado"
    assert i18n.message(e, "pt-BR") == "Projeto 'x' não encontrado" and i18n.message(ValueError("plain")) == "plain"
    assert i18n.error_body(e) == {"error": "no project 'x'", "code": "err.no_project", "values": {"value": "'x'"}}


def test_the_error_classes_keep_their_python_types():
    assert issubclass(Busy, RuntimeError) and issubclass(i18n.Missing, LookupError)
    with pytest.raises(ValueError, match="not true or false"):
        settings.save({"notifications": "yes"})


def test_the_api_answers_the_translated_error_and_a_stable_code(api):
    code, body = api("PUT", "/api/settings", {"appearance": "blue"}, lang="pt-BR")
    assert code == 400 and body["code"] == "err.appearance" and body["values"]["value"] == "'blue'"
    assert body["error"] == "appearance: 'blue' não é um destes: system, light, dark"
    code, body = api("PUT", "/api/settings", {"appearance": "blue"})
    assert code == 400 and body["error"] == "appearance: 'blue' is not one of system, light, dark" and body["code"] == "err.appearance"
    code, body = api("POST", "/api/projects/nope/prepare", {}, lang="pt-BR")
    assert code == 404 and body["code"] == "err.no_project" and body["error"] == "Projeto 'nope' não encontrado"
    code, body = api("POST", "/api/projects/nope/prepare", {}, lang="en-US,en;q=0.9")
    assert code == 404 and body["error"] == "no project 'nope'"
    assert api("GET", "/api/projects/nope", lang="pt-BR") == (404, {"error": "Projeto 'nope' não encontrado"})   # a GET answers plain text


def test_a_plain_error_is_wrapped_and_a_coded_one_is_not(api):
    code, body = api("POST", "/api/projects", {"title": "t", "format": "bom-dia-cuite", "date": "not a date"}, lang="pt-BR")
    assert code == 400 and body["error"].startswith("requisição inválida: ") and "code" not in body
    code, body = api("POST", "/api/projects", {"title": "t", "format": "nope"}, lang="pt-BR")
    assert code == 400 and body["code"] == "err.no_format" and not body["error"].startswith("requisição")


def test_quit_while_busy_asks_first_and_keeps_the_running_list(api, monkeypatch):
    monkeypatch.setitem(localai.JOB, "running", True)
    code, body = api("POST", "/api/quit", {}, lang="pt-BR")
    assert code == 409 and body["code"] == "err.still_running"
    assert body["running"] == ["configuração da IA local"] and body["error"] == "ainda em andamento: configuração da IA local"


def test_the_header_counts_only_when_the_setting_is_system(api):
    assert api("POST", "/api/projects/x/prepare", {}, lang="pt-BR")[1]["error"].startswith("Projeto")
    settings.save({"language_ui": "en"})
    assert api("POST", "/api/projects/x/prepare", {}, lang="pt-BR")[1]["error"].startswith("no project")
    settings.save({"language_ui": "pt-BR"})
    assert api("POST", "/api/projects/x/prepare", {}, lang="en")[1]["error"].startswith("Projeto")


def test_the_reasons_the_status_gives_are_worded_in_the_language_in_use(api):
    from podcastificator import aiprovider
    assert aiprovider.reason_text("model not pulled (ollama pull llama3.2:3b)", "pt-BR") == "modelo não baixado (ollama pull llama3.2:3b)"
    assert aiprovider.reason_text("llm: Claude (Anthropic API) refused the API key", "pt-BR") == "llm: Claude (Anthropic API) recusou a chave de API"
    assert aiprovider.reason_text("llm: ConnectionError", "pt-BR") == "llm: ConnectionError" and aiprovider.reason_text(None) is None
    status = api("GET", "/api/local-ai", lang="pt-BR")[1]
    assert status["reason"] == "ollama não está em execução (ollama serve)"
    assert localai.NOT_RUNNING == "ollama not running (ollama serve)"


def test_notices_are_worded_in_the_language_in_use():
    assert notices.describe("prepare", "ep", None, "boom") == ("Prepare failed", "ep: boom", False)
    assert notices.describe("render", "ep", {"score": {"overall": 92}}, None) == ("Render done", "ep: score 92", True)
    i18n._current.set("pt-BR")
    try:
        assert notices.describe("prepare", "ep", None, "boom")[0] == "Preparo falhou"
        assert notices.describe("render", "ep", {"score": 92}, None)[1] == "ep: nota 92"
    finally:
        i18n._current.set(None)


def test_choosing_the_language():
    assert i18n.from_env({"LANGUAGE": "pt_BR:en", "LANG": "en_US.UTF-8"}) == "pt-BR"
    assert i18n.from_env({"LANGUAGE": "", "LC_ALL": "C", "LANG": "pt_BR.UTF-8"}) == "pt-BR"
    assert i18n.from_env({"LANG": "de_DE.UTF-8"}) == "en" and i18n.from_env({}) == "en"
    assert i18n.from_header("pt-BR,pt;q=0.9,en;q=0.8") == "pt-BR"
    assert i18n.from_header("fr, en;q=0.5") == "en" and i18n.from_header("fr, de") is None and i18n.from_header(None) is None
    assert i18n.from_header("en;q=0.4, pt;q=0.8") == "pt-BR" and i18n.from_header("pt;q=0, en") == "en"
    assert i18n.choose("en", "pt-BR") == "en" and i18n.choose("pt-BR", "en") == "pt-BR"
    assert i18n.choose(None, "pt-BR", env={"LANG": "en"}) == "pt-BR"
    assert i18n.choose(None, "pt-BR", window=True, env={"LANG": "en"}) == "en"   # the window's own environment
    assert i18n.choose(None, "fr", env={"LANG": "pt_BR"}) == "pt-BR"


def test_the_catalogue_covers_the_server_keys():
    en, pt = i18n.catalogue("en"), json.loads((i18n.DIR / "pt-BR.json").read_text(encoding="utf-8"))
    missing = sorted(k for k in en if k.split(".")[0] in ("err", "status", "notice", "log", "note") and k not in pt)
    assert not missing
