"""Notices: what a finished job tells the window, when it is queued, and what the window shows."""
import json
import threading
import time
import urllib.request

import pytest

from podcastificator import desktop, notices, settings, webui
from podcastificator.notices import Bus


@pytest.fixture
def bus(monkeypatch):
    b = Bus()
    monkeypatch.setattr(notices, "BUS", b)
    return b


def test_a_done_job_reads_as_its_result_and_a_failed_one_as_its_error():
    assert notices.describe("export", "show-1", {"name": "show-v2.mp3", "score": {"overall": 87.5}}, None) == (
        "Export done", "show-1: score 87.5 - show-v2.mp3", True)
    assert notices.describe("prepare", "show-1", {"warnings": []}, None) == ("Prepare done", "show-1", True)
    assert notices.describe("retakes", None, {}, None) == ("Retakes search done", "", True)
    assert notices.describe("export", "show-1", None, "ffmpeg failed") == ("Export failed", "show-1: ffmpeg failed", False)


def test_nothing_is_queued_until_the_window_attaches_or_while_the_setting_is_off(bus):
    bus.publish("export", "a")
    assert bus.drain() == []
    bus.attached = True
    bus.publish("export", "a", {"name": "a-v1.mp3"})
    settings.save({"notifications": False})
    bus.publish("export", "b")
    settings.save({"notifications": True})
    bus.publish("prepare", "c")
    assert [(n.project, n.title) for n in bus.drain()] == [("a", "Export done"), ("c", "Prepare done")]
    assert bus.drain() == []


def test_the_setting_is_on_by_default_and_takes_only_true_or_false():
    assert settings.get("notifications") is True
    assert settings.save({"notifications": False})["notifications"] is False
    assert settings.save({"notifications": None})["notifications"] is True
    settings.save({"local_ai": "no"})
    assert "notifications" not in json.loads(settings.FILE.read_text())   # a default is not stored
    with pytest.raises(ValueError, match="not true or false"):
        settings.save({"notifications": "yes"})


def test_the_window_shows_notices_only_while_it_is_not_the_active_one():
    found = [notices.Notice("a", "Export done", "a", True)]
    assert desktop.to_show(found, focused=True) == []
    assert desktop.to_show(found, focused=False) == found


def test_a_notification_opens_the_episode():
    assert desktop.episode_url("http://127.0.0.1:4000/", "my show-1") == "http://127.0.0.1:4000/#my%20show-1"
    assert desktop.episode_url("http://127.0.0.1:4000/", None) == "http://127.0.0.1:4000/"
    assert desktop.episode_url("http://127.0.0.1:4000/", "my show-1", editor=True) == "http://127.0.0.1:4000/p/my%20show-1/"


B = "http://127.0.0.1:4000/"


@pytest.mark.parametrize("current, project, editor, goes", [
    (B + "p/a/", "a", True, None),                 # the editor already shows it: keep its unsaved edits and result
    (B + "p/a/#x", "a", True, None),
    (B + "p/a/", "a", False, None),                # a prepare ended while its editor is open
    (B + "#a", "a", False, None),                  # the projects page is on that episode
    (B + "#a", "a", True, B + "p/a/"),             # an editor job: only the editor holds the result
    (B + "#b", "a", False, B + "#a"),
    (B + "p/b/", "a", True, B + "p/a/"),
    (B + "#settings", "a", False, B + "#a"),
    (None, "a", False, B + "#a"),
    (B + "p/a/", None, False, B),
])
def test_a_click_reloads_only_when_the_page_is_not_already_on_the_episode(current, project, editor, goes):
    assert desktop.target(current, B, project, editor) == goes


def test_an_editor_job_notice_says_so(bus, tmp_path):
    bus.attached = True
    ws = webui.Workspace(tmp_path)
    ws._ended("a", webui.Job(1, "retakes", result={}), editor=True)
    ws._ended("a", webui.Job(2, "export", result={}))
    assert [n.editor for n in bus.drain()] == [True, False]


def test_ended_publishes_one_notice_for_its_project(bus, tmp_path):
    bus.attached = True
    ws = webui.Workspace(tmp_path)
    job = webui.Job(1, "export", result={"name": "x-v1.mp3", "score": {"overall": 90}})
    ws._ended("x", job)
    assert [(n.project, n.title, n.ok) for n in bus.drain()] == [("x", "Export done", True)]


def test_a_job_started_through_the_workspace_ends_in_a_notice(bus, tmp_path):
    bus.attached = True
    ws = webui.Workspace(tmp_path)
    (tmp_path / "show").mkdir()
    (tmp_path / "show" / "episode.yaml").write_text("format: bom-dia-cuite\n")

    def work(ep, log):
        raise RuntimeError("no audio")

    ws._start("show", "export", work)
    got = []
    for _ in range(100):   # the thread publishes just after it releases the lock
        if got := bus.drain():
            break
        time.sleep(0.05)
    assert [(n.project, n.title, n.body, n.ok) for n in got] == [("show", "Export failed", "show: no audio", False)]


def test_settings_page_data_says_whether_a_window_takes_the_notices(bus, tmp_path):
    ws = webui.Workspace(tmp_path)
    assert webui.settings_status(ws)["window"] is False
    bus.attached = True
    assert webui.settings_status(ws)["window"] is True
    assert webui.settings_status(ws)["saved"]["notifications"] is True


def test_put_settings_saves_the_switch(tmp_path):
    srv = webui.server(port=0, ws=webui.Workspace(tmp_path))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        req = urllib.request.Request(base + "/api/settings", data=json.dumps({"notifications": False}).encode(),
                                     method="PUT", headers={"Origin": base})
        assert json.load(urllib.request.urlopen(req))["saved"]["notifications"] is False
    finally:
        srv.shutdown()
        srv.server_close()
