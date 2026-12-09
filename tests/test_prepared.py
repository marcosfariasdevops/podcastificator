"""Prepared clips rebuild exactly what their inputs invalidate. Uses the bundled ffmpeg and a fake transcriber."""

import subprocess
from pathlib import Path

import pytest

from podcastificator import audio  # noqa: F401  (puts the bundled ffmpeg on PATH)
from podcastificator.clips import Clip
from podcastificator.prepared import PreparedClips, StaleClip
from podcastificator.transcribe import Word


class FakeTranscriber:
    def __init__(self, key="fake"):
        self.key, self.calls = key, []

    def __call__(self, wav: Path, prompt):
        self.calls.append((wav.name, prompt))
        return [Word(0.1, 0.4, " olá", 0)]


def tone(path: Path, freq=440):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=frequency={freq}:duration=1",
                    str(path)], check=True)


@pytest.fixture
def setup(tmp_path):
    raw = tmp_path / "001_Host.wav"
    tone(raw)
    chains = {"Host": ["volume=1"]}
    return tmp_path, Clip("001", "Host", raw), chains


def store(tmp_path, chains, t, vocab=None):
    return PreparedClips(tmp_path / "work", lambda s, measure=None: chains[s], t, vocab)


def logs():
    out = []
    return out, out.append


def test_first_get_builds_then_cache_is_reused(setup):   # checks included: nothing is decoded again
    tmp, clip, chains = setup
    t = FakeTranscriber()
    p = store(tmp, chains, t).get(clip, build=True, log=lambda m: None)
    assert p.words[0].text == " olá" and abs(p.duration - 1.0) < 0.05
    out, log = logs()
    store(tmp, chains, t).get(clip, build=True, log=log)
    assert out == [] and len(t.calls) == 1


@pytest.mark.parametrize("change, expect", [
    ("chain", ["enhance", "transcribe", "check"]),
    ("raw", ["enhance", "transcribe", "check"]),
    ("vocabulary", ["transcribe"]),
    ("model", ["transcribe"]),
])
def test_changed_input_rebuilds_only_what_it_invalidates(setup, change, expect):
    tmp, clip, chains = setup
    store(tmp, chains, FakeTranscriber()).get(clip, build=True, log=lambda m: None)
    t, vocab = FakeTranscriber(), None
    if change == "chain":
        chains = {"Host": ["volume=0.5"]}
    elif change == "raw":
        tone(clip.src, 880)
    elif change == "vocabulary":
        vocab = "Cuité"
    elif change == "model":
        t = FakeTranscriber("fake-large")
    with pytest.raises(StaleClip):
        store(tmp, chains, t, vocab).get(clip, build=False)
    out, log = logs()
    store(tmp, chains, t, vocab).get(clip, build=True, log=log)
    assert [m.split()[0] for m in out] == expect


def test_each_chain_keeps_its_own_cache_and_a_stale_clip_can_read_the_last_one(setup):
    tmp, clip, chains = setup
    t = FakeTranscriber()
    store(tmp, chains, t).get(clip, build=True, log=lambda m: None)
    louder = {"Host": ["volume=2"]}
    old = PreparedClips(tmp / "work", lambda s, measure=None: louder[s], t, None, allow_stale=True).get(clip, build=False)
    assert old.stale and old.words[0].text == " olá"
    store(tmp, louder, t).get(clip, build=True, log=lambda m: None)
    out, log = logs()
    assert not store(tmp, chains, t).get(clip, build=True, log=log).stale and out == []   # back to the first chain


def test_a_cache_from_before_keyed_names_moves_to_its_keyed_name(setup):
    tmp, clip, chains = setup
    t = FakeTranscriber()
    p = store(tmp, chains, t).get(clip, build=True, log=lambda m: None)
    p.wav.replace(tmp / "work" / "001_Host.wav")
    p.wav.with_suffix(".words.json").replace(tmp / "work" / "001_Host.words.json")
    out, log = logs()
    assert store(tmp, chains, t).get(clip, build=True, log=log).wav == p.wav and out == []
    assert sorted(f.name for f in (tmp / "work").rglob("*")) == sorted([p.wav.parent.name, "001_Host.wav", "001_Host.words.json"])


def test_conditional_chain_measures_the_raw_clip_once(setup, monkeypatch):
    from podcastificator import prepared
    tmp, clip, _ = setup
    decodes = []
    real = prepared.audio.decode
    monkeypatch.setattr(prepared.audio, "decode", lambda p: decodes.append(p) or real(p))
    noisy = lambda s, measure: ["volume=1", *(["volume=0.5"] if measure()["snr"] < 35 else [])]
    out, log = logs()
    store_ = PreparedClips(tmp / "work", noisy, FakeTranscriber(), None)
    store_.get(clip, build=True, log=log)
    assert any("raw snr 0 dB, 0 clipping events -> volume, volume" in m for m in out)   # a steady tone: no pauses
    n = len(decodes)
    store_.get(clip, build=True, log=lambda m: None)
    assert len(decodes) == n   # measurements and checks both cached
