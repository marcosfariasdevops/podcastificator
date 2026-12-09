"""Renders never overwrite each other, and each keeps the edit.md it was made from."""

import os

from podcastificator.config import BUNDLED_FORMATS, load_format
from podcastificator.episode import Episode, cut_list, read_score, renders, score_file


def episode(tmp_path):
    root = tmp_path / "bdc-01"
    root.mkdir()
    return Episode(root, {}, load_format(BUNDLED_FORMATS / "bom-dia-cuite.yaml"))


def test_next_output_counts_up_past_every_version_in_any_format(tmp_path):
    ep = episode(tmp_path)
    fmt = ep.fmt.output.format
    assert ep.next_output() == ep.out / f"bdc-01-v1.{fmt}"
    ep.out.mkdir()
    for name in ("bdc-01.mp3", "bdc-01-v1.mp3", "bdc-01-v1.edit.md", "bdc-01-v3.wav", "other-v9.mp3"):
        (ep.out / name).write_text("x")
    assert ep.next_output() == ep.out / f"bdc-01-v4.{fmt}"


def test_renders_lists_audio_newest_first_and_finds_its_cut_list(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    for k, name in enumerate(("a-v1.mp3", "a-v1.edit.md", "a.mp3", "a-v2.m4a", "notes.txt")):
        (out / name).write_text("x")
        os.utime(out / name, (k, k))
    assert [f.name for f in renders(out)] == ["a-v2.m4a", "a.mp3", "a-v1.mp3"]
    assert cut_list(out / "a-v1.mp3") == out / "a-v1.edit.md"
    assert renders(tmp_path / "missing") == []


def test_a_score_lives_beside_its_render(tmp_path):
    r = tmp_path / "a-v1.mp3"
    assert score_file(r) == tmp_path / "a-v1.score.json" and read_score(r) is None
    score_file(r).write_text("{not json")
    assert read_score(r) is None
    score_file(r).write_text('{"overall": 81, "grade": "good"}')
    assert read_score(r)["overall"] == 81
