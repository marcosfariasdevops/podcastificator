from pathlib import Path

import numpy as np
import pytest
import yaml
from typer.testing import CliRunner

from podcastificator import audio, cli
from podcastificator.clips import Clip
from podcastificator.config import BUNDLED_FORMATS
from podcastificator.episode import Episode
from podcastificator.split import cut_points, gaps, pauses, plan, publish, sub_ids

BDC = str(BUNDLED_FORMATS / "bom-dia-cuite.yaml")
SR = 16000


def clip(clip_id, speaker="Host"):
    return Clip(clip_id, speaker, Path(f"{clip_id}_{speaker}.wav"))


HOSTS = [clip("001"), clip("003"), clip("005"), clip("007")]
GUEST = clip("002", "Guest")


def tone_wav(path, freq):
    audio.save_wav(0.3 * np.sin(2 * np.pi * freq * np.arange(int(0.5 * SR)) / SR), path, SR)


def burst_wav(path):
    """Three 4.3 s bursts, each holding a 0.3 s gap (too short to be a pause), with 2 s of low noise between them."""
    rng = np.random.default_rng(1)

    def noise(sec):
        return rng.normal(0, 0.001, int(sec * SR))

    def tone(sec):
        return 0.5 * np.sin(2 * np.pi * 220 * np.arange(int(sec * SR)) / SR)

    burst = np.concatenate([tone(2), noise(0.3), tone(2)])
    x = np.concatenate([burst, noise(2), burst, noise(2), burst])
    audio.save_wav(x.astype(np.float32), path, SR)


