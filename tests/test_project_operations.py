from io import BytesIO

import pytest

from podcastificator import clipops, config, projects
from podcastificator.editdoc import Selection
from podcastificator.episode import Episode
from test_prepared import FakeTranscriber, tone


def test_create_import_and_automatic_rename(tmp_path):
    ep = projects.create(tmp_path, "São Paulo", "solo", "2026-12-01")
    assert ep.root.name == "sao-paulo-01-12-2026"
    assert projects.create(tmp_path, ep.title, "solo", "2026-12-01").root.name == ep.root.name + "-2"
    with pytest.raises(ValueError):
        projects.create(tmp_path, "Invalid", "../solo")
    tone(tmp_path / "recording.wav")
    data = (tmp_path / "recording.wav").read_bytes()
    assert projects.stage_audio(ep, "../recording.wav", BytesIO(data), len(data)) == "recording.wav"
    projects.import_staged(ep)
    assert (ep.raw / "001_Host.wav").read_bytes() == data
    assert Episode.open(ep.root).auto_order.by_id()["001"].original == "recording.wav"
    assert not (ep.root / ".upload").exists()


def test_incomplete_upload_and_symlinks(tmp_path):
    ep = projects.create(tmp_path, "Demo", "solo")
    with pytest.raises(ValueError):
        projects.stage_audio(ep, "clip.wav", BytesIO(b"x"), 2)
    folder = ep.root / ".upload"
    assert not list(folder.iterdir())
    folder.rmdir()
    folder.symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError):
        projects.stage_audio(ep, "clip.wav", BytesIO(b"x"), 1)
    assert not (tmp_path / "clip.wav").exists()


def test_split_preserves_edits_and_rejects_incomplete_order(tmp_path, prepared_guest):
    ep = Episode.open(prepared_guest(tmp_path))
    plan, can_fill = clipops.plan_split(ep, "002", at=[5.0], fill=False)
    assert can_fill
    sel = Selection(["001", "002"], set(), {})
    with pytest.raises(ValueError):
        clipops.apply_split(ep, plan, sel)
    assert plan.source.src.exists()
    sel = Selection(["003", "001", "002", "005", "007"], {"002"}, {"001": {0}}, {"003": {0: "Olá"}})
    updated, _, _ = clipops.apply_split(ep, plan, sel, transcriber=FakeTranscriber())
    assert updated.order == ["003", "001", "002.1", "002.2", "005", "007"]
    assert updated.dropped == {"002.1", "002.2"}
    assert updated.cut["001"] == {0}
    assert updated.text == sel.text


def test_invalid_format_leaves_no_reserved_name(tmp_path):
    (config.formats_dir() / "bad.yaml").write_text("unexpected: true")
    with pytest.raises(ValueError):
        projects.create(tmp_path, "Demo", "bad", "2026-11-01")
    assert not (tmp_path / "demo-01-11-2026").exists()


def test_conflicting_audio_does_not_replace_a_clip(tmp_path):
    ep = projects.create(tmp_path, "Demo", "solo")
    first = ep.raw / "001_Host.wav"
    tone(first, 200)
    original = first.read_bytes()
    tone(tmp_path / "other.wav", 900)
    data = (tmp_path / "other.wav").read_bytes()
    projects.stage_audio(ep, first.name, BytesIO(data), len(data))
    with pytest.raises(FileExistsError):
        projects.import_staged(ep)
    assert first.read_bytes() == original
    assert not (ep.root / ".upload").exists()
