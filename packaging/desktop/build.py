"""Run in a clean checkout after uv sync --locked --no-dev and installing PyInstaller."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
from urllib.request import urlopen
from zipfile import ZipFile

WIN = sys.platform == "win32"
VERSION = "8.1.4-1"
ASSETS = {
    "win32": ("win64-clang-gpl.zip", "df860b3624794a7b96ceed0010d5929a5a9074172a0ba1d81ba32ee172ba7439"),
    "darwin": ("macarm64-gpl.tar.xz", "351dd6c83ddf1645faf00e837160ee8f63f64b34722baf593aa10c84c6471d7f"),
}


def binaries(folder):
    suffix, digest = ASSETS[sys.platform]
    url = (f"https://github.com/jellyfin/jellyfin-ffmpeg/releases/download/v{VERSION}/"
           f"jellyfin-ffmpeg_{VERSION}_portable_{suffix}")
    archive = folder / suffix
    with urlopen(url, timeout=120) as response, archive.open("wb") as out:
        shutil.copyfileobj(response, out)
    with archive.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            raise RuntimeError("FFmpeg checksum mismatch")
    with ZipFile(archive) if WIN else tarfile.open(archive) as package:
        package.extractall(folder)
    for name in ("ffmpeg", "ffprobe"):
        binary, = folder.rglob(name + (".exe" if WIN else ""))
        binary.chmod(0o755)
        yield binary


def build(tools, cli=False):
    command = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--console" if cli else "--windowed",
               "--python-option", "X utf8", "--add-data", "LICENSE:.",
               "--name", "podcastificator-cli" if cli else "Podcastificator", "--collect-data", "podcastificator",
               "--copy-metadata", "podcastificator", "--collect-all", "faster_whisper",
               "--collect-all", "ctranslate2", "--collect-all", "onnxruntime",
               "--collect-all", "tokenizers", "--collect-submodules", "huggingface_hub"]
    for binary in tools:
        command.extend(["--add-binary", f"{binary}:tools"])
    subprocess.run([*command, "packaging/desktop/cli_launch.py" if cli else "packaging/desktop/launch.py"], check=True)


if __name__ == "__main__":
    cli = sys.argv[1:] == ["--cli-only"]
    with tempfile.TemporaryDirectory() as tmp:
        build(binaries(Path(tmp)), cli=cli)
    if cli:
        sys.exit(0)
    dist = Path("dist")
    if WIN:
        folder = dist / "Podcastificator"
        exe = folder / "Podcastificator.exe"
    else:
        folder = dist / "Podcastificator.app"
        exe = folder / "Contents/MacOS/Podcastificator"
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, XDG_CONFIG_HOME=tmp, PODCASTIFICATOR_EPISODES=str(Path(tmp) / "episodes"))
        try:
            subprocess.run([exe.resolve(), "--smoke-test"], cwd=tmp, env=env, check=True, timeout=120)
        finally:
            report = Path(tmp) / "smoke-error.txt"
            if report.exists():
                print(report.read_text(encoding="utf-8"), file=sys.stderr)
    if WIN:
        shutil.make_archive("Podcastificator-Windows-x64", "zip", dist)
    else:
        subprocess.run(["ditto", "-c", "-k", "--keepParent", folder, "Podcastificator-macOS-arm64.zip"], check=True)
