"""Quality score: the measurements behind the checks, rated 0–100 so renders can be compared at a glance.

    rate(Measured) -> dict   JSON-ready: overall, grade, audio, edit, and every metric with its own score

Each metric scores 100 at or better than its `good` value and falls linearly to 0 at its `bad` value. A group
(audio, edit) is the mean of its metrics, and overall is the mean of the two groups, so one bad metric costs its
group a share of its points and the breakdown always shows which one it was. The score rates the finished file;
the notes from the checks still say where each problem is.
"""

from __future__ import annotations

from dataclasses import dataclass

GRADES = ((90, "great"), (75, "good"), (50, "fair"), (0, "poor"))


@dataclass(frozen=True)
class Measured:
    loudness: float                 # integrated LUFS of the render
    target: float                   # output.loudness
    true_peak_over: float           # dB above the master's true-peak ceiling (≤ 0: under it)
    lra: float                      # loudness range, LU
    clip_spread: float | None       # largest LU gap between a used clip and the median clip; None with < 2 clips
    worst_snr: float | None         # lowest estimated SNR of a used clip, dB; None without clips
    dead_air: float                 # seconds of dead air in the render
    splices: int                    # cut points inside clips
    hard_cuts: int                  # of those, the ones landing on speech
    fillers: int                    # hesitation words kept
    minutes: float                  # render length
    over: float | None              # fraction over max_duration (0 if under); None when the format has no max


def _lin(v: float, good: float, bad: float) -> int:
    t = (v - good) / (bad - good)
    return round(100 * min(1.0, max(0.0, 1 - t)))


def _metric(key, group, label, shown, score) -> dict:
    return {"key": key, "group": group, "label": label, "shown": shown, "score": score}


def rate(m: Measured) -> dict:
    off = abs(m.loudness - m.target)
    per_min = m.fillers / m.minutes if m.minutes else 0.0
    hard = m.hard_cuts / m.splices if m.splices else 0.0
    metrics = [
        _metric("loudness", "audio", "Loudness on target", f"{m.loudness:.1f} LUFS ({off:.1f} LU off)", _lin(off, 0.5, 3)),
        _metric("true_peak", "audio", "Headroom", "under the ceiling" if m.true_peak_over <= 0
                else f"{m.true_peak_over:.1f} dB over the ceiling", _lin(m.true_peak_over, 0.5, 3)),
        _metric("lra", "audio", "Even level", f"{m.lra:.1f} LU range", _lin(m.lra, 8, 16)),
    ]
    if m.clip_spread is not None:
        metrics.append(_metric("clip_match", "audio", "Clips match", f"furthest clip {m.clip_spread:.1f} LU off",
                               _lin(m.clip_spread, 1, 6)))
    if m.worst_snr is not None:
        metrics.append(_metric("noise", "audio", "Clean background", f"noisiest clip {m.worst_snr:.0f} dB SNR",
                               _lin(-m.worst_snr, -35, -15)))
    metrics += [
        _metric("dead_air", "edit", "No dead air", f"{m.dead_air:.1f} s", _lin(m.dead_air, 0, 10)),
        _metric("hard_cuts", "edit", "Clean cuts", f"{m.hard_cuts} of {m.splices} cuts on speech",
                _lin(hard, 0.05, 0.4)),
        _metric("fillers", "edit", "Few fillers", f"{m.fillers} kept ({per_min:.1f}/min)", _lin(per_min, 0.5, 5)),
    ]
    if m.over is not None:
        metrics.append(_metric("length", "edit", "Fits the slot", "within max duration" if m.over <= 0
                               else f"{100 * m.over:.0f}% over max duration", _lin(m.over, 0, 0.2)))
    groups = {g: round(sum(x["score"] for x in metrics if x["group"] == g) /
                       sum(1 for x in metrics if x["group"] == g)) for g in ("audio", "edit")}
    overall = round((groups["audio"] + groups["edit"]) / 2)
    return {"overall": overall, "grade": grade(overall), **groups, "metrics": metrics}


def grade(score: int) -> str:
    return next(word for floor, word in GRADES if score >= floor)
