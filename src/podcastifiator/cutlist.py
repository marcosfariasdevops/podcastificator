"""Cut list: what edit.md means in seconds of audio. Pure: no decoding, no ffmpeg.

    plan(edit_md, clips, edit, ...) -> CutList

A CutList is the ordered pieces of the finished episode (intro, kept spans of each clip, outro), the
silence between them, the total duration, and every note the user should see about their edit.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from . import editdoc
from .config import EditSettings
from .transcribe import Word


@dataclass(frozen=True)
class Source:
    """A piece of audio the cut list can draw from."""
    path: Path
    duration: float                    # seconds
    words: list[Word] = field(default_factory=list)


@dataclass(frozen=True)
class Piece:
    """Spans of one source, played back to back with short fades (no gap)."""
    source: Path
    spans: tuple[tuple[float, float], ...]

    @property
    def duration(self) -> float:
        return sum(b - a for a, b in self.spans)


@dataclass(frozen=True)
class CutList:
    pieces: tuple[Piece, ...]          # joined with `gap` seconds of silence
    gap: float
    notes: tuple[str, ...]

    @property
    def duration(self) -> float:
        return sum(p.duration for p in self.pieces) + self.gap * max(0, len(self.pieces) - 1)


def plan(edit_md: str, clips: dict[str, Source], edit: EditSettings, *, intro: Source | None = None,
         outro: Source | None = None, max_duration: float | None = None) -> CutList:
    """clips: clip id -> its enhanced audio and transcript. Raises ValueError for a section naming no clip."""
    edits, notes = editdoc.read(edit_md, {cid: s.words for cid, s in clips.items()})
    notes += [n for e in edits for n in e.notes]
    pieces = [Piece(intro.path, ((0.0, intro.duration),))] if intro else []
    for e in edits:
        src = clips[e.clip_id]
        sp = _spans(src.words, e.keep, edit.pad, edit.max_pause, src.duration)
        if sp:
            pieces.append(Piece(src.path, tuple(sp)))
    if outro:
        pieces.append(Piece(outro.path, ((0.0, outro.duration),)))
    cut = CutList(tuple(pieces), edit.gap, ())
    if max_duration and cut.duration > max_duration:
        d = cut.duration
        notes.append(f"OVER max duration by {d - max_duration:.0f}s ({d / 60:.1f} min > {max_duration / 60:.0f} min)")
    return CutList(cut.pieces, cut.gap, tuple(notes))


def _spans(words: list[Word], keep: list[int], pad: float, max_pause: float, clip_len: float) -> list[tuple[float, float]]:
    """Kept words -> [(start, end)] in clip seconds. Long pauses get shortened to max_pause."""
    if not keep:
        return []
    kept = set(keep)
    out: list[list[float]] = []
    prev = None
    for i in sorted(kept):
        w = words[i]
        lo = max(0.0, w.start - pad)
        if i > 0 and (i - 1) not in kept:            # previous word was cut: don't bleed into it
            lo = max(lo, words[i - 1].end)
        hi = min(clip_len, w.end + pad)
        if i + 1 < len(words) and (i + 1) not in kept:
            hi = min(hi, words[i + 1].start)
        if prev is not None and prev == i - 1 and lo - out[-1][1] <= max_pause:
            out[-1][1] = hi                         # contiguous, short pause: extend
        elif prev is not None and prev == i - 1:
            # contiguous but long pause: keep max_pause of it, centred on the cut
            out[-1][1] += max_pause / 2
            out.append([lo - max_pause / 2, hi])
        else:
            out.append([lo, hi])
        prev = i
    return [(a, b) for a, b in out if b > a]
