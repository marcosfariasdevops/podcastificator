"""Manage the episode library without a desktop or a running web server."""

from __future__ import annotations

import re
import shutil
import tempfile
import unicodedata
from collections.abc import Callable
from contextlib import suppress
from datetime import date
from pathlib import Path
from typing import BinaryIO

import yaml

from . import config, i18n
from .clips import AUDIO_EXT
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
        return {"name": name, "path": str(ep.root.resolve()), "title": str(ep.title), "date": episode_date(ep), "format": ep.fmt.name,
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


NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")   # a project folder or format name: no path, no dotfile
UPLOADS = ".upload"


def _inside(root: Path, name: str, suffix: str = "") -> Path:
    """root/<name><suffix> for a NAME. LookupError for anything else, so a request cannot name a path out of root."""
    try:
        if not NAME.fullmatch(name):
            raise ValueError(name)
        return config.safe_join(root, name, suffix)
    except ValueError:
        raise i18n.Missing("err.no_item", value=repr(name)) from None


def slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower())
    return s.strip("-")[:60].strip("-")


def format_file(fmt: str) -> Path:
    """formats/<fmt>.yaml. ValueError unless fmt names a format there."""
    try:
        p = _inside(config.formats_dir(), fmt, ".yaml")
    except LookupError:
        p = None
    if not p or not p.is_file():
        raise i18n.Invalid("err.no_format", value=repr(fmt))
    return p


def create(library: Path, title: str, fmt: str, day: str = "") -> Episode:
    """Reserve a unique folder even when another client creates the same title."""
    fmt_path = format_file(fmt)
    d = date.fromisoformat(day) if day else date.today()
    base = f"{slug(title) or fmt}-{d:%d-%m-%Y}"
    for i in range(1, 1000):
        name = base if i == 1 else f"{base}-{i}"
        if (library / name).is_symlink():
            continue
        root = _inside(library, name)
        try:
            root.mkdir(parents=True)
        except FileExistsError:
            continue
        try:
            ep = Episode.create(root, fmt_path, [], title.strip() or None)
        except Exception:
            with suppress(OSError):
                root.rmdir()  # release only an empty reservation
            raise
        ep.meta["date"] = d.isoformat()
        ep.save_meta()
        return ep
    raise FileExistsError(base)


def _staging(ep: Episode) -> Path:
    folder = ep.root / UPLOADS
    if folder.is_symlink():
        raise ValueError("Invalid upload folder")
    return config.safe_join(ep.root, UPLOADS)


def stage_audio(ep: Episode, filename: str, body: BinaryIO, length: int) -> str:
    """Publish a complete upload only after all bytes have arrived."""
    fname = Path(filename).name
    if not fname or fname.startswith(".") or Path(fname).suffix.lower() not in AUDIO_EXT or length < 0:
        raise i18n.Invalid("err.not_audio", value=repr(filename))
    folder = _staging(ep)
    folder.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ep.root) as tmp:
        staged = Path(tmp) / "audio"
        with staged.open("wb") as stream:
            while length:
                chunk = body.read(min(length, 1 << 20))
                if not chunk:
                    raise i18n.Invalid("err.upload_short", name=fname)
                stream.write(chunk)
                length -= len(chunk)
        staged.replace(folder / fname)
    return fname


def import_staged(ep: Episode) -> list[str]:
    """Import a batch using the same numbering and naming rules as CLI imports."""
    folder = _staging(ep)
    files = sorted(folder.iterdir()) if folder.is_dir() else []
    if any(f.is_symlink() or not f.is_file() or f.suffix.lower() not in AUDIO_EXT for f in files):
        raise ValueError("Invalid staged audio")
    if ep.raw.is_symlink() or (ep.root / "episode.yaml").is_symlink():
        raise ValueError("Invalid project path")
    if ep.raw.is_dir() and any(f.is_symlink() for f in ep.raw.iterdir()):
        raise ValueError("Invalid audio path")
    try:
        return ep.add_audio(files).warnings
    finally:
        shutil.rmtree(folder, ignore_errors=True)
