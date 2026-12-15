"""Cut list: what edit.md means in seconds of audio. Pure: no decoding, no ffmpeg.

    plan(edit_md, clips, edit, ...) -> CutList

A CutList is the ordered pieces of the finished episode (intro, kept spans of each clip, outro), the
silence between them, the total duration, and every note the user should see about their edit.

    fit(cut, max_duration, max_speedup, target) -> CutList

When the episode runs over its goal (target when given, which may be above max_duration; else max_duration), fit speeds up
clips (tempo, not pitch) until it fits, slowest-paced
first: a clip's pace is the syllables it keeps per second, and the target pace rises until the episode fits, so a
clip is sped up only as far as it is slower than that target, never past max_speedup. Brisk clips stay as recorded.
Intro and outro are never sped up.
"""

from __future__ import annotations

import math
import re
from bisect import bisect_left
from dataclasses import dataclass, field, replace
from pathlib import Path

from . import editdoc, i18n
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
    """Spans of one source, played back to back with short fades (no gap), then played `speed` times as fast."""
    source: Path
    spans: tuple[tuple[float, float], ...]
    syllables: int = 0                 # spoken in the kept words; 0 for music, which is never sped up
    speed: float = 1.0

    @property
    def length(self) -> float:
        """Seconds of source audio kept."""
        return sum(b - a for a, b in self.spans)

    @property
    def duration(self) -> float:
        """Seconds it lasts in the episode."""
        return self.length / self.speed

    @property
    def pace(self) -> float:
        """Syllables per second as recorded."""
        return self.syllables / self.length if self.length else 0.0


@dataclass(frozen=True)
class CutList:
    pieces: tuple[Piece, ...]          # joined with `gap` seconds of silence
    gap: float
    notes: tuple[str, ...]

    @property
    def duration(self) -> float:
        return sum(p.duration for p in self.pieces) + self.gap * max(0, len(self.pieces) - 1)


VOWELS = re.compile(r"[aeiouyáéíóúâêôãõàü]+", re.I)


def syllables(text: str) -> int:
    """Vowel groups in a word, a syllable count good enough to compare paces (a diphthong counts once)."""
    return len(VOWELS.findall(text)) or (1 if any(c.isalnum() for c in text) else 0)


def plan(edit_md: str, clips: dict[str, Source], edit: EditSettings, *, intro: Source | None = None,
         outro: Source | None = None, max_duration: float | None = None, fit_length: bool = True,
         max_speedup: float = 1.0, target: float | None = None) -> CutList:
    """clips: clip id -> its enhanced audio and transcript. Raises ValueError for a section naming no clip.
    With fit_length, the result is fitted to target (default max_duration) with clips sped up to max_speedup times
    (see fit; 1, the default, only notes how far over it is); without, the caller fits it later (after auto fix, which changes the length)."""
    edits, notes = editdoc.read(edit_md, {cid: s.words for cid, s in clips.items()})
    notes += [n for e in edits for n in e.notes]
    pieces = [Piece(intro.path, ((0.0, intro.duration),))] if intro else []
    for e in edits:
        src = clips[e.clip_id]
        sp = _spans(src.words, e.keep, edit.pad, edit.max_pause, src.duration)
        if sp:
            pieces.append(Piece(src.path, tuple(sp), sum(syllables(src.words[i].text) for i in e.keep)))
    if outro:
        pieces.append(Piece(outro.path, ((0.0, outro.duration),)))
    cut = CutList(tuple(pieces), edit.gap, tuple(notes))
    return fit(cut, max_duration, max_speedup, target) if fit_length else cut


def fit(cut: CutList, max_duration: float | None, max_speedup: float = 1.0, target: float | None = None) -> CutList:
    """`cut` with each clip's speed set so the episode fits its goal, slowest pace first (see the module doc), plus
    a note naming the clips sped up, or one saying how far over it still is. Speeds already set are redone.
    The goal is `target` seconds when given (ValueError if it is not positive; it may be above max_duration, and one at or past the
    natural length changes nothing), else max_duration."""
    if target is not None and target <= 0:
        raise ValueError(f"the target must be above 0, got {target}")
    goal = target or max_duration
    pieces = [replace(p, speed=1.0) for p in cut.pieces]
    over = lambda ps: CutList(tuple(ps), cut.gap, ()).duration - goal  # noqa: E731
    notes = list(cut.notes)
    if not goal or over(pieces) <= 0:
        return CutList(tuple(pieces), cut.gap, tuple(notes))
    speech = [k for k, p in enumerate(pieces) if p.syllables and p.length]
    if max_speedup > 1 and speech:
        def at(target: float) -> list[Piece]:
            ps = list(pieces)
            for k in speech:
                ps[k] = replace(ps[k], speed=min(max_speedup, max(1.0, target / ps[k].pace)))
            return ps
        lo, hi = min(pieces[k].pace for k in speech), max(pieces[k].pace for k in speech) * max_speedup
        for _ in range(60):                    # the lowest target pace that fits
            mid = (lo + hi) / 2
            lo, hi = (lo, mid) if over(at(mid)) <= 0 else (mid, hi)
        pieces = at(hi)
        for k in speech:                       # a speed-up nobody hears is not worth the processing
            s = pieces[k].speed
            pieces[k] = replace(pieces[k], speed=1.0 if s < 1.005 else min(max_speedup, math.ceil(s * 1000) / 1000))
        fast = sorted((p for p in pieces if p.speed > 1), key=lambda p: -p.speed)
        if fast:
            notes.append(i18n.Note("note.sped_up", list=", ".join(f"{p.source.stem} ×{p.speed:.2f}" for p in fast)))
    d = CutList(tuple(pieces), cut.gap, ()).duration
    if d > goal + 0.05:
        even = {"speedup": f"{max_speedup:g}"} if max_speedup > 1 and speech else None
        if target:
            notes.append(i18n.Note("note.over_target_even" if even else "note.over_target", target=editdoc.mmss(target),
                                   secs=f"{d - target:.0f}", **(even or {})))
        else:
            notes.append(i18n.Note("note.over_max_even" if even else "note.over_max", secs=f"{d - max_duration:.0f}",
                                   min=f"{d / 60:.1f}", max=f"{max_duration / 60:.0f}", **(even or {})))
    return CutList(tuple(pieces), cut.gap, tuple(notes))


def word_times(cut: CutList, clips: dict[str, Source]) -> list[tuple[float, float, str, int]]:
    """Where each played word lands in the episode `cut` renders (render.realise): (start, end, clip id, word index)
    in episode seconds, in play order. A word plays when its start falls in a kept span."""
    by_path = {s.path: cid for cid, s in clips.items()}
    out, at = [], 0.0
    for p in cut.pieces:
        if cid := by_path.get(p.source):
            words = clips[cid].words
            starts, done = [w.start for w in words], 0.0
            for a, b in p.spans:
                for i in range(bisect_left(starts, a), bisect_left(starts, b)):
                    out.append((at + (done + starts[i] - a) / p.speed, at + (done + min(words[i].end, b) - a) / p.speed, cid, i))
                done += b - a
        at += p.duration + cut.gap
    return out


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
