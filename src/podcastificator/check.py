"""Quality checks: audio problems a listener would hear, reported as notes saying where they are.

    raw_notes(clips)                          clipping and dropouts in the recordings as received
    clip_notes(prepared, check)               prepared clips (their cached loudness and SNR) that are silent, noisy, or
                                              far louder/quieter than the rest
    episode(path, cut, prepared, loudness, check) -> (notes, score)
                                              dead air, loudness, loudness range and true peak of the finished file,
                                              cuts that land on speech and fillers left in, plus the score (score.py)

The detectors (clipped, dropouts, silences, snr) are pure numpy over (n, channels) or (n,) sample arrays.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from statistics import median
from typing import TYPE_CHECKING

import numpy as np

from . import audio, i18n
from .clips import Clip
from . import score
from .config import CheckSettings
from .cutlist import CutList
from .editdoc import mmss, tok

if TYPE_CHECKING:   # prepared caches these checks, so it imports this module
    from .prepared import PreparedClip

WINDOW = 0.05           # s, level-measuring window for silence
CLIP_LEVEL = 0.99       # |sample| at or above this is at full scale
SILENT_CLIP = -60.0     # LUFS below which a whole clip counts as silent
TP_MARGIN = 0.5         # dB the encoded file may overshoot audio.TRUE_PEAK before it is flagged
SHOWN = 3               # timestamps listed per note before "+N more"
SNR_CAP = 60.0          # dB; a clip whose pauses are digital zero reports this rather than infinity
EDGE = 0.03             # s of source audio just inside a cut that must be quiet
HARD_CUT = 12.0         # dB; a cut edge within this of the clip's speech level lands on speech


def at(t: float) -> str:
    """m:ss.t, the precision a location in a clip is written with ("004_Guest @ 0:37.4"); the editor links these."""
    t = round(t, 1)
    return f"{int(t // 60)}:{t % 60:04.1f}"


def _times(ts: list[float]) -> str:
    times = ", ".join(at(t) for t in ts[:SHOWN])
    return i18n.Note("note.more", times=times, n=len(ts) - SHOWN) if len(ts) > SHOWN else times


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


def snr(x: np.ndarray, sr: int) -> float:
    """Estimated speech-to-noise ratio in dB: the loud frames (90th percentile) over the quiet ones (10th), which in
    speech are the pauses between words."""
    p = frame_power(x, sr)
    if not p.size:
        return 0.0
    speech, noise = np.percentile(p, 90), np.percentile(p, 10)
    if speech <= 0:
        return 0.0
    return SNR_CAP if noise <= 0 else min(SNR_CAP, 10 * float(np.log10(speech / noise)))


@dataclass(frozen=True)
class Splice:
    at: float           # seconds into the episode
    source: Path
    src_at: float       # seconds into the source
    side: str           # "out": audio before it is kept; "in": audio after it is kept


def splices(cut: CutList, lengths: dict[Path, float]) -> list[Splice]:
    """Every cut edge inside a source, in episode time. A span that starts at 0 or ends at the source's end is
    the recording's own edge, not a cut."""
    out, t0 = [], 0.0
    for p in cut.pieces:
        acc = t0
        for a, b in p.spans:
            if a > 0.01:
                out.append(Splice(acc, p.source, a, "in"))
            if b < lengths.get(p.source, b) - 0.01:
                out.append(Splice(acc + (b - a) / p.speed, p.source, b, "out"))
            acc += (b - a) / p.speed
        t0 += p.duration + cut.gap
    return out


def hard_cuts(cut: CutList, load=audio.load) -> tuple[int, list[Splice]]:
    """(cut edges, the ones landing on speech): an edge with sound within HARD_CUT dB of its clip's speech level in
    the EDGE seconds on both sides runs through a word or breath, which no fade hides. Silence on either side is a
    clean cut, even right at a word's onset or end."""
    audio_of = {src: load(src) for src in dict.fromkeys(p.source for p in cut.pieces)}
    level = {src: np.percentile(p, 90) if (p := frame_power(x, audio.SR)).size else 0.0 for src, x in audio_of.items()}
    found = splices(cut, {src: len(x) / audio.SR for src, x in audio_of.items()})
    hard = []
    n = int(EDGE * audio.SR)
    for s in found:
        x, speech = audio_of[s.source], level[s.source]
        i = int(s.src_at * audio.SR)
        loud = lambda w: w.size and np.mean(np.square(w)) >= speech * 10 ** (-HARD_CUT / 10)  # noqa: E731
        if speech > 0 and loud(x[max(0, i - n):i]) and loud(x[i:i + n]):
            hard.append(s)
    return len(found), hard


def kept_fillers(cut: CutList, words: dict[Path, list], fillers: tuple[str, ...]) -> list[tuple[float, str]]:
    """(episode second, word) of every filler word whose middle falls in a kept span."""
    want = {tok(f) for f in fillers}
    out, t0 = [], 0.0
    for p in cut.pieces:
        acc = t0
        for a, b in p.spans:
            for w in words.get(p.source, ()):
                mid = (w.start + w.end) / 2
                if a <= mid < b and tok(w.text) in want:
                    out.append((acc + (mid - a) / p.speed, w.text.strip()))
            acc += (b - a) / p.speed
        t0 += p.duration + cut.gap
    return out


def locate(cut: CutList, t: float) -> str:
    """Where second `t` of the rendered episode comes from: "004_Guest @ 0:37.4", or the gap after a piece."""
    t0 = 0.0
    for k, p in enumerate(cut.pieces):
        if t < t0 + p.duration:
            acc = t0
            for a, b in p.spans:
                if t < acc + (b - a) / p.speed:
                    return f"{p.source.stem} @ {at(a + (t - acc) * p.speed)}"   # a place in a clip: no words
                acc += (b - a) / p.speed
        t0 += p.duration
        if k + 1 < len(cut.pieces) and t < t0 + cut.gap:
            return i18n.Note("note.gap_after", stem=p.source.stem)
        t0 += cut.gap
    return i18n.Note("note.end")


