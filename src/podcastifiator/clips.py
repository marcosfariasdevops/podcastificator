"""Discover raw clips in an episode folder and order them by file name."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .config import Format

AUDIO_EXT = {".m4a", ".mp3", ".wav", ".ogg", ".opus", ".flac", ".aac", ".webm", ".mp4", ".amr", ".3gp"}


def clip_key(clip_id: str) -> tuple[int, ...]:
    """Sort key of a clip id: "003.1" -> (3, 1)."""
    return tuple(int(p) for p in clip_id.split("."))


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
    tops = sorted({c.key[0] for c in clips})
    missing = sorted(set(range(tops[0], tops[-1] + 1)) - set(tops)) if tops else []
    if missing:
        warnings.append("missing clip numbers: " + ", ".join(f"{n:03d}" for n in missing))
    return clips, warnings
