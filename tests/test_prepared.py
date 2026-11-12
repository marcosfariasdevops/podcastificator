"""Prepared clips rebuild exactly what their inputs invalidate. Uses the bundled ffmpeg and a fake transcriber."""

import json
import subprocess
from pathlib import Path

import pytest

from podcastifiator import audio  # noqa: F401  (puts the bundled ffmpeg on PATH)
from podcastifiator.clips import Clip
from podcastifiator.prepared import PreparedClips, StaleClip
from podcastifiator.transcribe import Word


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
    return PreparedClips(tmp_path / "work", lambda s: chains[s], t, vocab)


def logs():
    out = []
    return out, out.append


def test_first_get_builds_then_cache_is_reused(setup):
    tmp, clip, chains = setup
    t = FakeTranscriber()
    p = store(tmp, chains, t).get(clip, build=True, log=lambda m: None)
    assert p.words[0].text == " olá" and abs(p.duration - 1.0) < 0.05
    out, log = logs()
    store(tmp, chains, t).get(clip, build=True, log=log)
    assert out == [] and len(t.calls) == 1


@pytest.mark.parametrize("change, expect", [
    ("chain", ["enhance", "transcribe"]),
    ("raw", ["enhance", "transcribe"]),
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


def test_legacy_cache_is_adopted_without_rebuilding(setup):
    tmp, clip, chains = setup
    t = FakeTranscriber()
    s = store(tmp, chains, t)
    s.get(clip, build=True, log=lambda m: None)
    meta = tmp / "work" / "001_Host.words.json"
    meta.write_text(json.dumps(json.loads(meta.read_text())["words"]))   # the old list-only format
    out, log = logs()
    p = store(tmp, chains, t).get(clip, build=False, log=log)
    assert out == ["adopting existing cache for 001_Host"] and p.words[0].text == " olá" and len(t.calls) == 1
