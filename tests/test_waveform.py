"""A render's waveform: its envelope, its long silences, the cache beside it, and the API that serves it."""

import json
import threading
import urllib.error
import urllib.request

import numpy as np
import pytest
from test_webui import editor  # noqa: F401  (fixture)

from podcastificator import audio, jobs, waveform
from podcastificator.webui import server


def tone(seconds: float, level: float = 0.5) -> np.ndarray:
    t = np.arange(round(seconds * audio.SR)) / audio.SR
    return (level * np.sin(2 * np.pi * 440 * t)).astype(np.float32)


def write_render(path, parts):
    """Encode `parts` (float arrays at audio.SR) as the format `path` names."""
    raw = path.with_suffix(".raw")
    raw.write_bytes(np.concatenate(parts).tobytes())
    audio.run(["-y", "-f", "f32le", "-ar", str(audio.SR), "-ac", "1", "-i", str(raw), str(path)])
    raw.unlink()


@pytest.mark.parametrize("ext", ["wav", "mp3", "m4a"])
def test_envelope_and_the_long_silence_of_every_output_format(tmp_path, ext):
    f = tmp_path / f"ep-v1.{ext}"
    write_render(f, [tone(1), np.zeros(audio.SR * 3, np.float32), tone(1)])
    w = waveform.peaks(f)
    assert w["duration"] == pytest.approx(5, abs=0.15)
    assert max(w["max"][:15]) > 0.4 and min(w["min"][:15]) < -0.4          # the first tone
    assert max(w["max"][30:70]) < 0.05                                      # the gap
    (a, b), = w["silences"]
    assert (a, b) == (pytest.approx(1, abs=0.15), pytest.approx(4, abs=0.15))


def test_a_pause_shorter_than_the_threshold_is_not_a_gap(tmp_path):
    f = tmp_path / "ep-v1.wav"
    write_render(f, [tone(1), np.zeros(audio.SR, np.float32), tone(1), tone(1, 0.001)])   # 1 s of nothing, 1 s very quiet
    assert waveform.peaks(f)["silences"] == []


def test_peaks_are_kept_beside_the_render_and_recomputed_when_it_changes(tmp_path, monkeypatch):
    f = tmp_path / "ep-v1.wav"
    write_render(f, [tone(1)])
    first = waveform.peaks(f)
    kept = waveform.peaks_file(f)
    assert kept.name == "ep-v1.peaks.json" and json.loads(kept.read_text()) == first
    with monkeypatch.context() as patch:
        patch.setattr(waveform, "compute", lambda _: pytest.fail("cache not used"))
        assert waveform.peaks(f) == first
    kept.write_text(json.dumps({**first, "duration": 99}))
    assert waveform.peaks(f)["duration"] == pytest.approx(1, abs=0.1)
    write_render(f, [tone(2)])
    assert waveform.peaks(f)["duration"] == pytest.approx(2, abs=0.1)
    kept.write_text("{not json")
    assert waveform.peaks(f)["duration"] == pytest.approx(2, abs=0.1)


def test_http_waveform(editor, tmp_path):  # noqa: F811
    editor.out_dir = tmp_path / "out"
    editor.out_dir.mkdir()
    write_render(editor.out_dir / "ep-v1.mp3", [tone(1), np.zeros(audio.SR * 3, np.float32), tone(1)])
    (editor.out_dir / "ep-v2.mp3").write_text("not audio")
    srv = server(editor, 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        w = json.load(urllib.request.urlopen(base + "/api/waveform/ep-v1.mp3"))
        assert len(w["silences"]) == 1 and w["step"] == waveform.STEP
        assert (editor.out_dir / "ep-v1.peaks.json").exists()
        assert [r["name"] for r in json.load(urllib.request.urlopen(base + "/api/renders"))] == ["ep-v2.mp3", "ep-v1.mp3"]
        for name, code in (("ep-v2.mp3", 400), ("nope.mp3", 404), ("ep-v1.peaks.json", 404)):
            with pytest.raises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(base + f"/api/waveform/{name}")
            assert e.value.code == code
    finally:
        srv.shutdown()


def test_reduced_peaks_keep_extrema_and_bound_pair_count():
    data = {"step": .05, "min": [0, -.9, -.1, 0, -.7], "max": [.3, .2, .9, .2, .7]}
    small = waveform.reduced(data, 2)
    assert small["step"] == pytest.approx(.15)
    assert small["min"] == [-.9, -.7] and small["max"] == [.9, .7]


def test_cancelled_waveform_does_not_publish_cache(tmp_path, monkeypatch):
    f = tmp_path / "ep-v1.wav"
    write_render(f, [tone(1)])
    cancelled = False

    def blocks(*_):
        nonlocal cancelled
        yield np.zeros(400, np.float32)
        cancelled = True
        jobs.checkpoint()

    monkeypatch.setattr(audio, "mono_blocks", blocks)
    with pytest.raises(jobs.Cancelled), jobs.cancellable(lambda: cancelled):
        waveform.peaks(f)
    assert not waveform.peaks_file(f).exists()
    assert f.exists()
