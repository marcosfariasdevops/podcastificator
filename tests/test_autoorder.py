from datetime import datetime, timezone
from pathlib import Path

import yaml

from podcastificator import audio  # noqa: F401  (puts the bundled ffmpeg on PATH)
from podcastificator.audio import Probe
from podcastificator.autoorder import AutoOrder, plan
from podcastificator.config import BUNDLED_FORMATS, load_format

FMT = load_format(BUNDLED_FORMATS / "bom-dia-cuite.yaml")
IPHONE = ("aac", "Core Media Audio")


def t(s):
    return datetime.fromisoformat(s).replace(tzinfo=timezone.utc)


def make(tmp_path, spec):
    """spec: name -> Probe | None. Returns (files, probe)."""
    files = []
    for n in spec:
        f = tmp_path / n
        f.touch()
        files.append(f)
    return files, lambda f: spec[f.name] or Probe(None, None, None)


def host(ts):
    return Probe(*IPHONE, t(ts))


def names(a):
    return [p.original for p in a.placements]


def test_whatsapp_counter_orders_by_date_then_counter(tmp_path):
    spec = {n: Probe("opus", None, None) for n in
            ("PTT-20261106-WA0010.opus", "PTT-20261106-WA0002.opus", "PTT-20261105-WA0099.opus")}
    files, pr = make(tmp_path, spec)
    a = plan(files, FMT, pr)
    assert names(a) == ["PTT-20261105-WA0099.opus", "PTT-20261106-WA0002.opus", "PTT-20261106-WA0010.opus"]
    assert a.placements[0].clue == "WhatsApp 2026-11-05 #99" and not a.uncertain


def test_creation_time_orders_files(tmp_path):
    files, pr = make(tmp_path, {"a.m4a": host("2026-11-06T09:12:09"), "b.m4a": host("2026-11-06T09:12:03"),
                                "c.m4a": host("2026-11-06T09:12:05")})
    a = plan(files, FMT, pr)
    assert names(a) == ["b.m4a", "c.m4a", "a.m4a"]
    assert a.placements[0].clue == "creation_time 2026-11-06 09:12:03"
    assert a.orders["timestamp"] == ["001", "002", "003"] and a.orders["received"] == ["003", "001", "002"]


def test_mixed_clues_on_one_date_warn_and_are_uncertain(tmp_path):
    files, pr = make(tmp_path, {"PTT-20261106-WA0001.opus": Probe("opus", None, None),
                                "x.m4a": host("2026-11-06T09:00:00")})
    a = plan(files, FMT, pr)
    assert a.uncertain and names(a)[0] == "PTT-20261106-WA0001.opus"
    assert "mixed WhatsApp and creation_time clues on 2026-11-06: WhatsApp files placed first" in a.warnings


def test_numbered_files_keep_their_number_and_others_fill_free_numbers(tmp_path):
    files, pr = make(tmp_path, {"001_Host.m4a": None, "004_Guest.mp3": None,
                                "p.m4a": host("2026-11-06T09:00:02"), "q.m4a": host("2026-11-06T09:00:01")})
    a = plan(files, FMT, pr)
    assert [(p.clip_id, p.original, p.method) for p in a.placements] == [
        ("001", "001_Host.m4a", "numbered"), ("002", "q.m4a", "timestamp"),
        ("003", "p.m4a", "timestamp"), ("004", "004_Guest.mp3", "numbered")]


def test_speaker_rules_pick_host_for_aac_core_media_else_guest(tmp_path):
    files, pr = make(tmp_path, {"a.m4a": host("2026-11-06T09:00:00"),
                                "b.mp3": Probe("mp3", None, t("2026-11-06T09:00:05"))})
    assert [p.speaker for p in plan(files, FMT, pr).placements] == ["Host", "Guest"]


def guest(ts):
    return Probe("mp3", None, t(ts))


