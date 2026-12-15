"""settings.json: defaults, checks, the environment override and the old local-ai marker."""
import json

import pytest

from podcastificator import portal, settings


def test_a_missing_or_broken_file_reads_as_the_defaults():
    assert settings.load() == settings.DEFAULTS
    settings.FILE.parent.mkdir(parents=True)
    settings.FILE.write_text("{not json")
    assert settings.load() == settings.DEFAULTS
    settings.FILE.write_text(json.dumps({"episodes": "/x", "gone": 1}))   # a key from an older version is ignored
    assert settings.load() == {**settings.DEFAULTS, "episodes": "/x"}


def test_save_merges_and_none_restores_the_default(tmp_path):
    settings.save({"episodes": str(tmp_path / "shows")})
    settings.save({"local_ai": "no"})
    assert settings.load() == {**settings.DEFAULTS, "episodes": str(tmp_path / "shows"), "local_ai": "no"}
    settings.save({"episodes": None})
    assert settings.load()["episodes"] is None and "episodes" not in json.loads(settings.FILE.read_text())


@pytest.mark.parametrize("change, msg", [
    ({"theme": "dark"}, "unknown setting 'theme'"),
    ({"episodes": "relative/path"}, "not an absolute path"),
    ({"episodes": 3}, "a folder path"),
    ({"local_ai": "maybe"}, "not yes, no or null"),
    ({"appearance": "sepia"}, "not one of system, light, dark"),
    (["episodes"], "a JSON object"),
])
def test_a_bad_change_fails_with_a_message_and_writes_nothing(change, msg):
    with pytest.raises(ValueError, match=msg):
        settings.save(change)
    assert not settings.FILE.exists()


def test_the_environment_wins_over_the_saved_folder(tmp_path, monkeypatch):
    settings.save({"episodes": str(tmp_path / "saved")})
    assert settings.episodes() == tmp_path / "saved" and settings.overridden("episodes") is None
    monkeypatch.setenv("PODCASTIFICATOR_EPISODES", str(tmp_path / "env"))
    assert settings.episodes() == tmp_path / "env" and settings.overridden("episodes") == "PODCASTIFICATOR_EPISODES"


def test_the_old_local_ai_marker_moves_into_the_file():
    settings.OLD_MARKER.parent.mkdir(parents=True)
    settings.OLD_MARKER.write_text("no\n")
    assert settings.get("local_ai") == "no"
    assert not settings.OLD_MARKER.exists() and json.loads(settings.FILE.read_text()) == {"local_ai": "no"}


def test_document_portal_paths_are_told_apart():
    assert portal.is_document("/run/user/1000/doc/ab12cd/Shows")
    assert not portal.is_document("/home/me/Music/Podcastificator")
    assert portal.host_path("/home/me/Music") == "/home/me/Music"


def test_a_hand_edited_appearance_of_another_type_is_system():
    settings.FILE.parent.mkdir(parents=True, exist_ok=True)
    for bad in (5, ["dark"], "sepia", True):
        settings.FILE.write_text(json.dumps({"appearance": bad}))
        assert settings.appearance() == "system"


def test_appearance_is_system_until_light_or_dark_is_chosen():
    assert settings.appearance() == "system"
    settings.save({"appearance": "dark"})
    assert settings.appearance() == "dark"
    settings.save({"appearance": "system"})   # the default is not stored
    assert settings.appearance() == "system" and "appearance" not in json.loads(settings.FILE.read_text())
