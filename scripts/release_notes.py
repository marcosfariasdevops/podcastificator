#!/usr/bin/env python3
"""Print the CHANGELOG.md section of one version, for the GitHub release notes.

usage: scripts/release_notes.py <version>   (with or without the leading v)
Exits 1 when CHANGELOG.md has no section for that version.
"""
import re
import sys
from pathlib import Path


def section(changelog: str, version: str) -> str | None:
    version = version.removeprefix("v")
    heading = re.compile(rf"^## \[{re.escape(version)}\]", re.M)
    m = heading.search(changelog)
    if not m:
        return None
    body = changelog[m.end():].partition("\n")[2]
    nxt = re.search(r"^## |^\[[^\]]+\]: ", body, re.M)
    return body[: nxt.start() if nxt else None].strip()


if __name__ == "__main__":
    text = (Path(__file__).resolve().parents[1] / "CHANGELOG.md").read_text()
    notes = section(text, sys.argv[1])
    if notes is None:
        sys.exit(f"CHANGELOG.md has no section for {sys.argv[1]}")
    print(notes)