def raw_notes(clips: list[Clip]) -> list[str]:
    notes = []
    for c in clips:
        x, sr = audio.decode(c.src)
        if ts := clipped(x, sr):
            notes.append(i18n.Note("note.raw_clips", label=c.label, times=_times(ts)))
        if ts := dropouts(x, sr):
            notes.append(i18n.Note("note.raw_dropout", label=c.label, times=_times(ts)))
    return notes


def order_notes(clips: list[Clip]) -> list[str]:
    """Numbering slips: one speaker twice in a row (pieces split from one clip excepted)."""
    return [i18n.Note("note.same_speaker", a=a.label, b=b.label, speaker=b.speaker)
            for a, b in zip(clips, clips[1:]) if a.speaker == b.speaker and a.key[0] != b.key[0]]


def _spread(heard: dict[str, float]) -> dict[str, float]:
    """Signed LU from the median clip, for clips that are not silent."""
    if len(heard) < 2:
        return {}
    mid = median(heard.values())
    return {k: v - mid for k, v in heard.items()}


def clip_notes(prepared: list[PreparedClip], check: CheckSettings) -> list[str]:
    lufs = {p.clip.label: p.lufs for p in prepared}
    notes = [i18n.Note("note.clip_silent", label=label, lufs=f"{v:.0f}") for label, v in lufs.items() if v < SILENT_CLIP]
    for label, d in _spread({k: v for k, v in lufs.items() if v >= SILENT_CLIP}).items():
        if abs(d) > check.clip_spread:
            notes.append(i18n.Note("note.clip_louder" if d > 0 else "note.clip_quieter", label=label, lu=f"{abs(d):.1f}"))
    notes += [i18n.Note("note.clip_noisy", label=p.clip.label, snr=f"{p.snr:.0f}")
              for p in prepared if p.lufs >= SILENT_CLIP and p.snr < check.snr_min]
    return notes


def episode(path: Path, cut: CutList, prepared: list[PreparedClip], loudness: float, check: CheckSettings,
            max_duration: float | None = None, load=audio.load) -> tuple[list[str], dict]:
    """Notes on the rendered file at `path` made from `cut`, and its score. `prepared`: the clips the cut may draw
    on; those it does draw on count toward clip match and noise."""
    x = load(path)
    dead = silences(x, audio.SR, check.silence_db, check.silence_min)
    notes = [i18n.Note("note.dead_air", secs=f"{b - a:.1f}", at=mmss(a), where=locate(cut, a)) for a, b in dead]
    findings = [{"kind": "dead_air", "start": round(a, 3), "end": round(b, 3)} for a, b in dead]
    m = audio.measure(path)
    i, tp, lra = float(m["input_i"]), float(m["input_tp"]), float(m["input_lra"])
    if abs(i - loudness) > check.loudness_tolerance:
        notes.append(i18n.Note("note.loudness", value=f"{i:.1f}", target=f"{loudness:g}", tol=f"{check.loudness_tolerance:g}"))
    if tp > audio.TRUE_PEAK + TP_MARGIN:
        notes.append(i18n.Note("note.true_peak", value=f"{tp:.1f}", limit=f"{audio.TRUE_PEAK + TP_MARGIN:g}"))
    if lra > check.lra_max:
        notes.append(i18n.Note("note.lra", value=f"{lra:.1f}", limit=f"{check.lra_max:g}"))
    n_splices, hard = hard_cuts(cut, load)
    if hard:
        findings.extend({"kind": "hard_cut", "start": round(s.at, 3)} for s in hard)
        where = ", ".join(f"{mmss(s.at)} ({s.source.stem} @ {at(s.src_at)})" for s in hard)   # all: each is a fix
        notes.append(i18n.Note("note.hard_cuts.other" if len(hard) > 1 else "note.hard_cuts.one", n=len(hard), where=where))
    used = {p.source for p in cut.pieces}
    clips = [p for p in prepared if p.wav in used]
    fill = kept_fillers(cut, {p.wav: p.words for p in clips}, check.fillers)
    if fill:
        findings.extend({"kind": "filler", "start": round(t, 3), "text": w} for t, w in fill)
        counts: dict[str, int] = {}
        for _, w in fill:
            counts[tok(w)] = counts.get(tok(w), 0) + 1
        notes.append(i18n.Note(
            "note.fillers.other" if len(fill) > 1 else "note.fillers.one", n=len(fill),
            counts=", ".join(f"{w} ×{n}" for w, n in sorted(counts.items(), key=lambda kv: -kv[1])),
            where=[locate(cut, t) for t, _ in fill]))
    heard = [p for p in clips if p.lufs >= SILENT_CLIP]
    spread = _spread({p.clip.label: p.lufs for p in heard})
    minutes = len(x) / audio.SR / 60
    measured = score.Measured(
        loudness=i, target=loudness, true_peak_over=tp - audio.TRUE_PEAK, lra=lra,
        clip_spread=max(map(abs, spread.values())) if spread else None,
        worst_snr=min(p.snr for p in heard) if heard else None,
        dead_air=sum(b - a for a, b in dead), splices=n_splices, hard_cuts=len(hard), fillers=len(fill),
        minutes=minutes, over=max(0.0, cut.duration / max_duration - 1) if max_duration else None)
    return notes, {**score.rate(measured), "findings": sorted(findings, key=lambda f: f["start"])}
