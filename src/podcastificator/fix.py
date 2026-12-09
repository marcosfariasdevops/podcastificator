"""Auto fix: a cut list made to sound right, measured from the audio, before it is rendered and checked.

    tidy(cut, max_pause, load) -> CutList

Whisper's word timestamps are often early at a word's end and late at its start, so a cut edge placed from them
lands on the word's tail or onset ("cut on speech"); and a pause Whisper folded into a word survives pause
shortening ("dead air"). tidy fixes both without touching edit.md:

  * edges: every cut edge inside a clip moves to the nearest quiet moment: an end edge forward by up to TAIL s,
    a start edge back by up to LEAD s, never into the neighbouring kept span. With no quiet moment in reach
    (connected speech) it moves to the quietest one.
  * pauses: a quiet stretch inside a kept span longer than max_pause is cut down to max_pause.

Quiet means QUIET_DB below the clip's speech level (its 90th-percentile FRAME power). A recording's own start and
end are not cut edges and stay where they are.
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np

from . import audio
from .cutlist import CutList

FRAME = 0.01      # s
QUIET_DB = 30.0   # dB below speech level
TAIL = 0.4        # s an end edge may move forward
LEAD = 0.25       # s a start edge may move back
SETTLE = 0.03     # s of quiet kept inside the edge, so the fade starts on silence


def _quiet(x: np.ndarray) -> np.ndarray:
    n = int(FRAME * audio.SR)
    frames = len(x) // n
    p = np.square(x[:frames * n]).reshape(frames, n).mean(axis=1) if frames else np.zeros(0)
    level = np.percentile(p, 90) if p.size else 0.0
    return p, p < level * 10 ** (-QUIET_DB / 10) if level > 0 else np.ones(len(p), bool)


def _forward(p: np.ndarray, quiet: np.ndarray, t: float, limit: float) -> float:
    """An end edge at t moved forward (not past limit) to SETTLE s into the first quiet stretch."""
    i, stop = int(np.ceil(t / FRAME - 1e-9)), min(len(p), int(limit / FRAME))
    if i >= stop:
        return t
    q = np.flatnonzero(quiet[i:stop])
    if not q.size:
        return (i + int(np.argmin(p[i:stop]))) * FRAME
    j = i + q[0]
    if j == i:
        return t                                     # already quiet
    k = j
    while k < stop and quiet[k] and (k - j) * FRAME < SETTLE:
        k += 1
    return k * FRAME


def _back(p: np.ndarray, quiet: np.ndarray, t: float, limit: float) -> float:
    """A start edge at t moved back (not before limit) to SETTLE s into the last quiet stretch before it."""
    i, stop = int(t / FRAME), max(0, int(np.ceil(limit / FRAME - 1e-9)))
    if i <= stop or i > len(p):
        return t
    q = np.flatnonzero(quiet[stop:i])
    if not q.size:
        return (stop + int(np.argmin(p[stop:i]))) * FRAME
    j = stop + q[-1]
    if j == i - 1:
        return t                                     # already quiet
    k = j + 1
    while k > stop and quiet[k - 1] and (j + 1 - k) * FRAME < SETTLE:
        k -= 1
    return k * FRAME


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    d = np.diff(np.concatenate(([0], mask.astype(np.int8), [0])))
    return list(zip(np.flatnonzero(d == 1).tolist(), np.flatnonzero(d == -1).tolist()))


def _shorten(spans: list[tuple[float, float]], quiet: np.ndarray, max_pause: float) -> list[tuple[float, float]]:
    out = []
    for a, b in spans:
        i, j = int(np.ceil(a / FRAME)), int(b / FRAME)
        for s, e in _runs(quiet[i:j]) if j > i else []:
            s, e = (i + s) * FRAME, (i + e) * FRAME
            if e - s > max_pause and s > a and e < b:     # a pause between sounds, not a span's own edge
                out.append((a, s + max_pause / 2))
                a = e - max_pause / 2
        out.append((a, b))
    return out


def tidy(cut: CutList, max_pause: float, load=audio.load) -> CutList:
    pieces, cache = [], {}
    for piece in cut.pieces:
        if piece.source not in cache:
            x = load(piece.source)
            cache[piece.source] = (len(x) / audio.SR, *_quiet(x))
        length, p, quiet = cache[piece.source]
        spans = []
        for k, (a, b) in enumerate(piece.spans):
            before = spans[-1][1] if spans else 0.0
            after = piece.spans[k + 1][0] if k + 1 < len(piece.spans) else length
            if a > 0.01:
                a = _back(p, quiet, a, max(before, a - LEAD))
            if b < length - 0.01:
                b = _forward(p, quiet, b, min(after, b + TAIL))
            if spans and a <= spans[-1][1] + FRAME:   # edges met: the cut removes nothing, so drop it
                spans[-1] = (spans[-1][0], b)
            else:
                spans.append((a, b))
        pieces.append(replace(piece, spans=tuple(_shorten(spans, quiet, max_pause))))
    return CutList(tuple(pieces), cut.gap, cut.notes)
