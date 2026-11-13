"""Discover raw clips in an episode folder and order them by file name."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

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


def duplicates(files: list[Path]) -> dict[Path, Path]:
    """Each file whose bytes repeat an earlier one in `files`, mapped to the first file with those bytes.
    Only files of equal size are hashed."""
    by_size: dict[int, list[Path]] = {}
    for f in files:
        by_size.setdefault(f.stat().st_size, []).append(f)
    out: dict[Path, Path] = {}
    for group in by_size.values():
        if len(group) < 2:
            continue
        first: dict[str, Path] = {}
        for f in group:
            h = file_sha(f)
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
            warnings.append(f"ignored {f.name}: name does not match clip_pattern")
            continue
        clips.append(Clip(m["order"], m["speaker"], f))
    clips.sort(key=lambda c: c.key)

    ids = [c.id for c in clips]
    for dup in {i for i in ids if ids.count(i) > 1}:
        warnings.append(f"clip number {dup} appears more than once")
    for later, first in duplicates([c.src for c in clips]).items():
        warnings.append(f"{later.name} is the same file as {first.name}; delete one")
    tops = sorted({c.key[0] for c in clips})
    missing = sorted(set(range(tops[0], tops[-1] + 1)) - set(tops)) if tops else []
    if missing:
        warnings.append("missing clip numbers: " + ", ".join(f"{n:03d}" for n in missing))
    return clips, warnings