def episode_with_guest(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    for n, freq in (("001", 300), ("003", 310), ("005", 320), ("007", 330)):
        tone_wav(src / f"{n}_Host.wav", freq)
    burst_wav(src / "002_Guest.wav")
    Episode.create(tmp_path / "ep", BDC, [src], None)
    return tmp_path / "ep"


def raw_names(ep):
    return sorted(f.name for f in (ep / "raw").iterdir() if f.is_file())


def test_split_publish_rolls_back_partial_move(tmp_path, monkeypatch):
    raw = tmp_path / "raw"
    raw.mkdir()
    source = raw / "002_Guest.wav"
    source.write_bytes(b"original")
    clip = Clip("002", "Guest", source)
    sp = plan(clip, [clip], 10.0, [], pieces=None, at=[5.0], fill=False)
    stage = raw / ".split-test"
    stage.mkdir()
    staged = [stage / sp.name(piece) for piece in sp.pieces]
    for i, path in enumerate(staged):
        path.write_bytes(bytes([i]))
    rename = Path.rename

    def fail_second(self, target):
        if self == staged[1]:
            raise OSError("simulated move failure")
        return rename(self, target)

    monkeypatch.setattr(Path, "rename", fail_second)
    with pytest.raises(OSError, match="simulated move failure"):
        publish(sp, raw, staged)
    assert source.read_bytes() == b"original"
    assert not (raw / "original" / source.name).exists()
    assert [p.read_bytes() for p in staged] == [b"\x00", b"\x01"]
    assert not any((raw / p.name).exists() for p in staged)


def test_gaps_reuse_the_source_number_and_overflow_past_the_highest():
    clips = [*HOSTS, GUEST]
    assert gaps(clips, GUEST, 3) == ["002", "004", "006"]
    assert gaps(clips, GUEST, 5) == ["002", "004", "006", "008", "009"]


def test_gaps_treat_a_sub_clip_as_its_top_number_taken():
    assert gaps([clip("001"), clip("003.1"), GUEST], GUEST, 2) == ["002", "004"]


def test_sub_ids_count_from_the_source_number():
    assert sub_ids(GUEST, 3) == ["002.1", "002.2", "002.3"]


def test_cut_points_take_the_longest_pauses_inside_the_clip():
    pauses_found = [(0.0, 3.0), (10.0, 10.5), (20.0, 22.0), (30.0, 30.9), (40.0, 40.2), (49.95, 50.0)]
    assert cut_points(pauses_found, 50.0, 3) == pytest.approx([21.0, 30.45])


def test_cut_points_say_how_many_pauses_were_found():
    with pytest.raises(ValueError, match=r"found 1 pauses.*--at"):
        cut_points([(10.0, 10.5)], 50.0, 3)


def test_plan_names_pieces_and_covers_the_source_in_order():
    sp = plan(GUEST, [*HOSTS, GUEST], 60.0, [], pieces=None, at=[10.0, 30.0], fill=True)
    assert [(p.clip_id, p.start, p.end) for p in sp.pieces] == [
        ("002", 0.0, 10.0), ("004", 10.0, 30.0), ("006", 30.0, 60.0)]
    assert [sp.name(p) for p in sp.pieces] == ["002_Guest.wav", "004_Guest.wav", "006_Guest.wav"]
    assert sp.fills_gaps


def test_plan_without_fill_numbers_the_pieces_as_sub_clips():
    sp = plan(GUEST, [*HOSTS, GUEST], 60.0, [(30.0, 31.0)], pieces=2, at=None, fill=False)
    assert [p.clip_id for p in sp.pieces] == ["002.1", "002.2"]
    assert sp.pieces[0].end == pytest.approx(30.5)


def test_cut_points_skip_a_long_pause_before_the_first_words():
    assert cut_points([(0.7, 5.4), (20.0, 22.0), (40.0, 41.0)], 60.0, 3) == [21.0, 40.5]


@pytest.mark.parametrize("kwargs, message", [
    (dict(pieces=None, at=None, fill=False), "--pieces"),
    (dict(pieces=None, at=[0.0], fill=False), "outside"),
    (dict(pieces=None, at=[70.0], fill=False), "outside"),
    (dict(pieces=None, at=[30.0, 10.0], fill=False), "increase"),
    (dict(pieces=1, at=None, fill=False), "two pieces"),
    (dict(pieces=3, at=[10.0], fill=False), "does not match"),
])
def test_plan_refuses_bad_input(kwargs, message):
    with pytest.raises(ValueError, match=message):
        plan(GUEST, [*HOSTS, GUEST], 60.0, [(30.0, 31.0)], **kwargs)


def test_pauses_find_the_gaps_between_bursts_and_not_the_short_gap(tmp_path):
    path = tmp_path / "guest.wav"
    burst_wav(path)
    found = pauses(path)
    assert len(found) == 2
    assert found[0] == pytest.approx((4.3, 6.3), abs=0.1)
    assert found[1] == pytest.approx((10.6, 12.6), abs=0.1)


def test_split_fill_names_pieces_to_the_gaps_and_keeps_the_original(tmp_path):
    ep = episode_with_guest(tmp_path)
    r = CliRunner().invoke(cli.app, ["split", str(ep), "002", "--fill"])
    assert r.exit_code == 0, r.output
    assert raw_names(ep) == ["001_Host.wav", "002_Guest.wav", "003_Host.wav", "004_Guest.wav",
                             "005_Host.wav", "006_Guest.wav", "007_Host.wav"]
    assert (ep / "raw" / "original" / "002_Guest.wav").exists()
    durations = [audio.duration(ep / "raw" / n) for n in ("002_Guest.wav", "004_Guest.wav", "006_Guest.wav")]
    # each cut sits in the middle of a 2 s pause, so a piece keeps its burst plus up to 1 s of silence per side
    assert durations == pytest.approx([5.3, 6.3, 5.3], abs=0.15)


def test_split_no_fill_numbers_pieces_as_sub_clips(tmp_path):
    ep = episode_with_guest(tmp_path)
    r = CliRunner().invoke(cli.app, ["split", str(ep), "002", "--no-fill", "--pieces", "3"])
    assert r.exit_code == 0, r.output
    assert raw_names(ep) == ["001_Host.wav", "002.1_Guest.wav", "002.2_Guest.wav", "002.3_Guest.wav",
                             "003_Host.wav", "005_Host.wav", "007_Host.wav"]
    assert (ep / "raw" / "original" / "002_Guest.wav").exists()


def test_split_asks_before_filling_gaps_and_prints_the_plan(tmp_path):
    ep = episode_with_guest(tmp_path)
    r = CliRunner().invoke(cli.app, ["split", str(ep), "002", "--dry-run"], input="\n")
    assert r.exit_code == 0, r.output
    assert "Name the pieces 002, 004, 006 to fill the gaps" in r.output
    assert "004_Guest.wav" in r.output
    assert "002_Guest.wav" in raw_names(ep)


def test_split_dry_run_writes_nothing(tmp_path):
    ep = episode_with_guest(tmp_path)
    r = CliRunner().invoke(cli.app, ["split", str(ep), "002", "--fill", "--dry-run"])
    assert r.exit_code == 0, r.output
    assert raw_names(ep) == ["001_Host.wav", "002_Guest.wav", "003_Host.wav", "005_Host.wav", "007_Host.wav"]


def test_split_refuses_when_a_target_exists_and_writes_nothing(tmp_path, monkeypatch, capsys):
    ep = episode_with_guest(tmp_path)
    tone_wav(ep / "raw" / "002.2_Guest.wav", 500)
    before = raw_names(ep)
    monkeypatch.setattr("sys.argv", ["podcastificator", "split", str(ep), "002", "--no-fill", "--pieces", "3"])
    with pytest.raises(SystemExit) as e:
        cli.main()
    assert e.value.code == 1 and "002.2_Guest.wav" in capsys.readouterr().out
    assert raw_names(ep) == before


def test_split_records_the_pieces_in_auto_order(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    for n, freq in (("001", 300), ("003", 310), ("005", 320), ("007", 330)):
        tone_wav(src / f"{n}_Host.wav", freq)
    burst_wav(src / "long.wav")
    ep = tmp_path / "ep"
    Episode.create(ep, BDC, [src], None)
    assert yaml.safe_load((ep / "episode.yaml").read_text())["auto_order"]["clips"]["002"]["original"] == "long.wav"

    r = CliRunner().invoke(cli.app, ["split", str(ep), "002", "--fill"])
    assert r.exit_code == 0, r.output
    clips = yaml.safe_load((ep / "episode.yaml").read_text())["auto_order"]["clips"]
    assert sorted(clips) == ["001", "002", "003", "004", "005", "006", "007"]
    assert clips["004"]["original"] == "long.wav"
    assert clips["004"]["method"] == "split" and clips["004"]["guess"] is True
    assert clips["004"]["clue"] == "0:05–0:11 of 002_Guest.wav"


def test_split_at_takes_m_ss_or_seconds(tmp_path):
    ep = episode_with_guest(tmp_path)
    r = CliRunner().invoke(cli.app, ["split", str(ep), "002", "--no-fill", "--at", "0:05.3", "--at", "11.6",
                                     "--dry-run"])
    assert r.exit_code == 0, r.output
    assert "002.1_Guest.wav" in r.output and "0:00–0:05" in r.output and "0:11–0:16" in r.output
    assert "002_Guest.wav" in raw_names(ep)


def test_split_answering_no_numbers_the_offered_pieces_as_sub_clips(tmp_path):
    ep = episode_with_guest(tmp_path)
    r = CliRunner().invoke(cli.app, ["split", str(ep), "002", "--dry-run"], input="n\n")
    assert r.exit_code == 0, r.output
    assert "(no: 002.1, 002.2, 002.3)" in r.output
    assert all(f"002.{k}_Guest.wav" in r.output for k in (1, 2, 3))


def test_check_after_a_split_still_runs_the_clip_checks(tmp_path, prepared_guest):
    from test_prepared import FakeTranscriber
    ep = Episode.open(prepared_guest(tmp_path))
    t = FakeTranscriber()
    ep.out.mkdir()
    render = ep.out / "ep-v1.wav"
    render.write_bytes((ep.raw / "001_Host.wav").read_bytes())
    render.with_suffix(".edit.md").write_text(ep.edit_md.read_text())
    assert CliRunner().invoke(cli.app, ["split", str(ep.root), "002", "--no-fill", "--pieces", "3"]).exit_code == 0
    ep.prepare(log=lambda m: None, transcriber=t, reset_edit=True)
    notes, sc = ep.check(transcriber=t)
    assert any("ep-v1.wav was made from other clips" in n for n in notes) and sc is None
