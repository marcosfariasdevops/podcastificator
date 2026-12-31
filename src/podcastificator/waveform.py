"""A render's waveform for the page: min/max per time step and its long silences, kept beside the file."""

from __future__ import annotations

import json
from contextlib import closing
from math import ceil, isfinite
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from . import audio, i18n, jobs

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
    per = round(STEP * RATE)
    lo, hi, quiet = [], [], []
    samples = 0
    # Decode bounded batches of whole peak blocks. Only the last can need padding.
    with closing(audio.mono_blocks(rendered, RATE, per * 1024)) as chunks:
        for x in chunks:
            samples += x.size
            blocks = -(-x.size // per)
            if x.size != blocks * per:
                x = np.pad(x, (0, blocks * per - x.size))
            grid = x.reshape(blocks, per)
            lows, highs = grid.min(axis=1), grid.max(axis=1)
            if not np.isfinite(lows).all() or not np.isfinite(highs).all():
                raise ValueError("Non-finite decoded audio.")
            lo.extend(round(float(v), 3) for v in lows)
            hi.extend(round(float(v), 3) for v in highs)
            quiet.extend((np.maximum(np.abs(lows), np.abs(highs)) < 10 ** (SILENCE_DB / 20)).tolist())
    jobs.checkpoint()
    return {"version": VERSION, "step": STEP, "duration": round(samples / RATE, 3),
            "min": lo, "max": hi, "silenceDb": SILENCE_DB, "silences": _runs(np.asarray(quiet, dtype=bool))}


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


def source_stamp(rendered: Path) -> list[int]:
    stat = rendered.stat()
    return [stat.st_size, stat.st_mtime_ns]


def _valid(data, stamp) -> bool:
    """Ignore incomplete, malformed or stale caches; their values are not trusted."""
    if not isinstance(data, dict) or data.get("version") != VERSION or data.get("source") != stamp:
        return False
    try:
        lo, hi, duration = data["min"], data["max"], data["duration"]
        if (data["step"] != STEP or data["silenceDb"] != SILENCE_DB or
                not isinstance(lo, list) or not isinstance(hi, list) or len(lo) != len(hi) or
                not isfinite(duration) or duration < 0 or abs(len(lo) * STEP - duration) > STEP + .001):
            return False
        if any(not isfinite(a) or not isfinite(b) or a > b for a, b in zip(lo, hi)):
            return False
        gaps = data["silences"]
        return isinstance(gaps, list) and all(isinstance(pair, list) and len(pair) == 2 and
                all(isfinite(v) for v in pair) and 0 <= pair[0] < pair[1] <= duration + STEP + .001 for pair in gaps)
    except (TypeError, ValueError, KeyError, OverflowError):
        return False


def peaks(rendered: Path) -> dict:
    """Read a current cache or compute an envelope, then publish it atomically.
    A concurrent change to the recording invalidates the result.
    """
    cache, stamp = peaks_file(rendered), source_stamp(rendered)
    if not cache.is_symlink():
        try:
            kept = json.loads(cache.read_text())
            if _valid(kept, stamp) and source_stamp(rendered) == stamp:
                jobs.checkpoint()
                return kept
        except (OSError, ValueError):
            pass
    data = {**compute(rendered), "source": stamp}
    jobs.checkpoint()
    if source_stamp(rendered) != stamp:
        raise i18n.Invalid("err.render_changed")
    if not cache.is_symlink():
        with TemporaryDirectory(dir=cache.parent, prefix=".peaks-") as directory:
            tmp = Path(directory) / cache.name
            tmp.write_text(json.dumps(data, separators=(",", ":")))
            jobs.checkpoint()
            if source_stamp(rendered) != stamp:
                raise i18n.Invalid("err.render_changed")
            if not cache.is_symlink():
                tmp.replace(cache)
    return data


def reduced(data: dict, max_points: int) -> dict:
    """Preserve extrema while bounding the peak-pair count for a native UI."""
    if max_points < 1:
        raise ValueError("Invalid peak limit.")
    size = len(data["min"])
    stride = max(1, ceil(size / max_points))
    return {**data, "step": round(data["step"] * stride, 6),
            "min": [min(data["min"][i:i + stride]) for i in range(0, size, stride)],
            "max": [max(data["max"][i:i + stride]) for i in range(0, size, stride)]}
