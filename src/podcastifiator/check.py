"""Quality checks: audio problems a listener would hear, reported as notes saying where they are.

    raw_notes(clips)                          clipping and dropouts in the recordings as received
    clip_notes(prepared, check)               prepared clips (their cached loudness) that are silent or far louder/quieter than the rest
    episode_notes(path, cut, loudness, check) dead air, loudness and true peak of the finished file

The detectors (clipped, dropouts, silences) are pure numpy over (n, channels) or (n,) sample arrays.
"""

from __future__ import annotations

from pathlib import Path
from statistics import median
from typing import TYPE_CHECKING

import numpy as np

from . import audio
from .clips import Clip
from .config import CheckSettings
from .cutlist import CutList
from .editdoc import mmss

if TYPE_CHECKING:   # prepared caches these checks, so it imports this module
    from .prepared import PreparedClip

WINDOW = 0.05           # s, level-measuring window for silence
CLIP_LEVEL = 0.99       # |sample| at or above this is at full scale
SILENT_CLIP = -60.0     # LUFS below which a whole clip counts as silent
TP_MARGIN = 0.5         # dB the encoded file may overshoot audio.TRUE_PEAK before it is flagged
SHOWN = 3               # timestamps listed per note before "+N more"


def _times(ts: list[float]) -> str:
    more = f" (+{len(ts) - SHOWN} more)" if len(ts) > SHOWN else ""
    return ", ".join(mmss(t) for t in ts[:SHOWN]) + more


def _2d(x: np.ndarray) -> np.ndarray:
    return x.reshape(len(x), -1)


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """[start, end) index pairs of every run of True."""
    d = np.diff(np.concatenate(([0], mask.astype(np.int8), [0])))
    return list(zip(np.flatnonzero(d == 1).tolist(), np.flatnonzero(d == -1).tolist()))


def _rms_db(x: np.ndarray) -> float:
    r = float(np.sqrt(np.mean(np.square(x)))) if x.size else 0.0
    return 20 * np.log10(r) if r > 0 else float("-inf")


def clipped(x: np.ndarray, sr: int, min_samples: int = 3, merge: float = 0.05) -> list[float]:
    """Start times of clipping events: full-scale samples grouped when closer than `merge` seconds."""
    hits = np.flatnonzero(np.any(np.abs(_2d(x)) >= CLIP_LEVEL, axis=1))
    if not hits.size:
        return []
    groups = np.split(hits, np.flatnonzero(np.diff(hits) > merge * sr) + 1)
    return [g[0] / sr for g in groups if len(g) >= min_samples]


def dropouts(x: np.ndarray, sr: int, shortest: float = 0.005, longest: float = 0.25,
             loud_db: float = -40.0, edge: float = 0.5) -> list[float]:
    """Start times of brief digital-zero gaps with audible sound on both sides (lost packets, buffer underruns).
    Longer zero runs are left alone: those are noise gates in pauses, not glitches."""
    x = _2d(x)
    ctx = int(0.02 * sr)
    out = []
    for a, b in _runs(np.all(x == 0, axis=1)):
        if not shortest * sr <= b - a <= longest * sr or a < edge * sr or b > len(x) - edge * sr:
            continue
        if _rms_db(x[a - ctx:a]) > loud_db and _rms_db(x[b:b + ctx]) > loud_db:
            out.append(a / sr)
    return out


def frame_power(x: np.ndarray, sr: int) -> np.ndarray:
    """Mean power of each WINDOW-long frame, taken from the loudest channel."""
    x = _2d(x)
    n = int(WINDOW * sr)
    frames = len(x) // n
    if not frames:
        return np.zeros(0)
    return np.square(x[:frames * n]).reshape(frames, n, -1).mean(axis=1).max(axis=1)


def silences(x: np.ndarray, sr: int, db: float, min_len: float) -> list[tuple[float, float]]:
    """(start, end) seconds of stretches quieter than `db` dBFS lasting at least `min_len`."""
    quiet = frame_power(x, sr) < 10 ** (db / 10)
    return [(a * WINDOW, b * WINDOW) for a, b in _runs(quiet) if (b - a) * WINDOW >= min_len]


def locate(cut: CutList, t: float) -> str:
    """Where second `t` of the rendered episode comes from: "004_Guest @ 0:37", or the gap after a piece."""
    t0 = 0.0
    for k, p in enumerate(cut.pieces):
        if t < t0 + p.duration:
            acc = t0
            for a, b in p.spans:
                if t < acc + (b - a):
                    return f"{p.source.stem} @ {mmss(a + t - acc)}"
                acc += b - a
        t0 += p.duration
        if k + 1 < len(cut.pieces) and t < t0 + cut.gap:
            return f"gap after {p.source.stem}"
        t0 += cut.gap
    return "end"


def raw_notes(clips: list[Clip]) -> list[str]:
    notes = []
    for c in clips:
        x, sr = audio.decode(c.src)
        if ts := clipped(x, sr):
            notes.append(f"{c.label}: raw recording clips at {_times(ts)}. Ask for a lower input level or a re-take")
        if ts := dropouts(x, sr):
            notes.append(f"{c.label}: raw recording drops out at {_times(ts)}")
    return notes


def clip_notes(prepared: list[PreparedClip], check: CheckSettings) -> list[str]:
    lufs = {p.clip.label: p.lufs for p in prepared}
    notes = [f"{label}: prepared clip is silent ({v:.0f} LUFS)" for label, v in lufs.items() if v < SILENT_CLIP]
    heard = {k: v for k, v in lufs.items() if v >= SILENT_CLIP}
    if len(heard) > 1:
        mid = median(heard.values())
        for label, v in heard.items():
            if abs(v - mid) > check.clip_spread:
                side = "louder" if v > mid else "quieter"
                notes.append(f"{label}: {abs(v - mid):.1f} LU {side} than the other clips (check its chain)")
    return notes


def episode_notes(path: Path, cut: CutList, loudness: float, check: CheckSettings) -> list[str]:
    x = audio.load(path)
    notes = [f"dead air {b - a:.1f}s at {mmss(a)} ({locate(cut, a)})"
             for a, b in silences(x, audio.SR, check.silence_db, check.silence_min)]
    m = audio.measure(path)
    i, tp = float(m["input_i"]), float(m["input_tp"])
    if abs(i - loudness) > check.loudness_tolerance:
        notes.append(f"episode loudness {i:.1f} LUFS, target {loudness:g} (±{check.loudness_tolerance:g})")
    if tp > audio.TRUE_PEAK + TP_MARGIN:
        notes.append(f"episode true peak {tp:.1f} dBTP, above {audio.TRUE_PEAK + TP_MARGIN:g} (may distort on playback)")
    return notes
