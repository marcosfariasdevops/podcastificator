"""Checks and score in the page: no English left in pt-BR, from a new or an older score.json, and repeated findings
about the recordings show and count as one (#121)."""
import json
import re
import shutil
import subprocess

import pytest

from podcastificator import check, i18n, score, webui

BAD = score.Measured(loudness=-19.5, target=-16, true_peak_over=1.5, lra=12.5, clip_spread=2.5, worst_snr=20,
                     dead_air=3.5, splices=4, hard_cuts=2, fillers=7, minutes=2, over=0.1)
GOOD = score.Measured(loudness=-16, target=-16, true_peak_over=-1, lra=5, clip_spread=0, worst_snr=50,
                      dead_air=0, splices=0, hard_cuts=0, fillers=0, minutes=2, over=0.0)


@pytest.mark.parametrize("measured", [BAD, GOOD])
def test_a_score_is_worded_and_the_stored_one_stays_english(measured):
    stored = json.loads(json.dumps(score.rate(measured)))   # what score.json holds, from this version or an older one
    before = json.dumps(stored)
    en, pt = i18n.localize(stored, "en"), i18n.localize(stored, "pt-BR")
    assert en == stored and json.dumps(stored) == before
    assert pt["grade"] == i18n.t(f"score.grade.{stored['grade']}", "pt-BR") != stored["grade"]
    assert [m["score"] for m in pt["metrics"]] == [m["score"] for m in stored["metrics"]]
    for a, b in zip(stored["metrics"], pt["metrics"]):
        assert b["label"] != a["label"]
        assert b["shown"] != a["shown"] or a["key"] == "dead_air"   # "3,5 s" reads the same but for the comma


def test_a_score_shows_portuguese_values():
    shown = {m["key"]: m["shown"] for m in i18n.localize(score.rate(BAD), "pt-BR")["metrics"]}
    assert shown["loudness"] == "-19,5 LUFS (3,5 LU de diferença)" and shown["dead_air"] == "3,5 s"
    assert shown["hard_cuts"] == "2 de 4 cortes em cima da fala" and shown["fillers"] == "7 mantidos (3,5/min)"


def test_a_metric_or_grade_this_version_does_not_know_is_left_as_it_is():
    s = {"grade": "stellar", "metrics": [{"key": "vibe", "label": "Vibe", "shown": "high"}]}
    assert i18n.localize(s, "pt-BR") == s


def test_the_times_left_out_are_worded_live_and_from_an_older_score():
    times = check._times([1, 2, 3, 4, 5])
    live = i18n.Note("note.raw_clips", label="001_Host", times=times)
    assert "0:03.0 (+2 more)." in live   # the English of the command line and score.json does not change
    for note in (live, i18n.recognize(str(live))):
        assert "0:03.0 (+2 mais)." in note.message("pt-BR")
    assert check._times([1]) == "0:01.0"


def test_a_stale_render_says_why_in_portuguese():
    note = i18n.Note("warn.render_stale", name="a.mp3", detail=i18n.Invalid("warn.clip_twice", id="001"))
    assert i18n.t("warn.clip_twice", "pt-BR", id="001") in note.message("pt-BR")


def test_the_page_groups_repeated_findings_about_the_recordings(tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    page = webui.PAGE.read_text(encoding="utf-8")
    script = re.search(r"^const RECORDING = .*?(?=^// a group opens)", page, re.S | re.M)[0] + """
const tn = () => '';
const codes = ['note.raw_clips', 'note.hard_cuts.one', 'note.raw_clips', 'note.clip_noisy', 'note.raw_clips', null];
console.log(JSON.stringify(grouped(['a', 'b', 'c', 'd', 'e', 'f'], codes)));
"""
    (tmp_path / "g.js").write_text(script)
    out = json.loads(subprocess.run([node, str(tmp_path / "g.js")], capture_output=True, text=True, check=True).stdout)
    assert [g["notes"] for g in out] == [["b"], ["f"], ["a", "c", "e"], ["d"]]   # fixable first; clipping is one item
