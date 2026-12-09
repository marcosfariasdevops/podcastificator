"""A render's waveform for the page: min/max per time step and its long silences, kept beside the file."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from . import audio

RATE = 8000          # WHY: peaks need no more detail than a screen shows, and decoding 8 kHz is quick
STEP = 0.05          # seconds per min/max pair
SILENCE_DB = -50.0
SILENCE_MIN = 2.0    # seconds below SILENCE_DB that count as a gap
VERSION = 1


def peaks_file(rendered: Path) -> Path:
    """Where the peaks are kept: <name>-v3.mp3 -> <name>-v3.peaks.json."""
    return rendered.with_suffix(".peaks.json")


def compute(rendered: Path) -> dict:
    """{step, min, max, duration, silences}: the envelope of `rendered` per STEP seconds, and [start, end] seconds
    of each run of at least SILENCE_MIN below SILENCE_DB."""
    x = audio.load(rendered, RATE)
    per = round(STEP * RATE)
    blocks = -(-x.size // per)
    padded = np.zeros(blocks * per, np.float32)
    padded[: x.size] = x
    grid = padded.reshape(blocks, per) if blocks else padded.reshape(0, per)
    lo, hi = (grid.min(axis=1), grid.max(axis=1)) if blocks else (np.zeros(0), np.zeros(0))
    quiet = np.maximum(np.abs(lo), np.abs(hi)) < 10 ** (SILENCE_DB / 20)
    return {"version": VERSION, "step": STEP, "duration": round(x.size / RATE, 3),
            "min": [round(float(v), 3) for v in lo], "max": [round(float(v), 3) for v in hi],
            "silenceDb": SILENCE_DB, "silences": _runs(quiet)}


def _runs(quiet: np.ndarray) -> list[list[float]]:
    runs, start = [], None
    for k, q in enumerate([*quiet.tolist(), False]):
        if q and start is None:
            start = k
        elif not q and start is not None:
            if (k - start) * STEP >= SILENCE_MIN:
                runs.append([round(start * STEP, 3), round(k * STEP, 3)])
            start = None
    return runs


def peaks(rendered: Path) -> dict:
    """The waveform of `rendered`, from the file beside it unless that is older than the render or unreadable."""
    cache, st = peaks_file(rendered), rendered.stat()
    try:
        kept = json.loads(cache.read_text())
        if kept["version"] == VERSION and kept["source"] == [st.st_size, st.st_mtime_ns]:
            return kept
    except (OSError, ValueError, KeyError):
        pass
    data = {**compute(rendered), "source": [st.st_size, st.st_mtime_ns]}
    tmp = cache.with_name(cache.name + ".tmp")
    tmp.write_text(json.dumps(data, separators=(",", ":")))
    tmp.replace(cache)
    return data