def test_separate_sessions_are_interleaved_and_uncertain(tmp_path):
    spec = {f"h{i}.m4a": host(f"2026-11-06T09:0{i}:00") for i in range(3)}
    spec |= {f"g{i}.mp3": guest(f"2026-11-05T20:0{i}:00") for i in range(2)}   # the guest recorded the day before
    files, pr = make(tmp_path, spec)
    a = plan(files, FMT, pr)
    assert names(a) == ["h0.m4a", "g0.mp3", "h1.m4a", "g1.mp3", "h2.m4a"]
    assert a.uncertain and all(p.guess and p.method == "alternation" for p in a.placements)
    assert a.sequenced() == {"001", "002", "003", "004", "005"}
    assert a.orders["timestamp"] == ["002", "004", "001", "003", "005"]   # still offered under Sorting
    assert sum("separate sessions" in w for w in a.warnings) == 1 and not any("placed by" in w for w in a.warnings)


def test_separate_sessions_with_as_many_files_start_with_the_formats_first_speaker(tmp_path):
    files, pr = make(tmp_path, {"g0.mp3": guest("2026-11-06T08:00:00"), "g1.mp3": guest("2026-11-06T08:01:00"),
                                "h0.m4a": host("2026-11-06T09:00:00"), "h1.m4a": host("2026-11-06T09:01:00")})
    assert names(plan(files, FMT, pr)) == ["h0.m4a", "g0.mp3", "h1.m4a", "g1.mp3"]


def test_separate_sessions_with_mixed_clues_give_one_warning(tmp_path):
    whatsapp = Probe("opus", None, None)
    files, pr = make(tmp_path, {"PTT-20261106-WA0001.opus": whatsapp, "PTT-20261106-WA0002.opus": whatsapp,
                                "h0.m4a": host("2026-11-06T09:00:00"), "h1.m4a": host("2026-11-06T09:01:00")})
    a = plan(files, FMT, pr)
    assert names(a) == ["h0.m4a", "PTT-20261106-WA0001.opus", "h1.m4a", "PTT-20261106-WA0002.opus"]
    assert any("separate sessions" in w for w in a.warnings) and not any("mixed" in w for w in a.warnings)


def test_separate_sessions_fill_the_numbers_left_free(tmp_path):
    files, pr = make(tmp_path, {"002_Host.m4a": None,
                                "g0.mp3": guest("2026-11-06T08:00:00"), "g1.mp3": guest("2026-11-06T08:01:00"),
                                "h0.m4a": host("2026-11-06T09:00:00"), "h1.m4a": host("2026-11-06T09:01:00")})
    a = plan(files, FMT, pr)
    assert names(a) == ["h0.m4a", "002_Host.m4a", "g0.mp3", "h1.m4a", "g1.mp3"]
    assert a.orders["timestamp"] == ["003", "002", "005", "001", "004"] and "002" not in a.sequenced()


def test_a_live_exchange_keeps_the_time_order(tmp_path):
    turns = [host, guest, host, host, guest, guest, host, guest]   # two in a row now and then
    files, pr = make(tmp_path, {f"{'x' if who is host else 'a'}{i}.mp3": who(f"2026-11-06T09:0{i}:00")
                                for i, who in enumerate(turns)})
    a = plan(files, FMT, pr)
    assert [n[1] for n in names(a)] == list("01234567")
    assert not a.uncertain and all(p.method == "timestamp" for p in a.placements) and not a.warnings


def test_one_speaker_in_a_format_with_two_warns(tmp_path):
    files, pr = make(tmp_path, {"a.m4a": host("2026-11-06T09:00:00"), "b.m4a": host("2026-11-06T09:01:00")})
    assert any("every file was taken for Host" in w for w in plan(files, FMT, pr).warnings)
    solo = load_format(BUNDLED_FORMATS / "solo.yaml")
    assert not plan(files, solo, pr).warnings
    assert not plan(files[:1], FMT, pr).warnings   # one file says nothing


