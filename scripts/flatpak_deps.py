"""Write packaging/flatpak/python-deps.json: podcastificator's dependencies as pinned wheel sources for flatpak-builder.

The Flatpak builds offline, so every package is a file source with its sha256. uv resolves the versions for the
runtime's Python and platform; each pin takes its best wheel from PyPI (an sdist when there is none, built with the
SDK's setuptools). The window uses the runtime's PyGObject and WebKit2GTK, so plain pywebview, not its [qt] extra.

Run it after changing dependencies: uv run --with packaging python scripts/flatpak_deps.py
"""
from __future__ import annotations

import json
import subprocess
import sys
import tomllib
import urllib.request
from pathlib import Path

from packaging.requirements import Requirement
from packaging.tags import compatible_tags, cpython_tags
from packaging.utils import parse_wheel_filename

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "packaging/flatpak/python-deps.json"
PYTHON = (3, 14)          # org.gnome.Platform//51 (freedesktop-sdk 26.08): Python 3.14
GLIBC = (2, 40)           # the runtime's glibc is newer; uv's newest manylinux target is 2_40
ARCH = "x86_64"
EXTRA = ["pywebview>=6.2"]   # the app window; the [app] extra pulls Qt instead
LEFT_OUT = {"static-ffmpeg"}   # the manifest's ffmpeg module puts ffmpeg on PATH, so audio.py never imports it
# The manifest installs packaging/flatpak/av_stub.py as av: faster-whisper only imports it, transcribe.py decodes
STUBBED = {"av"}


def requirements() -> list[str]:
    meta = tomllib.loads((ROOT / "pyproject.toml").read_text())
    deps = [d for d in meta["project"]["dependencies"] if Requirement(d).name not in LEFT_OUT]
    return deps + EXTRA + meta["build-system"]["requires"]


def pins(reqs: list[str]) -> list[tuple[str, str]]:
    out = subprocess.run(
        ["uv", "pip", "compile", "-", "--no-header", "--no-annotate", "--quiet",
         "--python-version", ".".join(map(str, PYTHON)),
         "--python-platform", f"{ARCH}-manylinux_{GLIBC[0]}_{GLIBC[1]}"],
        input="\n".join(reqs), capture_output=True, text=True, check=True).stdout
    return [tuple(line.split("==")) for line in out.splitlines() if "==" in line]


def tag_order() -> list:
    platforms = [f"manylinux_{GLIBC[0]}_{m}_{ARCH}" for m in range(GLIBC[1], 16, -1)]
    platforms += [f"manylinux2014_{ARCH}", f"manylinux2010_{ARCH}", f"manylinux1_{ARCH}", f"linux_{ARCH}"]
    return list(cpython_tags(PYTHON, platforms=platforms)) + list(compatible_tags(PYTHON, platforms=platforms))


def best_file(name: str, version: str, order: list) -> dict:
    with urllib.request.urlopen(f"https://pypi.org/pypi/{name}/{version}/json") as r:
        files = json.load(r)["urls"]
    rank = {t: i for i, t in enumerate(order)}
    wheels = []
    for f in files:
        if f["packagetype"] == "bdist_wheel":
            tags = parse_wheel_filename(f["filename"])[3]
            if hits := [rank[t] for t in tags if t in rank]:
                wheels.append((min(hits), f))
    if wheels:
        return min(wheels, key=lambda w: w[0])[1]
    if sdist := next((f for f in files if f["packagetype"] == "sdist"), None):
        return sdist
    raise SystemExit(f"{name}=={version}: no wheel for Python {PYTHON} {ARCH} and no sdist")


def main() -> None:
    order = tag_order()
    pinned = [(n, v) for n, v in pins(requirements()) if n not in STUBBED]
    sources = []
    for name, version in pinned:
        f = best_file(name, version, order)
        sources.append({"type": "file", "url": f["url"], "sha256": f["digests"]["sha256"]})
    # the pins are the whole closure, so --no-deps leaves out nothing but the stubbed packages
    module = {
        "name": "python-deps",
        "buildsystem": "simple",
        "build-commands": [
            "pip3 install --verbose --no-index --find-links=\"file://${PWD}\" --prefix=${FLATPAK_DEST} "
            "--no-build-isolation --no-deps " + " ".join(n for n, _ in pinned),
        ],
        "sources": sources,
    }
    OUT.write_text(json.dumps(module, indent=2) + "\n")
    print(f"wrote {OUT.relative_to(ROOT)}: {len(pinned)} packages", file=sys.stderr)


if __name__ == "__main__":
    main()
