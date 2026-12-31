"""Cut one long clip into pieces, and name the pieces to fill the numbering gaps around it.

Planning is pure (free_numbers, gaps, sub_ids, piece_count, cut_points, plan). pauses and apply are the I/O.
A split never deletes audio: the source moves to raw/original/.
"""

from __future__ import annotations

import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import audio, check
from .clips import Clip, file_sha

MIN_SOUND = 2.0   # s: a cut needs this much non-pause audio on each side (a lead-in pause is not a cut point)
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


def _taken(clips: list[Clip], source: Clip) -> set[int]:
    return {c.key[0] for c in clips if c != source}


def free_numbers(clips: list[Clip], source: Clip) -> list[int]:
    """Top-level numbers missing between the other clips. The source's own number counts as missing."""
    taken = _taken(clips, source)
    return [n for n in range(1, max(taken, default=0)) if n not in taken]


def gaps(clips: list[Clip], source: Clip, count: int) -> list[str]:
    """The first `count` missing numbers as NNN, continuing past the highest clip when `count` needs more."""
    nums = free_numbers(clips, source)
    top = max(_taken(clips, source), default=0)
    nums += range(top + 1, top + 1 + max(0, count - len(nums)))
    return [f"{n:03d}" for n in nums[:count]]


def sub_ids(source: Clip, count: int) -> list[str]:
    return [f"{source.id}.{k}" for k in range(1, count + 1)]


def piece_count(clips: list[Clip], source: Clip, *, pieces: int | None, at: list[float] | None, fill: bool) -> int:
    """One more than the cut times if any, else `pieces`, else one per number missing between the other clips
    (the host usually opens and closes the show, so the guest's answers sit between host clips)."""
    if at is not None:
        if pieces is not None and pieces != len(at) + 1:
            raise ValueError(f"--pieces {pieces} does not match the {len(at)} --at cut(s)")
        return len(at) + 1
    if pieces is not None:
        return pieces
    if fill and free_numbers(clips, source):
        return len(free_numbers(clips, source))
    raise ValueError("say how many pieces: --pieces N, or --at TIME for each cut")


def cut_points(pauses: list[tuple[float, float]], duration: float, count: int) -> list[float]:
    """Midpoints of the count-1 longest pauses with sound on both sides, in time order."""
    need = count - 1
    quiet = sum(b - a for a, b in pauses)
    inside, before = [], 0.0
    for a, b in sorted(pauses):
        sound_before = a - before
        if sound_before >= MIN_SOUND and duration - quiet - sound_before >= MIN_SOUND:
            inside.append((a, b))
        before += b - a
    if len(inside) < need:
        raise ValueError(f"found {len(inside)} pauses to cut at, need {need}; pass --at with the times to cut at")
    longest = sorted(inside, key=lambda p: p[1] - p[0], reverse=True)[:need]
    return sorted((a + b) / 2 for a, b in longest)


def seconds(t: str) -> float:
    """"1:23" or "83.5" as seconds."""
    mins, _, secs = t.strip().rpartition(":")
    try:
        return float(mins or 0) * 60 + float(secs)
    except ValueError:
        raise ValueError(f"cut time {t!r}: give m:ss or seconds") from None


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
    sr = 16000
    x = audio.load(path, sr)
    floor = float(np.percentile(check.frame_power(x, sr), 10))
    return check.silences(x, sr, 10 * np.log10(max(floor, 1e-10)) + 10, MIN_PAUSE)


def _destinations(sp: Split, raw_dir: Path) -> tuple[list[Path], Path]:
    src = sp.source.src
    targets = [raw_dir / sp.name(p) for p in sp.pieces]
    kept = raw_dir / "original" / src.name
    taken = [t.name for t in targets if t != src and (t.exists() or t.is_symlink())]
    if kept.exists() or kept.is_symlink():
        taken.append(f"original/{src.name}")
    if taken:
        raise FileExistsError("already in raw/, nothing written: " + ", ".join(taken))
    return targets, kept


@contextmanager
def staged_pieces(sp: Split, raw_dir: Path):
    """Create pieces in an isolated temporary directory; keep the original and all raw IDs unchanged."""
    targets, _ = _destinations(sp, raw_dir)
    with tempfile.TemporaryDirectory(dir=raw_dir, prefix=".split-") as tmp:
        staged = []
        for p, t in zip(sp.pieces, targets):
            out = Path(tmp) / t.name
            audio.run(["-i", str(sp.source.src), "-ss", f"{p.start:.3f}", "-to", f"{p.end:.3f}", "-map", "0:a",
                       "-map_metadata", "0", "-c", "copy", str(out)])
            staged.append(out)
        yield staged


def publish(sp: Split, raw_dir: Path, staged: list[Path]) -> list[Path]:
    """Publish precisely the prebuilt files. Recheck destinations and roll back a partial move."""
    targets, kept = _destinations(sp, raw_dir)
    if len(staged) != len(targets) or any(p.name != t.name or not p.is_file() or p.is_symlink()
                                          for p, t in zip(staged, targets)):
        raise ValueError("Invalid staged split pieces.")
    src = sp.source.src
    kept.parent.mkdir(exist_ok=True)
    src.rename(kept)
    moved = []
    try:
        for out, target in zip(staged, targets):
            out.rename(target)
            moved.append((out, target))
    except BaseException:
        for out, target in reversed(moved):
            target.rename(out)
        kept.rename(src)
        raise
    return targets


def atomic_bytes(path: Path, data: bytes) -> None:
    """Replace a file only after the complete new contents have been written beside it."""
    if path.is_symlink():
        raise ValueError("Refusing to replace a symlink.")
    with tempfile.TemporaryDirectory(dir=path.parent, prefix=".split-write-") as temp:
        staged = Path(temp) / path.name
        staged.write_bytes(data)
        if path.exists():
            staged.chmod(path.stat().st_mode & 0o777)
        staged.replace(path)


def rollback_published(sp: Split, raw_dir: Path, staged: list[Path],
                       expected: list[str], original: str) -> None:
    """Restore original IDs only if the published files still have the bytes we moved."""
    targets = [raw_dir / sp.name(p) for p in sp.pieces]
    kept = raw_dir / "original" / sp.source.src.name
    src = sp.source.src
    if len(targets) != len(staged) or len(targets) != len(expected):
        raise ValueError("Invalid recovery manifest.")
    if raw_dir.is_symlink() or kept.parent.is_symlink() or kept.is_symlink() or not kept.is_file():
        raise ValueError("Original recording is not safe to restore.")
    if file_sha(kept) != original or any(p.exists() or p.is_symlink() for p in staged):
        raise ValueError("Split files changed before recovery.")
    if src not in targets and (src.exists() or src.is_symlink()):
        raise FileExistsError(src)
    if any(t.is_symlink() or not t.is_file() or file_sha(t) != digest for t, digest in zip(targets, expected)):
        raise ValueError("Published split files changed before recovery.")
    for target, path in zip(targets, staged):
        target.rename(path)
    kept.rename(src)


def apply(sp: Split, raw_dir: Path) -> list[Path]:
    """Write the pieces into raw_dir and move the source to raw_dir/original/. Nothing is written if a target or
    the original's new place is taken. A piece may reuse the source's own name: the source moves first."""
    with staged_pieces(sp, raw_dir) as staged:
        return publish(sp, raw_dir, staged)
