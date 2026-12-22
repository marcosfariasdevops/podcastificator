"""The AI features switched off in Settings: the episode page hides them, their endpoints refuse them with a reason,
prepare skips the order check quietly, and off for the whole AI stops the app's own ollama serve. No model runs."""
import json
import re
import threading
import urllib.error
import urllib.request

import pytest

from podcastificator import aiprovider, i18n, localai, settings, webui
from podcastificator.webui import FeatureOff, server

from test_prepare_order import FakeTranscriber, make, meta
from test_webui import finish, split_editor

NO_ASK = {"retakes": "retakes", "fitcuts": "fit_cuts", "eptext": "episode_text", "names": "suggest_names", "order": "check_order", "review": "review", "fillers": "find_fillers", "topics": "topics"}


def ai_refusal(feature):
    """Why the feature may not run, as its English text."""
    return str(e) if (e := settings.ai_refusal_error(feature)) else None


def test_every_feature_is_on_by_default_and_only_the_ones_off_are_stored():
    assert settings.ai_enabled() and all(settings.ai_enabled(f) for f in settings.AI_FEATURES)
    saved = settings.save({"ai_features": {"retakes": False, "names": True}})
    assert saved["ai_features"] == {"retakes": False}
    assert not settings.ai_enabled("retakes") and settings.ai_enabled("names") and settings.ai_enabled()
    settings.save({"ai_features": {"retakes": True}})
    assert settings.load()["ai_features"] is None and "ai_features" not in json.loads(settings.FILE.read_text())
    assert settings.save({"ai_on": False})["ai_on"] is False
    assert not settings.ai_enabled() and not settings.ai_enabled("names")
    settings.save({"ai_on": None})
    assert settings.ai_enabled() and "ai_on" not in json.loads(settings.FILE.read_text())


def test_a_bad_switch_is_refused_with_a_message():
    with pytest.raises(ValueError, match="ai_on: 'yes' is not true or false"):
        settings.save({"ai_on": "yes"})
    with pytest.raises(ValueError, match="unknown feature 'cooking'"):
        settings.save({"ai_features": {"cooking": False}})
    with pytest.raises(ValueError, match="object of feature to true or false"):
        settings.save({"ai_features": ["retakes"]})
    with pytest.raises(ValueError, match="object of feature to true or false"):
        settings.save({"ai_features": {"retakes": "no"}})
    assert not settings.FILE.exists()


def test_the_refusal_names_the_feature_or_the_whole_ai():
    assert ai_refusal("retakes") is None
    settings.save({"ai_features": {"retakes": False}})
    assert "'Retakes and production talk' is off" in ai_refusal("retakes")
    assert ai_refusal("names") is None
    settings.save({"ai_on": False})
    assert ai_refusal("names").startswith("the AI is off")


@pytest.mark.parametrize("feature", list(NO_ASK))
def test_a_feature_that_is_off_refuses_its_job_even_with_a_model_given(tmp_path, prepared_guest, feature):
    ep, ed = split_editor(tmp_path, prepared_guest)
    sel = ed._selection(ed._text())
    ed.max_duration = 1
    settings.save({"ai_features": {feature: False}})
    others = [f for f in NO_ASK if f != feature]
    assert ed.state()["aiFeatures"] == {f: f != feature for f in settings.AI_FEATURES}
    args = () if feature in ("names", "order") else (sel,)
    with pytest.raises(FeatureOff, match="is off"):
        getattr(ed, NO_ASK[feature])(*args, ask=lambda p: "[]")
    assert ed.job is None   # nothing started
    assert others   # the other features are not touched by this switch
    assert ai_refusal(others[0]) is None


def test_the_whole_ai_off_refuses_every_feature(tmp_path, prepared_guest):
    ep, ed = split_editor(tmp_path, prepared_guest)
    sel = ed._selection(ed._text())
    settings.save({"ai_on": False})
    assert not any(ed.state()["aiFeatures"].values())
    for feature, method in NO_ASK.items():
        with pytest.raises(FeatureOff, match="the AI is off"):
            getattr(ed, method)(*(() if feature in ("names", "order") else (sel,)))


def test_the_switches_hold_for_a_cloud_provider_too(tmp_path, prepared_guest, monkeypatch):
    ep, ed = split_editor(tmp_path, prepared_guest)
    monkeypatch.setattr(aiprovider, "provider", lambda: "anthropic")
    settings.save({"ai_features": {"eptext": False}})
    with pytest.raises(FeatureOff):
        ed.episode_text(ed._selection(ed._text()))


def test_the_endpoints_answer_403_with_the_reason_and_the_others_still_work(tmp_path, prepared_guest):
    ep, ed = split_editor(tmp_path, prepared_guest)
    srv = server(ed, 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    body = json.dumps(webui._dump(ed._selection(ed._text()))).encode()

    def post(path):
        try:
            with urllib.request.urlopen(urllib.request.Request(base + path, body, method="POST")) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)
    try:
        settings.save({"ai_features": {f: False for f in ("retakes", "fitcuts", "eptext", "names", "order")}})
        for path in ("/api/retakes", "/api/fit-cuts", "/api/episode-text", "/api/names", "/api/order"):
            code, got = post(path)
            assert code == 403 and "is off: turn it on under Settings" in got["error"], path
        assert ed.job is None
        settings.save({"ai_features": {"retakes": True}})
        code, got = post("/api/retakes")
        assert code == 200 and got["kind"] == "retakes"
        finish(ed, got)
        settings.save({"ai_on": False})
        assert post("/api/retakes")[0] == 403
    finally:
        srv.shutdown()
        srv.server_close()


