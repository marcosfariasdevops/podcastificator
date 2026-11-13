"""Cut one long clip into pieces, and name the pieces to fill the numbering gaps around it.

Planning is pure (free_numbers, gaps, sub_ids, piece_count, cut_points, plan). pauses and apply are the I/O.
A split never deletes audio: the source moves to raw/original/.
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import audio, check
from .clips import Clip

EDGE = 0.1        # s: a pause this close to the start or end of the clip is not a cut point
MIN_PAUSE = 0.4   # s: the shortest silence that can separate two pieces


@dataclass(frozen=True)
class Piece:
    clip_id: str   # "004" or "002.1"
    start: float   # seconds into the source
    end: float


@dataclass(frozen=True)
class Split:
    source: Clip
    pieces: tuple[Piece, ...]
    fills_gaps: bool

    def name(self, p: Piece) -> str:
        return f"{p.clip_id}_{self.source.speaker}{self.source.src.suffix}"


def free_numbers(clips: list[Clip], source: Clip) -> list[int]:
    """Top-level numbers no other clip uses, up to one past the highest of them. The source's own number is free."""
    taken = {c.key[0] for c in clips if c != source}
    return [n for n in range(1, max(taken, default=0) + 2) if n not in taken]


def gaps(clips: list[Clip], source: Clip, count: int) -> list[str]:
    """The first `count` free numbers as NNN, continuing past the highest one when `count` needs more."""
    nums = free_numbers(clips, source)
    nums += range(nums[-1] + 1, nums[-1] + 1 + max(0, count - len(nums)))
    return [f"{n:03d}" for n in nums[:count]]


def sub_ids(source: Clip, count: int) -> list[str]:
    return [f"{source.id}.{k}" for k in range(1, count + 1)]


def piece_count(clips: list[Clip], source: Clip, *, pieces: int | None, at: list[float] | None, fill: bool) -> int:
    """One more than the cut times if any, else `pieces`, else one per free number (the one past the highest
    included: a guest answers every host clip, the last one too)."""
    if at is not None:
        if pieces is not None and pieces != len(at) + 1:
            raise ValueError(f"--pieces {pieces} does not match the {len(at)} --at cut(s)")
        return len(at) + 1
    if pieces is not None:
        return pieces
    if fill:
        return len(free_numbers(clips, source))
    raise ValueError("say how many pieces: --pieces N, or --at TIME for each cut")


def cut_points(pauses: list[tuple[float, float]], duration: float, count: int) -> list[float]:
    """Midpoints of the count-1 longest pauses inside the clip, in time order."""
    need = count - 1
    inside = [(a, b) for a, b in pauses if a > EDGE and b < duration - EDGE]
    if len(inside) < need:
        raise ValueError(f"found {len(inside)} pauses to cut at, need {need}; pass --at with the times to cut at")
    longest = sorted(inside, key=lambda p: p[1] - p[0], reverse=True)[:need]
    return sorted((a + b) / 2 for a, b in longest)


def _checked(at: list[float], duration: float) -> list[float]:
    for t in at:
        if not 0 < t < duration:
            raise ValueError(f"cut at {t:g}s is outside the clip (0 to {duration:.1f}s)")
    if any(b <= a for a, b in zip(at, at[1:])):
        raise ValueError("--at times must increase")
    return list(at)


def plan(source: Clip, clips: list[Clip], duration: float, pauses: list[tuple[float, float]], *,
         pieces: int | None, at: list[float] | None, fill: bool) -> Split:
    n = piece_count(clips, source, pieces=pieces, at=at, fill=fill)
    if n < 2:
        raise ValueError("a split needs at least two pieces")
    cuts = _checked(at, duration) if at is not None else cut_points(pauses, duration, n)
    bounds = [0.0, *cuts, duration]
    ids = gaps(clips, source, n) if fill else sub_ids(source, n)
    return Split(source, tuple(Piece(i, a, b) for i, a, b in zip(ids, bounds, bounds[1:])), fill)


def pauses(path: Path) -> list[tuple[float, float]]:
    """Silences of a recording, measured against its own noise floor: the tenth-percentile frame plus 10 dB."""
    x, sr = audio.decode(path)
    floor = float(np.percentile(check.frame_power(x, sr), 10))
    return check.silences(x, sr, 10 * np.log10(max(floor, 1e-10)) + 10, MIN_PAUSE)


def apply(split: Split, raw_dir: Path) -> list[Path]:
    """Write the pieces into raw_dir and move the source to raw_dir/original/. Nothing is written if a target or
    the original's new place is taken. A piece may reuse the source's own name: the source moves first."""
    src = split.source.src
    targets = [raw_dir / split.name(p) for p in split.pieces]
    kept = raw_dir / "original" / src.name
    taken = [t.name for t in targets if t != src and t.exists()]
    if kept.exists():
        taken.append(f"original/{src.name}")
    if taken:
        raise FileExistsError("already in raw/, nothing written: " + ", ".join(taken))
    with tempfile.TemporaryDirectory(dir=raw_dir) as tmp:
        staged = []
        for p, t in zip(split.pieces, targets):
            out = Path(tmp) / t.name
            audio.run(["-i", str(src), "-ss", f"{p.start:.3f}", "-to", f"{p.end:.3f}", "-map", "0:a",
                       "-map_metadata", "0", "-c", "copy", str(out)])
            staged.append(out)
        kept.parent.mkdir(exist_ok=True)
        src.rename(kept)
        for out, t in zip(staged, targets):
            out.rename(t)
    return targets
