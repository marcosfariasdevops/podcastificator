"""Protocol contract for native render inspection, independent of the transcript editor."""

import json
from pathlib import Path

import numpy as np
import pytest
from typer.testing import CliRunner

from podcastificator import audio, cli, waveform
from podcastificator.episode import score_file
from test_cli_edit import invoke
from test_prepared import FakeTranscriber
from test_waveform import tone


def test_inspect_saved_export(tmp_path):
    ep = Path(invoke("project", "create", "Test", "-f", "solo", "--root", tmp_path)["path"])
    out = ep / "out"
    out.mkdir(exist_ok=True)
    path = out / "demo-v1.wav"
    audio.save_wav(np.concatenate([tone(1), np.zeros(audio.SR * 3, np.float32), tone(1)]), path)
    args = ("project", "inspect-render", ep, path.name, "--max-points", "64")
    result = invoke(*args)
    assert result["url"] == path.as_uri() and result["kind"] == "render"
    assert result["scoreStatus"] == "missing" and result["findings"] == []
    data = result["waveform"]
    assert data["duration"] == pytest.approx(5, abs=.1)
    assert len(data["min"]) == len(data["max"]) <= 64
    assert min(data["min"]) < -.4 and max(data["max"]) > .4
    assert data["silences"][0] == pytest.approx([1, 4], abs=.15)

    score = {"overall": 90, "render_source": waveform.source_stamp(path),
             "findings": [{"kind": "dead_air", "start": 1, "end": 4}]}
    score_file(path).write_text(json.dumps(score))
    result = invoke(*args)
    assert result["scoreStatus"] == "current" and result["findings"] == score["findings"]
    assert result["score"]["overall"] == 90
    for bad_start in ("broken", 10 ** 400, float("nan"), True):
        score["findings"][0]["start"] = bad_start
        score_file(path).write_text(json.dumps(score))
        result = invoke(*args)
        assert result["scoreStatus"] == "stale" and result["score"] is None and result["findings"] == []
    score["findings"][0]["start"] = 1
    for bad_overall in ({}, 10 ** 400, float("nan"), float("inf"), -1, 101, True):
        score["overall"] = bad_overall
        score_file(path).write_text(json.dumps(score))
        result = invoke(*args)
        assert result["scoreStatus"] == "stale" and result["score"] is None and result["findings"] == []
    score["overall"] = 90
    score_file(path).write_text(json.dumps(score))
    audio.save_wav(tone(2), path)
    result = invoke(*args)
    assert result["scoreStatus"] == "stale" and result["score"] is None and result["findings"] == []
    assert result["waveform"]["duration"] == pytest.approx(2, abs=.1)
    assert invoke("project", "inspect-render", ep, "../demo-v1.wav", exit_code=1)["error"]["code"] == "err.not_render"


def test_cancel_inspection(tmp_path):
    ep = Path(invoke("project", "create", "Test", "-f", "solo", "--root", tmp_path)["path"])
    out = ep / "out"
    out.mkdir(exist_ok=True)
    path = out / "demo-v1.wav"
    audio.save_wav(tone(1), path)
    marker = tmp_path / "cancel"
    marker.touch()
    r = CliRunner().invoke(cli.app, ["project", "inspect-render", str(ep), path.name, "--events",
                                   "--cancel-file", str(marker)])
    assert r.exit_code == 130, r.output
    records = [json.loads(line) for line in r.stdout.splitlines()]
    assert records[-1]["event"] == "cancelled" and records[-1]["task"] == "inspect-render"
    assert not waveform.peaks_file(path).exists()


def test_render_score_is_current(tmp_path, prepared_guest, monkeypatch):
    monkeypatch.setattr("podcastificator.episode.make_transcriber", lambda *_: FakeTranscriber())
    ep = prepared_guest(tmp_path)
    result = invoke("render", ep)
    inspected = invoke("project", "inspect-render", ep, Path(result["path"]).name)
    assert inspected["scoreStatus"] == "current"
    assert inspected["score"]["overall"] == result["score"]["overall"]
