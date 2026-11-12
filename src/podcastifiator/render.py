"""Turn kept words into audio spans and splice them into one track."""

from __future__ import annotations

import numpy as np

from .audio import SR
from .transcribe import Word

FADE = 0.012  # seconds of fade at every splice, kills clicks


def spans(words: list[Word], keep: list[int], pad: float, max_pause: float, clip_len: float) -> list[tuple[float, float]]:
    """Kept words -> [(start, end)] in clip seconds. Long pauses get shortened to max_pause."""
    if not keep:
        return []
    keep = sorted(keep)
    out: list[list[float]] = []
    prev = None
    for i in keep:
        w = words[i]
        lo = max(0.0, w.start - pad)
        if i > 0 and (i - 1) not in keep:            # previous word was cut: don't bleed into it
            lo = max(lo, words[i - 1].end)
        hi = min(clip_len, w.end + pad)
        if i + 1 < len(words) and (i + 1) not in keep:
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


def splice(pieces: list[np.ndarray], gap: float) -> np.ndarray:
    n = int(FADE * SR)
    ramp = np.linspace(0, 1, n, dtype=np.float32)
    silence = np.zeros(int(gap * SR), np.float32)
    out = []
    for p in pieces:
        p = p.copy()
        if len(p) > 2 * n:
            p[:n] *= ramp
            p[-n:] *= ramp[::-1]
        out.append(p)
    joined = []
    for k, p in enumerate(out):
        if k:
            joined.append(silence)
        joined.append(p)
    return np.concatenate(joined) if joined else np.zeros(0, np.float32)


def cut(x: np.ndarray, sp: list[tuple[float, float]]) -> np.ndarray:
    """Join a clip's spans with short fades (no added gap inside a clip)."""
    return splice([x[int(a * SR): int(b * SR)] for a, b in sp], 0.0)
