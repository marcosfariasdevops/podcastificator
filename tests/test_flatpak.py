"""The Flatpak's files agree with the code; the build itself runs in CI (.github/workflows/flatpak.yml)."""
import configparser
import json
import subprocess
import sys
import tomllib
import xml.etree.ElementTree as ET
from pathlib import Path

import yaml

from podcastificator import desktop

ROOT = Path(__file__).resolve().parent.parent
PF = ROOT / "packaging/flatpak"


def test_the_desktop_file_opens_the_window_under_the_app_id():
    entry = configparser.ConfigParser(interpolation=None)
    entry.read(PF / f"{desktop.APP_ID}.desktop")
    e = entry["Desktop Entry"]
    assert e["Exec"] == "podcastificator app" and e["Icon"] == desktop.APP_ID
    assert e["StartupWMClass"] == desktop.APP_ID


def test_the_runtime_is_gnome_and_its_branch_has_webkitgtk_6():
    manifest = yaml.safe_load((PF / f"{desktop.APP_ID}.yml").read_text())
    assert manifest["runtime"] == "org.gnome.Platform" and int(manifest["runtime-version"]) >= 51


def test_the_metainfo_names_the_app_and_its_newest_release_is_the_package_version():
    root = ET.parse(PF / f"{desktop.APP_ID}.metainfo.xml").getroot()
    assert root.findtext("id") == desktop.APP_ID
    assert root.find("launchable").text == f"{desktop.APP_ID}.desktop"
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    assert root.find("releases/release").get("version") == version


def test_the_manifest_parses_and_every_build_command_is_a_string():
    manifest = yaml.safe_load((PF / f"{desktop.APP_ID}.yml").read_text())
    commands = [c for m in manifest["modules"] if isinstance(m, dict) for c in m.get("build-commands", [])]
    assert commands and all(isinstance(c, str) for c in commands)


def test_the_sandbox_reaches_only_the_default_episodes_folder():
    """Other folders come through the portals (portal.py), so no --filesystem beyond Music/Podcastificator."""
    manifest = yaml.safe_load((PF / f"{desktop.APP_ID}.yml").read_text())
    assert [a for a in manifest["finish-args"] if a.startswith("--filesystem")] == \
        ["--filesystem=xdg-music/Podcastificator:create"]


def test_ffmpeg_is_the_runtimes():
    manifest = yaml.safe_load((PF / f"{desktop.APP_ID}.yml").read_text())
    assert "ffmpeg" not in [m["name"] for m in manifest["modules"] if isinstance(m, dict)]


def test_python_deps_pin_every_package_by_hash():
    module = json.loads((PF / "python-deps.json").read_text())
    names = module["build-commands"][0].split("--no-build-isolation ")[1].split()
    assert {"faster-whisper", "typer", "uv-build"} <= set(names)
    assert not {"static-ffmpeg", "pywebview", "pyqt6", "av"} & set(names)
    assert "--no-deps" in module["build-commands"][0]          # pip would otherwise want faster-whisper's av
    assert all(len(s["sha256"]) == 64 and s["url"].startswith("https://files.pythonhosted.org/")
               for s in module["sources"])


def test_faster_whisper_imports_with_the_av_stub_and_the_stub_says_what_is_missing():
    code = f"""
import importlib.util, sys
spec = importlib.util.spec_from_file_location("av", {str(PF / "av_stub.py")!r})
sys.modules["av"] = av = importlib.util.module_from_spec(spec)
spec.loader.exec_module(av)
from faster_whisper import WhisperModel
try:
    av.open
except AttributeError as e:
    print(e)
"""
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout
    assert "PyAV is not in the Flatpak" in out