def test_no_matching_rule_gives_unknown_and_a_warning(tmp_path):
    fmt_file = tmp_path / "show.yaml"
    fmt_file.write_text("speaker_rules: []\n")
    files, pr = make(tmp_path, {"a.mp3": Probe("mp3", "H", t("2026-11-06T09:00:00"))})
    a = plan(files, load_format(fmt_file), pr)
    assert a.placements[0].speaker == "Unknown" and a.placements[0].guess
    assert ("a.mp3: no speaker_rules entry matches (codec mp3, handler H); "
            "named 001_Unknown, rename it before prepare") in a.warnings


def test_alternation_places_a_clueless_file_between_anchors(tmp_path):
    files, pr = make(tmp_path, {"h1.m4a": host("2026-11-06T09:00:01"), "h2.m4a": host("2026-11-06T09:00:02"),
                                "guest.mp3": Probe("mp3", None, None)})
    a = plan(files, FMT, pr)
    assert names(a) == ["h1.m4a", "guest.mp3", "h2.m4a"]
    assert not a.uncertain and a.orders["alternation"] == ["001", "002", "003"]
    assert a.placements[1].method == "alternation" and "timestamp" in a.unavailable


def test_several_clueless_files_of_one_speaker_make_the_order_uncertain(tmp_path):
    spec = {}
    for i in range(6):
        spec[f"h{i}.m4a"] = host(f"2026-11-06T09:00:0{i}")
    for i in range(5):
        spec[f"g{i}.mp3"] = Probe("mp3", None, None)
    files, pr = make(tmp_path, spec)
    a = plan(files, FMT, pr)
    assert a.uncertain
    assert [p.speaker for p in a.placements] == ["Host", "Guest"] * 5 + ["Host"]
    assert a.unavailable["heuristic"] == "runs in prepare"


def test_speakers_that_cannot_alternate_fall_back_to_received_order(tmp_path):
    files, pr = make(tmp_path, {"g1.mp3": None, "g2.mp3": None, "g3.mp3": None,
                                "h.m4a": Probe(*IPHONE, None)})
    a = plan(files, FMT, pr)
    assert a.uncertain and all(p.method == "received" for p in a.placements)
    assert names(a) == ["g1.mp3", "g2.mp3", "g3.mp3", "h.m4a"]
    assert "cannot alternate" in a.unavailable["alternation"]


def test_every_guess_prints_a_check_it_warning(tmp_path):
    files, pr = make(tmp_path, {"h1.m4a": host("2026-11-06T09:00:01"), "h2.m4a": host("2026-11-06T09:00:02"),
                                "guest-a.mp3": Probe("mp3", None, None)})
    a = plan(files, FMT, pr)
    assert "002_Guest.mp3 ← guest-a.mp3 (placed by alternation, check it)" in a.warnings


def test_auto_order_round_trips_through_yaml(tmp_path):
    files, pr = make(tmp_path, {"h1.m4a": host("2026-11-06T09:00:01"), "h2.m4a": host("2026-11-06T09:00:02"),
                                "g.mp3": Probe("mp3", None, None), "g2.mp3": Probe("mp3", None, None)})
    a = plan(files, FMT, pr)
    assert AutoOrder.from_yaml(yaml.safe_load(yaml.safe_dump(a.to_yaml()))) == a
    assert AutoOrder.from_yaml({"clips": {}}).orders == {}


def test_probe_reads_codec_handler_and_creation_time(tmp_path):
    m4a, wav = tmp_path / "x.m4a", tmp_path / "x.wav"
    src = ["-f", "lavfi", "-i", "sine=duration=0.2"]
    audio.run(["-y", *src, "-c:a", "aac", "-metadata", "creation_time=2026-11-06T09:12:03Z",
               "-metadata:s:a:0", "handler_name=Core Media Audio", str(m4a)])
    audio.run(["-y", *src, "-map_metadata", "-1", str(wav)])
    p = audio.probe(m4a)
    assert p.codec == "aac" and "Core Media" in p.handler and p.creation_time == t("2026-11-06T09:12:03")
    assert audio.probe(wav).creation_time is None
    assert audio.probe(tmp_path / "missing.m4a") == Probe(None, None, None)
