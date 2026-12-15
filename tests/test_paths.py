from pathlib import Path

from podcastificator import cli, config, settings


def test_formats_dir_starts_with_a_copy_of_the_bundled_formats():
    d = config.formats_dir()
    assert sorted(f.name for f in d.glob("*.yaml")) == sorted(f.name for f in config.BUNDLED_FORMATS.glob("*.yaml"))
    assert d != config.BUNDLED_FORMATS


def test_formats_dir_keeps_the_users_own_formats(tmp_path):
    config.FORMATS_DIR.mkdir()
    (config.FORMATS_DIR / "mine.yaml").write_text("name: Mine\n")
    assert [f.name for f in config.formats_dir().glob("*.yaml")] == ["mine.yaml"]


def test_episodes_default_to_music_podcastificator_or_a_local_episodes_folder(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    for var in ("XDG_MUSIC_DIR", "XDG_CONFIG_HOME", "HOST_XDG_CONFIG_HOME", "FLATPAK_ID"):
        monkeypatch.delenv(var, raising=False)
    assert settings.episodes() == tmp_path / "home" / "Music" / "Podcastificator"
    (tmp_path / "episodes").mkdir()
    assert settings.episodes() == tmp_path / "episodes"
    monkeypatch.setenv("FLATPAK_ID", "x")   # the sandbox cannot write a checkout's folder
    assert settings.episodes() == tmp_path / "home" / "Music" / "Podcastificator"


def test_the_music_folder_comes_from_user_dirs(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.delenv("XDG_MUSIC_DIR", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    (tmp_path / "cfg").mkdir()
    (tmp_path / "cfg" / "user-dirs.dirs").write_text('XDG_DESKTOP_DIR="$HOME/Desktop"\nXDG_MUSIC_DIR="$HOME/Música"\n')
    assert settings.music_dir() == tmp_path / "Música"
    (tmp_path / "cfg" / "user-dirs.dirs").write_text('XDG_MUSIC_DIR="$HOME/"\n')   # turned off
    assert settings.music_dir() == tmp_path / "Music"


def test_the_episodes_root_falls_back_when_the_chosen_folder_is_gone(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_MUSIC_DIR", str(tmp_path / "music"))
    monkeypatch.chdir(tmp_path)
    blocker = tmp_path / "a-file"
    blocker.write_text("")
    settings.save({"episodes": str(blocker / "shows")})   # cannot be created
    root, fixed = cli.episodes_root(None)
    assert root == tmp_path / "music" / "Podcastificator" and root.is_dir() and fixed is None
    assert cli.episodes_root(tmp_path / "x") == (tmp_path / "x", settings.COMMAND_LINE)
