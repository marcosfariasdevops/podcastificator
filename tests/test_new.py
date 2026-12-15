import shutil
import subprocess
import zlib

import pytest
import yaml
from typer.testing import CliRunner

from podcastificator import audio  # noqa: F401  (puts the bundled ffmpeg on PATH)
from podcastificator import cli
from podcastificator.clips import discover
from podcastificator.config import BUNDLED_FORMATS, load_format
from podcastificator.episode import Episode

BDC = str(BUNDLED_FORMATS / "bom-dia-cuite.yaml")


def ffmpeg(path, *meta, freq=None):
    """A 0.2 s tone, its pitch taken from the name unless given, so files of different names hold different audio
    (duplicates compares the decoded audio, not only the bytes)."""
    codec = {"m4a": "aac", "mp3": "libmp3lame", "wav": "pcm_s16le"}[path.suffix[1:]]
    freq = freq or 200 + zlib.crc32(path.name.encode()) % 3000
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=frequency={freq}:sample_rate=16000", "-t", "0.2",
           "-c:a", codec, *meta, "-metadata", f"title={path.stem}", str(path)]
    subprocess.run(cmd, check=True)


def m4a(path, ts):
    ffmpeg(path, "-metadata", f"creation_time={ts}", "-metadata:s:a:0", "handler_name=Core Media Audio")


def mp3(path, freq=None):
    ffmpeg(path, "-map_metadata", "-1", freq=freq)


