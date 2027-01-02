"""Quality checks find what a listener would hear, and say where it is in the episode."""

import subprocess
from pathlib import Path

import numpy as np
import pytest

from podcastificator import audio, check, score
from podcastificator.clips import Clip
from podcastificator.config import CheckSettings
from podcastificator.cutlist import CutList, Piece
from podcastificator.prepared import PreparedClip
from podcastificator.transcribe import Word

SR = 8000
SETTINGS = CheckSettings(silence_db=-50, silence_min=1.5, loudness_tolerance=1.0, clip_spread=3.0, lra_max=10,
                         snr_min=20, fillers=("hã", "hum"))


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
    assert check.locate(cut, 2.0) == "intro @ 0:02.0"
    assert check.locate(cut, 5.2) == "gap after intro"
    assert check.locate(cut, 5.5 + 12.04) == "004_Guest @ 0:32.0"
    assert check.at(59.96) == "1:00.0" and check.at(83.25) == "1:23.2"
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
    cut = CutList((Piece(ep, ((0.0, 8.0),)),), gap=0.35, notes=())
    notes, sc = check.episode(ep, cut, [], loudness=-16, check=SETTINGS, max_duration=6)
    assert notes[0].startswith("dead air 2.0s at 0:03 (ep @ 0:03.0)")
    assert any(n.startswith("episode loudness") for n in notes)
    (finding,) = [f for f in sc["findings"] if f["kind"] == "dead_air"]
    assert finding["start"] == pytest.approx(3, abs=.1)
    assert finding["end"] == pytest.approx(5, abs=.1)
    by = {m["key"]: m for m in sc["metrics"]}
    assert by["dead_air"]["score"] == 80 and by["length"]["score"] < 100
    assert "clip_match" not in by and "noise" not in by       # no clips given: nothing to rate them on
    assert 0 <= sc["overall"] <= 100 and sc["grade"] in {"great", "good", "fair", "poor"}


def test_raw_check_decodes_at_native_rate(tmp_path):
    raw = wav(tmp_path / "001_Host.wav", "sine=frequency=440:duration=2:sample_rate=48000,volume=16")
    x, sr = audio.decode(raw)
    assert sr == 48000 and x.shape[1] == 1
    notes = check.raw_notes([Clip("001", "Host", raw)])
    assert len(notes) == 1 and notes[0].startswith("001_Host: raw recording clips at 0:00")


def test_snr_tells_a_noisy_recording_from_a_clean_one():
    rng = np.random.default_rng(1)
    talk = np.concatenate([speech(1, 0.3), np.zeros(int(0.5 * SR))] * 4)
    clean = talk + rng.normal(0, 1e-4, talk.size).astype(np.float32)
    noisy = talk + rng.normal(0, 0.03, talk.size).astype(np.float32)
    assert check.snr(clean, SR) > 50 and check.snr(noisy, SR) < 20
    assert check.snr(talk, SR) == check.SNR_CAP                # a noise gate's digital zero is not infinitely clean


def test_noisy_clip_is_noted():
    p = PreparedClip(Clip("001", "Guest", Path("g.wav")), Path("g.wav"), 3.0, [], -18.0, [], snr=12.0)
    assert check.clip_notes([p], SETTINGS) == [
        "001_Guest: noisy, speech only 12 dB above the background (estimated; ask for a quieter room or strengthen the denoiser)"]


def test_cuts_on_speech_are_found_and_cuts_in_pauses_are_not(monkeypatch):
    monkeypatch.setattr(audio, "SR", SR)
    tone = lambda s: speech(s, 0.3)                                            # noqa: E731
    src = np.concatenate([tone(1), np.zeros(int(0.5 * SR)), tone(1), np.zeros(int(0.5 * SR)), tone(1)])   # 4 s
    a = Path("001_Host.wav")
    # spans: 0-1.25 (ends in a pause), 1.4-2.2 (starts in a pause, ends mid-word), 3.1-4.0 (starts mid-word, ends at the end)
    cut = CutList((Piece(a, ((0.0, 1.25), (1.4, 2.2), (3.1, 4.0))),), gap=0.35, notes=())
    n, hard = check.hard_cuts(cut, load=lambda p: src)
    assert n == 4                                    # 0.0 and 4.0 are the recording's own edges
    assert [(s.side, s.src_at) for s in hard] == [("out", 2.2), ("in", 3.1)]
    assert hard[0].at == pytest.approx(1.25 + 0.8)
    ep = Path("ep.wav")
    monkeypatch.setattr(audio, "measure", lambda path: {"input_i": "-16", "input_tp": "-2", "input_lra": "5"})
    notes, _ = check.episode(ep, cut, [], -16, SETTINGS, load=lambda p: src)
    assert "2 cuts land on speech at 0:02 (001_Host @ 0:02.2), 0:02 (001_Host @ 0:03.1)" in notes[-1]


def test_fillers_count_only_where_kept():
    a = Path("001_Host.wav")
    words = [Word(0.0, 0.3, " Hã,", 0), Word(0.4, 0.8, " bom", 0), Word(0.9, 1.2, " hum", 0), Word(1.3, 1.6, " dia", 0)]
    cut = CutList((Piece(a, ((0.0, 0.85), (1.25, 1.6))),), gap=0.35, notes=())   # the "hum" is cut
    assert check.kept_fillers(cut, {a: words}, ("hã", "hum")) == [(pytest.approx(0.15), "Hã,")]


def test_score_falls_with_each_problem_and_names_it():
    good = score.Measured(loudness=-16.2, target=-16, true_peak_over=-0.5, lra=6, clip_spread=0.8, worst_snr=40,
                          dead_air=0, splices=20, hard_cuts=0, fillers=0, minutes=10, over=0)
    s = score.rate(good)
    assert (s["overall"], s["grade"], s["audio"], s["edit"]) == (100, "great", 100, 100)
    from dataclasses import replace
    bad = score.rate(replace(good, worst_snr=15, hard_cuts=8, fillers=50))
    by = {m["key"]: m["score"] for m in bad["metrics"]}
    assert by["noise"] == 0 and by["hard_cuts"] == 0 and by["fillers"] == 0
    assert bad["audio"] == 80 and bad["edit"] == 50 and bad["grade"] == "fair"
    assert "over" not in {m["key"] for m in score.rate(replace(good, over=None))["metrics"]}