def test_prepare_skips_the_order_check_when_it_is_off(tmp_path, prepared_order_clips):
    asked = []

    def ask(prompt):
        asked.append(prompt)
        return '["001","004","003","002"]'
    settings.save({"ai_features": {"order": False}})
    ep = make(tmp_path, prepared_order_clips, uncertain=False)
    w = ep.prepare(log=lambda m: None, transcriber=FakeTranscriber(), ask=ask)
    assert asked == [] and not any("local model" in x or "AI" in x for x in w)
    assert "llm" not in (meta(ep).get("auto_order") or {}).get("orders", {})


def test_prepare_orders_by_content_without_the_model_and_without_a_note_when_it_is_off(tmp_path, prepared_order_clips):
    (tmp_path / "on").mkdir()
    ep = make(tmp_path / "on", prepared_order_clips)
    w = ep.prepare(log=lambda m: None, transcriber=FakeTranscriber())   # on, but no model here
    assert any("content (local model) not used" in x for x in w)
    settings.save({"ai_features": {"order": False}})
    (tmp_path / "off").mkdir()
    ep = make(tmp_path / "off", prepared_order_clips)
    w = ep.prepare(log=lambda m: None, transcriber=FakeTranscriber())
    assert not any("local model" in x for x in w) and any("Content (heuristic)" in x for x in w)
    assert "llm" not in meta(ep)["auto_order"]["unavailable"]


def test_other_features_stay_on_when_the_order_check_is_off(tmp_path, prepared_order_clips):
    settings.save({"ai_features": {"retakes": False}})
    ep = make(tmp_path, prepared_order_clips, uncertain=False)
    ep.prepare(log=lambda m: None, transcriber=FakeTranscriber(), ask=lambda p: '["001","004","003","002"]')
    assert meta(ep)["auto_order"]["orders"]["llm"] == ["001", "004", "003", "002"]


def test_the_whole_ai_off_does_not_start_the_own_ollama_and_says_why(monkeypatch):
    started = []
    monkeypatch.setattr(localai, "serve", lambda log=print: started.append(1))
    monkeypatch.setattr(localai, "binary", lambda: "/x/ollama")
    assert localai.ensure() == "ollama not running (ollama serve)" and started == [1]   # on: it starts it
    settings.save({"ai_on": False})
    assert localai.ensure() == "the AI is off in Settings" and started == [1]


def test_saving_off_stops_the_own_ollama_and_a_single_feature_does_not(tmp_path, monkeypatch):
    stopped = []
    monkeypatch.setattr(localai, "stop", lambda: stopped.append(1))
    ws = webui.Workspace(tmp_path)
    webui.save_settings(ws, {"ai_features": {"names": False}})
    assert stopped == []
    got = webui.save_settings(ws, {"ai_on": False})
    assert stopped == [1] and got["saved"]["ai_on"] is False and got["aiFeatures"] == settings.AI_FEATURES
    webui.save_settings(ws, {"ai_on": True})
    assert settings.ai_enabled("order")


def test_saving_another_setting_while_the_ai_is_off_does_not_stop_ollama_again(tmp_path, monkeypatch):
    stopped = []
    monkeypatch.setattr(localai, "stop", lambda: stopped.append(1))
    ws = webui.Workspace(tmp_path)
    webui.save_settings(ws, {"ai_on": False})
    assert stopped == [1]
    webui.save_settings(ws, {"notifications": False})
    webui.save_settings(ws, {"ai_on": False})
    assert stopped == [1]


def test_setup_pull_and_removal_are_refused_while_the_ai_is_off(monkeypatch):
    started = []
    monkeypatch.setattr(localai, "serve", lambda log=print: started.append(1))
    monkeypatch.setattr(localai, "binary", lambda: "/x/ollama")
    settings.save({"ai_on": False})
    for call in (localai.start, lambda: localai.start_pull("llama3.2:3b"), lambda: localai.remove_model("llama3.2:3b")):
        with pytest.raises(ValueError, match="the AI is off in Settings"):
            call()
    with pytest.raises(RuntimeError, match="the AI is off"):
        localai.ensure_own()
    assert started == [] and not localai.JOB["running"] and localai.status()["aiOn"] is False


def test_sorting_hides_the_models_order_and_its_reason_while_the_order_check_is_off(tmp_path, prepared_guest):
    from podcastificator import autoorder
    ep, ed = split_editor(tmp_path, prepared_guest)
    ids = sorted(ed.sources)
    ed.auto = autoorder.AutoOrder(orders={"llm": ids[::-1]})
    assert "llm" in [o["method"] for o in ed.state()["sorting"]["options"]]
    settings.save({"ai_features": {"order": False}})
    assert "llm" not in [o["method"] for o in ed.state()["sorting"]["options"]]


def test_turning_the_ai_off_is_refused_while_a_job_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(localai, "stop", lambda: None)
    ws = webui.Workspace(tmp_path)
    (tmp_path / "show").mkdir()
    ws._locks["show"] = threading.Lock()
    with ws._locks["show"]:
        with pytest.raises(ValueError, match="a job is running"):
            webui.save_settings(ws, {"ai_on": False})
    assert settings.ai_enabled()


def test_the_pages_have_the_switches():
    editor_page, projects = webui.PAGE.read_text(), (webui.PAGE.parent / "projects.html").read_text()
    assert "const aiOn = kind" in editor_page and "aiFeatures:d.aiFeatures" in editor_page
    assert "AI.filter(f => aiOn(f.k))" in editor_page and editor_page.count("aiOff()") == 2   # defined, and shown once at most
    kinds = set(re.findall(r"^  \{ k:'(\w+)'", editor_page, re.M))
    assert kinds == set(settings.AI_FEATURES) and all(f"editor.as.{k}" in i18n.catalogue("en") for k in kinds)
    assert 'id="aif-on"' in projects and "data-aif" in projects and "wireAiFeatures(g)" in projects