def test_new_renames_copies_by_creation_time_and_alternation(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    m4a(src / "c.m4a", "2026-11-06T09:00:01Z")   # name order differs from time order
    m4a(src / "a.m4a", "2026-11-06T09:00:03Z")
    m4a(src / "b.m4a", "2026-11-06T09:00:02Z")
    mp3(src / "x.mp3")
    mp3(src / "y.mp3")
    ep = Episode.create(tmp_path / "ep", BDC, [src], None)
    raw = sorted(f.name for f in (tmp_path / "ep" / "raw").iterdir())
    assert raw == ["001_Host.m4a", "002_Guest.mp3", "003_Host.m4a", "004_Guest.mp3", "005_Host.m4a"]
    meta = yaml.safe_load((tmp_path / "ep" / "episode.yaml").read_text())
    assert meta["auto_order"]["uncertain"] is True
    assert meta["auto_order"]["clips"]["002"]["original"] == "x.mp3"
    assert [meta["auto_order"]["clips"][i]["original"] for i in ("001", "003", "005")] == ["c.m4a", "b.m4a", "a.m4a"]
    assert ep.auto is not None


def test_new_dry_run_prints_the_order_and_creates_nothing(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    m4a(src / "a.m4a", "2026-11-06T09:00:01Z")
    mp3(src / "x.mp3")
    mp3(src / "y.mp3")
    m4a(src / "b.m4a", "2026-11-06T09:00:02Z")
    ep = tmp_path / "ep"
    r = CliRunner().invoke(cli.app, ["new", str(ep), str(src), "-f", BDC, "--dry-run"])
    assert r.exit_code == 0, r.output
    assert "placed by alternation, check it" in r.output
    assert not ep.exists()


def test_numbered_sources_are_copied_unchanged_without_auto_order(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    ffmpeg(src / "001_Host.wav")
    ffmpeg(src / "002_Guest.wav")
    Episode.create(tmp_path / "ep", BDC, [src], None)
    assert sorted(f.name for f in (tmp_path / "ep" / "raw").iterdir()) == ["001_Host.wav", "002_Guest.wav"]
    assert "auto_order" not in yaml.safe_load((tmp_path / "ep" / "episode.yaml").read_text())


def test_numbered_files_win_over_clues(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    m4a(src / "003_Host.m4a", "2026-11-06T09:00:01Z")
    m4a(src / "other.m4a", "2026-11-06T09:00:02Z")
    Episode.create(tmp_path / "ep", BDC, [src], None)
    assert sorted(f.name for f in (tmp_path / "ep" / "raw").iterdir()) == ["001_Host.m4a", "003_Host.m4a"]


def test_prepare_refuses_unknown_speakers(tmp_path):
    fmt = tmp_path / "f.yaml"
    d = yaml.safe_load(open(BDC))
    d["speaker_rules"] = []
    fmt.write_text(yaml.safe_dump(d, allow_unicode=True))
    src = tmp_path / "src"
    src.mkdir()
    mp3(src / "x.mp3")
    ep = Episode.create(tmp_path / "ep", str(fmt), [src], None)

    class Boom:
        def __getattr__(self, name):
            raise AssertionError("audio work ran")

    with pytest.raises(ValueError, match="speaker unknown"):
        ep.prepare(transcriber=Boom())


def test_auto_order_property_reads_episode_yaml(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    m4a(src / "a.m4a", "2026-11-06T09:00:01Z")
    mp3(src / "x.mp3")
    Episode.create(tmp_path / "ep", BDC, [src], None)
    ep = Episode.open(tmp_path / "ep")
    assert [p.original for p in ep.auto_order.placements] == ["a.m4a", "x.mp3"]
    ffmpeg(src / "001_Host.wav")
    ffmpeg(src / "002_Guest.wav")
    Episode.create(tmp_path / "ep2", BDC, [src / "001_Host.wav", src / "002_Guest.wav"], None)
    assert Episode.open(tmp_path / "ep2").auto_order is None


def test_new_refuses_a_folder_that_is_already_an_episode(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    mp3(src / "001_Host.mp3")
    Episode.create(tmp_path / "ep", BDC, [src], None)
    meta = tmp_path / "ep" / "episode.yaml"
    meta.write_text(meta.read_text().replace("vocabulary: ''", "vocabulary: Zé"))
    mp3(src / "late.mp3")
    with pytest.raises(FileExistsError, match="already an episode"):
        Episode.create(tmp_path / "ep", BDC, [src / "late.mp3"], None)
    assert "Zé" in meta.read_text() and not (tmp_path / "ep" / "raw" / "001_Guest.mp3").exists()


def test_cli_prints_expected_errors_as_one_line(tmp_path, monkeypatch, capsys):
    src = tmp_path / "src"
    src.mkdir()
    mp3(src / "001_Host.mp3")
    Episode.create(tmp_path / "ep", BDC, [src], None)
    monkeypatch.setattr("sys.argv", ["podcastificator", "new", str(tmp_path / "ep"), str(src), "-f", BDC])
    with pytest.raises(SystemExit) as e:
        cli.main()
    assert e.value.code == 1 and "already an episode" in capsys.readouterr().out


def test_new_skips_a_byte_identical_source(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    m4a(src / "a.m4a", "2026-11-06T09:00:01Z")
    mp3(src / "guest.mp3")
    shutil.copy(src / "guest.mp3", src / "guest (1).mp3")
    r = CliRunner().invoke(cli.app, ["new", str(tmp_path / "ep"), str(src), "-f", BDC])
    assert r.exit_code == 0, r.output
    assert "skipped guest (1).mp3: same file as guest.mp3" in r.output
    assert len(list((tmp_path / "ep" / "raw").iterdir())) == 2


def test_new_dry_run_reports_a_skipped_repeat_and_writes_nothing(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    mp3(src / "guest.mp3")
    shutil.copy(src / "guest.mp3", src / "guest (1).mp3")
    r = CliRunner().invoke(cli.app, ["new", str(tmp_path / "ep"), str(src), "-f", BDC, "--dry-run"])
    assert r.exit_code == 0, r.output
    assert "skipped guest (1).mp3: same file as guest.mp3" in r.output
    assert not (tmp_path / "ep").exists()


def test_discover_warns_when_raw_holds_the_same_file_twice(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    mp3(raw / "004_Guest.mp3")
    shutil.copy(raw / "004_Guest.mp3", raw / "006_Guest.mp3")
    clips, warnings = discover(raw, load_format(BDC))
    assert [c.id for c in clips] == ["004", "006"]
    assert "006_Guest.mp3 is the same file as 004_Guest.mp3; delete one" in warnings


def test_discover_warns_when_raw_holds_the_same_audio_in_bytes_that_differ(tmp_path):
    """A voice message sent twice can come back re-muxed: same stream, a few container bytes changed."""
    raw = tmp_path / "raw"
    raw.mkdir()
    mp3(raw / "004_Guest.mp3")
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(raw / "004_Guest.mp3"), "-c", "copy", "-metadata",
                    "comment=sent again", str(raw / "006_Guest.mp3")], check=True)
    assert (raw / "004_Guest.mp3").read_bytes() != (raw / "006_Guest.mp3").read_bytes()
    mp3(raw / "008_Guest.mp3", freq=660)
    clips, warnings = discover(raw, load_format(BDC))
    assert "006_Guest.mp3 is the same file as 004_Guest.mp3; delete one" in warnings
    assert not any("008_Guest.mp3" in w for w in warnings)


def test_add_audio_keeps_numbered_clips_and_gives_new_files_the_next_numbers(tmp_path):
    src, more = tmp_path / "src", tmp_path / "more"
    src.mkdir()
    more.mkdir()
    m4a(src / "a.m4a", "2026-11-06T09:00:01Z")
    mp3(src / "x.mp3")
    Episode.create(tmp_path / "ep", BDC, [src], None)
    m4a(more / "b.m4a", "2026-11-06T09:00:05Z")
    shutil.copy(src / "x.mp3", more / "x again.mp3")
    ep = Episode.open(tmp_path / "ep")
    auto = ep.add_audio([more])
    assert sorted(f.name for f in ep.raw.iterdir()) == ["001_Host.m4a", "002_Guest.mp3", "003_Host.m4a"]
    assert "skipped x again.mp3: same file as 002_Guest.mp3" in auto.warnings
    assert [p.original for p in Episode.open(tmp_path / "ep").auto_order.placements] == ["a.m4a", "x.mp3", "b.m4a"]


def test_add_audio_to_an_empty_project(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    ep = Episode.create(tmp_path / "ep", BDC, [], "Empty")
    assert Episode.open(tmp_path / "ep").title == "Empty" and ep.clips()[0] == []
    mp3(src / "001_Host.mp3")
    ep.add_audio([src / "001_Host.mp3"])
    assert [c.id for c in ep.clips()[0]] == ["001"]
