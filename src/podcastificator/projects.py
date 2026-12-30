"""Read the episode library without a desktop or a running web server."""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date
from pathlib import Path

import yaml

from . import config, i18n
from .episode import Episode, read_score, renders


def list_projects(root: Path, describe: Callable[[str], dict] | None = None) -> list[dict]:
    """List project folders by most recently written episode.yaml first."""
    if not root.exists():
        return []
    entries = []
    for folder in root.iterdir():
        try:
            project = config.safe_join(root, folder.name)
            meta = config.safe_join(project, "episode.yaml")
            if meta.is_file():
                entries.append((meta.stat().st_mtime, folder.name))
        except (ValueError, FileNotFoundError):
            continue  # outside the library or removed during discovery
    rows = []
    for _, name in sorted(entries, reverse=True):
        try:
            rows.append(describe(name) if describe else summary(root, name))
        except i18n.Missing:
            continue  # removed between discovery and opening
    return rows


def open_project(root: Path, name: str) -> Episode:
    """Allow older prepared clips to remain editable until the next prepare."""
    try:
        valid = Path(name).name == name
        folder = config.safe_join(root, name) if valid else None
    except ValueError:
        folder = None
    if not folder or not (folder / "episode.yaml").is_file():
        raise i18n.Missing("err.no_project", value=repr(name))
    ep = Episode.open(folder)
    ep.allow_stale = True
    return ep


def summary(root: Path, name: str, transcriber=None, *, preparing: bool = False) -> dict:
    """Describe one episode. Avoid inspecting partially written work during preparation."""
    try:
        ep = open_project(root, name)
        clips, warnings = ep.clips() if ep.raw.is_dir() else ([], [])
        exports = renders(ep.out)
        if not clips:
            stage = "audio"
        elif preparing or ep.needs_prepare(transcriber):
            stage = "prepare"
        else:
            stage = "done" if exports else "edit"
        outdated = stage in ("edit", "done") and ep.outdated(transcriber)
        return {"name": name, "title": str(ep.title), "date": episode_date(ep), "format": ep.fmt.name,
                "stage": stage, "outdated": outdated,
                "clips": [{"id": c.id, "speaker": c.speaker, "file": c.src.name} for c in clips],
                "warnings": warnings,
                "renders": [{"name": f.name, "mtime": f.stat().st_mtime, "score": (read_score(f) or {}).get("overall")}
                            for f in exports]}
    except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError) as e:
        return {"name": name, "title": name, "error": i18n.message(e) or type(e).__name__}


DMY = re.compile(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})")


def episode_date(ep: Episode) -> str:
    """YYYY-MM-DD the home page files a project under: episode.yaml's date, else a dd/mm/yyyy in its title or folder
    name (projects made before the date field), else the day episode.yaml was last written."""
    if d := ep.meta.get("date"):
        return str(d)
    for s in (ep.title, ep.root.name):
        if (m := DMY.search(s)) and (d := _day(int(m[3]), int(m[2]), int(m[1]))):
            return d
    return date.fromtimestamp((ep.root / "episode.yaml").stat().st_mtime).isoformat()


def _day(y: int, m: int, d: int) -> str | None:
    try:
        return date(y, m, d).isoformat()
    except ValueError:
        return None
