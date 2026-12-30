"""Play a CutList into a finished, loudness-mastered file."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from . import jobs
from . import audio, i18n
from .config import OutputSettings
from .cutlist import CutList

FADE = 0.012  # seconds of fade at every splice, kills clicks


def realise(cut: CutList, dst: Path, output: OutputSettings, scratch: Path, log=print) -> float:
    """Decode, splice and master `cut` into `dst`. Returns the track length in seconds."""
    track = mix(cut)
    dst.parent.mkdir(parents=True, exist_ok=True)
    scratch.parent.mkdir(parents=True, exist_ok=True)
    audio.save_wav(track, scratch)
    try:
        log(i18n.Note("log.mastering"))
        jobs.checkpoint(final=True)
        audio.master(scratch, dst, output)
    finally:
        scratch.unlink(missing_ok=True)
    return len(track) / audio.SR


def mix(cut: CutList) -> np.ndarray:
    """Play the shared cut list before loudness mastering."""
    pieces = []
    for p in cut.pieces:
        jobs.checkpoint()
        x = audio.load(p.source)
        joined = _splice([x[int(a * audio.SR): int(b * audio.SR)] for a, b in p.spans], 0.0)
        pieces.append(audio.tempo(joined, p.speed))
    return _splice(pieces, cut.gap)


def _splice(pieces: list[np.ndarray], gap: float) -> np.ndarray:
    n = int(FADE * audio.SR)
    ramp = np.linspace(0, 1, n, dtype=np.float32)
    silence = np.zeros(int(gap * audio.SR), np.float32)
    joined = []
    for k, p in enumerate(pieces):
        p = p.copy()
        if len(p) > 2 * n:
            p[:n] *= ramp
            p[-n:] *= ramp[::-1]
        if k:
            joined.append(silence)
        joined.append(p)
    return np.concatenate(joined) if joined else np.zeros(0, np.float32)
