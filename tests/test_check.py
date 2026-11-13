"""Quality checks find what a listener would hear, and say where it is in the episode."""

import subprocess
from pathlib import Path

import numpy as np
import pytest

from podcastifiator import audio, check
from podcastifiator.clips import Clip
from podcastifiator.config import CheckSettings
from podcastifiator.cutlist import CutList, Piece
from podcastifiator.prepared import PreparedClip

SR = 8000
SETTINGS = CheckSettings(silence_db=-50, silence_min=1.5, loudness_tolerance=1.0, clip_spread=3.0)


def speech(seconds: float, level: float = 0.3, seed: int = 0) -> np.ndarray:
    return (np.random.default_rng(seed).uniform(-level, level, int(seconds * SR))).astype(np.float32)


def test_long_silence_is_found_and_short_pauses_are_not():
    x = np.concatenate([speech(2), np.zeros(int(0.9 * SR)), speech(2), np.full(int(2 * SR), 1e-4), speech(1)])
    (a, b), = check.silences(x, SR, db=-50, min_len=1.5)
    assert a == pytest.approx(4.9, abs=0.06) and b - a == pytest.approx(2.0, abs=0.06)


def test_clipping_reports_events_not_lone_peaks():
    x = speech(4)
    x[int(1.0 * SR)] = 1.0                           # one stray peak: not clipping
    x[int(2.0 * SR): int(2.0 * SR) + 40] = 1.0       # flat top
    x[int(3.0 * SR): int(3.0 * SR) + 40:2] = -1.0    # ringing around full scale, as lossy decoders produce
    assert check.clipped(x, SR) == pytest.approx([2.0, 3.0], abs=0.01)


def test_dropout_is_a_short_zero_gap_inside_sound():
    x = speech(4)
    x[int(1.0 * SR): int(1.03 * SR)] = 0                 # 30 ms hole mid-speech: dropout
    x[int(2.5 * SR): int(3.0 * SR)] = 0                  # 500 ms of zeros: a noise gate, not a glitch
    stereo = np.stack([x, x], axis=1)
    assert check.dropouts(stereo, SR) == pytest.approx([1.0], abs=0.001)


def test_locate_maps_episode_time_back_to_clip_time():
    cut = CutList((Piece(Path("intro.wav"), ((0.0, 5.0),)),
                   Piece(Path("004_Guest.wav"), ((10.0, 20.0), (30.0, 40.0)))), gap=0.5, notes=())
    assert check.locate(cut, 2.0) == "intro @ 0:02"
    assert check.locate(cut, 5.2) == "gap after intro"
    assert check.locate(cut, 5.5 + 12.0) == "004_Guest @ 0:32"
    assert check.locate(cut, 99.0) == "end"


def wav(path: Path, src: str) -> Path:
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", src, "-ac", "1", str(path)], check=True)
    return path


def prepared(path: Path) -> PreparedClip:
    return PreparedClip(Clip("001", path.stem, path), path, 3.0, [], float(audio.measure(path)["input_i"]), [])


def test_clip_levels_flag_silent_and_outlier_clips(tmp_path):
    clips = [prepared(wav(tmp_path / f"{name}.wav", src)) for name, src in [
        ("a", "sine=frequency=300:duration=3,volume=0.3"),
        ("b", "sine=frequency=500:duration=3,volume=0.3"),
        ("quiet", "sine=frequency=400:duration=3,volume=0.02"),
        ("mute", "anullsrc=r=44100:cl=mono:d=3"),
    ]]
    notes = check.clip_notes(clips, SETTINGS)
    assert len(notes) == 2
    assert notes[0].startswith("001_mute: prepared clip is silent")
    assert notes[1].startswith("001_quiet: ") and "quieter" in notes[1]


def test_episode_check_reports_dead_air_with_its_source_and_loudness(tmp_path):
    ep = wav(tmp_path / "ep.wav", "sine=frequency=440:duration=3,volume=0.3[a];anullsrc=r=44100:cl=mono:d=2[s];"
                                  "sine=frequency=440:duration=3,volume=0.3[b];[a][s][b]concat=n=3:v=0:a=1")
    cut = CutList((Piece(Path("001_Host.wav"), ((0.0, 8.0),)),), gap=0.35, notes=())
    notes = check.episode_notes(ep, cut, loudness=-16, check=SETTINGS)
    assert notes[0].startswith("dead air 2.0s at 0:03 (001_Host @ 0:03)")
    assert any(n.startswith("episode loudness") for n in notes)


def test_raw_check_decodes_at_native_rate(tmp_path):
    raw = wav(tmp_path / "001_Host.wav", "sine=frequency=440:duration=2:sample_rate=48000,volume=16")
    x, sr = audio.decode(raw)
    assert sr == 48000 and x.shape[1] == 1
    notes = check.raw_notes([Clip("001", "Host", raw)])
    assert len(notes) == 1 and notes[0].startswith("001_Host: raw recording clips at 0:00")
