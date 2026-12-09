from pathlib import Path

from podcastificator import cli, config


def test_formats_dir_starts_with_a_copy_of_the_bundled_formats():
    d = config.formats_dir()
    assert sorted(f.name for f in d.glob("*.yaml")) == sorted(f.name for f in config.BUNDLED_FORMATS.glob("*.yaml"))
    assert d != config.BUNDLED_FORMATS


def test_formats_dir_keeps_the_users_own_formats(tmp_path):
    config.FORMATS_DIR.mkdir()
    (config.FORMATS_DIR / "mine.yaml").write_text("name: Mine\n")
    assert [f.name for f in config.formats_dir().glob("*.yaml")] == ["mine.yaml"]


def test_episodes_default_to_a_local_episodes_folder_when_there_is_one(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    assert cli.default_episodes() == tmp_path / "home" / "Podcasts"
    (tmp_path / "episodes").mkdir()
    assert cli.default_episodes() == Path("episodes")
