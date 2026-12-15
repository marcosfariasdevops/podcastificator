"""Discover raw clips in an episode folder and order them by file name."""

from __future__ import annotations

import hashlib
import subprocess
from dataclasses import dataclass
from pathlib import Path

from . import audio, i18n  # noqa: F401  (audio puts a static ffmpeg on PATH where there is none)
from .config import Format

AUDIO_EXT = {".m4a", ".mp3", ".wav", ".ogg", ".opus", ".flac", ".aac", ".webm", ".mp4", ".amr", ".3gp"}


def clip_key(clip_id: str) -> tuple[int, ...]:
    """Sort key of a clip id: "003.1" -> (3, 1)."""
    return tuple(int(p) for p in clip_id.split("."))


def file_sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()[:16]


_AUDIO_SHA: dict[tuple[str, int, int], str | None] = {}


def audio_sha(path: Path) -> str | None:
    """Hash of the audio ffmpeg decodes from path (first stream, mono 16 kHz), None when it cannot decode it.
    The same stream in a container whose bytes differ (a voice message sent twice) hashes alike. Cached by path,
    size and mtime, since discover runs on every page load."""
    st = path.stat()
    key = (str(path), st.st_size, st.st_mtime_ns)
    if key not in _AUDIO_SHA:
        h = hashlib.sha256()
        with subprocess.Popen(["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", "-i", str(path), "-map", "0:a:0",
                               "-ac", "1", "-ar", "16000", "-f", "s16le", "-"],
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as p:
            n = 0
            while chunk := p.stdout.read(1 << 20):
                h.update(chunk)
                n += len(chunk)
        _AUDIO_SHA[key] = h.hexdigest()[:16] if p.returncode == 0 and n else None
    return _AUDIO_SHA[key]


def _close_sizes(files: list[Path]) -> list[list[Path]]:
    """Groups of two or more files whose sizes chain within 1% (at least 64 KiB) of each other, each in the order
    of `files`. A re-muxed copy of a stream differs from it only in container bytes, so its size stays close."""
    sized = sorted(enumerate(files), key=lambda t: t[1].stat().st_size)
    groups: list[list[tuple[int, Path]]] = []
    prev = None
    for i, f in sized:
        size = f.stat().st_size
        if prev is None or size - prev > max(64 << 10, prev // 100):
            groups.append([])
        groups[-1].append((i, f))
        prev = size
    return [[f for _, f in sorted(g)] for g in groups if len(g) > 1]


def duplicates(files: list[Path]) -> dict[Path, Path]:
    """Each file that repeats an earlier one in `files`, mapped to the first file it repeats: the same bytes, or
    the same decoded audio in bytes that differ. Only files of close size are compared."""
    out: dict[Path, Path] = {}
    for group in _close_sizes(files):
        for sha in (file_sha, audio_sha):
            first: dict[str, Path] = {}
            for f in group:
                if f in out or (h := sha(f)) is None:
                    continue
                if h in first:
                    out[f] = first[h]
                else:
                    first[h] = f
    return out


@dataclass(frozen=True)
class Clip:
    id: str            # "003.1"
    speaker: str       # "Host"
    src: Path

    @property
    def key(self) -> tuple[int, ...]:
        return clip_key(self.id)

    @property
    def label(self) -> str:
        return f"{self.id}_{self.speaker}"


def discover(raw_dir: Path, fmt: Format) -> tuple[list[Clip], list[str]]:
    """Return clips sorted by number plus warnings (unmatched names, numbering gaps)."""
    clips, warnings = [], []
    for f in sorted(raw_dir.iterdir()):
        if f.suffix.lower() not in AUDIO_EXT:
            continue
        m = fmt.clip_re.match(f.stem)
        if not m:
            warnings.append(i18n.Note("warn.ignored", name=f.name))
            continue
        clips.append(Clip(m["order"], m["speaker"], f))
    clips.sort(key=lambda c: c.key)

    ids = [c.id for c in clips]
    for dup in {i for i in ids if ids.count(i) > 1}:
        warnings.append(i18n.Note("warn.clip_twice", id=dup))
    for later, first in duplicates([c.src for c in clips]).items():
        warnings.append(i18n.Note("warn.same_file", later=later.name, first=first.name))
    tops = sorted({c.key[0] for c in clips})
    missing = sorted(set(range(tops[0], tops[-1] + 1)) - set(tops)) if tops else []
    if missing:
        warnings.append(i18n.Note("warn.missing_numbers", numbers=", ".join(f"{n:03d}" for n in missing)))
    return clips, warnings
