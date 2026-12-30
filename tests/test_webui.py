"""The web editor: a Selection round-trips through edit.md, saving is safe, and the HTTP API serves it."""

import json
import threading
import urllib.request
from pathlib import Path

import pytest

from podcastificator import aiprovider, contentorder, editdoc, i18n, settings, webui
from podcastificator.cutlist import Source, plan
from podcastificator.editdoc import Selection
from podcastificator.episode import Episode
from podcastificator.webui import Conflict, Editor, _handler, server

from test_editing import EDIT, clip, doc, heard


def clips3():
    return {"001": clip("001", "vou começar bom dia"), "002": clip("002", "três quatro"), "003": clip("003", "cinco seis")}


def words_of(c):
    return {cid: s.words for cid, s in c.items()}


def written(c, sel):
    return editdoc.write_selection("T", sel, {cid: ("Host", s.words) for cid, s in c.items()})


def test_selection_reads_strikes_deleted_sections_and_order():
    c = clips3()
    head, s1, s2, s3 = doc(c, {"001": {0, 1}}).split("\n## ")
    sel = editdoc.selection(head + "\n## " + s3 + "\n## " + s1, words_of(c))   # 003 first, 002 deleted
    assert sel.order == ["003", "001", "002"]
    assert sel.dropped == {"002"}
    assert sel.cut == {"001": {0, 1}, "002": set(), "003": set()}


def test_written_selection_plays_what_was_picked_without_notes():
    c = clips3()
    sel = Selection(["003", "001", "002"], {"002"}, {"001": {0, 1}, "002": set(), "003": {1}})
    md = written(c, sel)
    assert "~~vou começar~~" in md and "## 002" not in md
    cut = plan(md, c, EDIT)
    assert heard(cut, c) == [("003", "cinco"), ("001", "bom dia")]
    assert cut.notes == ()                                   # a dropped clip is not "missing from edit.md"
    assert editdoc.selection(md, words_of(c)) == sel


@pytest.fixture
def editor(tmp_path):
    c = clips3()
    (tmp_path / "edit.md").write_text(doc(c))
    return Editor(tmp_path / "edit.md", "T", {cid: "Host" for cid in c}, c, EDIT, max_duration=60)


def test_save_writes_edit_md_and_keeps_a_backup(editor):
    before = editor.edit_md.read_text()
    st = editor.state()
    sel = Selection(st["order"], {"003"}, {"001": {0}, "002": set(), "003": set()})
    editor.save(sel, st["version"])
    assert editor.edit_md.with_name("edit.md.bak").read_text() == before
    assert editdoc.selection(editor.edit_md.read_text(), words_of(editor.sources)) == sel


def test_save_refuses_when_edit_md_changed_meanwhile(editor):
    st = editor.state()
    editor.edit_md.write_text(editor.edit_md.read_text().replace("três", ""))   # edited in a text editor
    with pytest.raises(Conflict):
        editor.save(Selection(st["order"], set(), {}), st["version"])


def test_save_waits_for_a_running_split_then_refuses_its_stale_version(editor):
    st = editor.state()
    result = []

    def save():
        try:
            editor.save(Selection(st["order"], set(), {}), st["version"])
            result.append("saved")
        except Conflict:
            result.append("conflict")

    with editor._busy:                       # a split is running
        t = threading.Thread(target=save)
        t.start()
        t.join(0.2)
        assert t.is_alive()
        editor.edit_md.write_text(editor.edit_md.read_text() + "\n")   # the split writes edit.md as it ends
    t.join()
    assert result == ["conflict"]


def test_preview_reports_length_per_clip(editor):
    p = editor.preview(Selection(["001", "002", "003"], {"002"}, {"001": set(), "002": set(), "003": set()}))
    assert p["perClip"]["002"] == 0 and p["perClip"]["001"] > 0
    assert abs(p["duration"] - (p["perClip"]["001"] + p["perClip"]["003"] + EDIT.gap)) < 1e-9


def test_speed_to_fit_only_when_asked(editor):
    import dataclasses
    sel = Selection(["001", "002", "003"], set(), {"001": set(), "002": set(), "003": set()})
    natural = editor.preview(sel)["duration"]
    editor.max_duration, editor.edit = natural - 0.5, dataclasses.replace(EDIT, max_speedup=1.5)
    off = editor.preview(sel)
    assert off["duration"] == off["natural"] == natural and off["speeds"] == {}         # over, but not sped up
    assert any(n.startswith("OVER") for n in off["notes"]) and editor.state()["maxSpeedup"] == 1.5
    on = editor.preview(sel, speed=True)
    assert on["natural"] == natural and on["duration"] < natural and on["speeds"]
    assert not any(n.startswith("OVER") for n in on["notes"])


def test_renders_are_listed_and_only_they_are_served(editor, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / "ep-v1.mp3").write_bytes(b"ID3 not really audio")
    (out / "ep-v1.edit.md").write_text("# cuts")
    (out / "ep.mp3").write_bytes(b"old")
    (tmp_path / "secret.mp3").write_text("x")
    editor.out_dir = out
    listed = {r["name"]: r for r in editor.state()["renders"]}
    assert listed.keys() == {"ep-v1.mp3", "ep.mp3"}
    assert listed["ep-v1.mp3"]["cutList"] == "ep-v1.edit.md" and listed["ep.mp3"]["cutList"] is None
    assert listed["ep.mp3"]["duration"] is None                      # ffprobe can't read it; listed anyway
    assert editor.output_file("ep-v1.edit.md") == out / "ep-v1.edit.md"
    assert editor.output_file("../secret.mp3") is None and editor.output_file("ep.mp3.edit.md") is None


def test_http_api(editor, tmp_path):
    wav = tmp_path / "001.wav"
    wav.write_bytes(bytes(range(256)) * 4)
    old = editor.sources["001"]
    editor.sources["001"] = Source(wav, old.duration, old.words)
    srv = server(editor, 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def post(path, obj):
        req = urllib.request.Request(base + path, json.dumps(obj).encode(), method="POST")
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)

    try:
        st = json.load(urllib.request.urlopen(base + "/api/state"))
        assert st["order"] == ["001", "002", "003"] and st["clips"]["002"]["words"][0]["t"] == "três"
        assert b"<title>" in urllib.request.urlopen(base + "/").read()
        for path in ("/api/state", "/api/save"):                       # DNS rebinding: another site's name
            req = urllib.request.Request(base + path, b"{}" if "save" in path else None, headers={"Host": "evil.example"})
            with pytest.raises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(req)
            assert e.value.code == 403
        req = urllib.request.Request(base + "/api/preview", b"{}", headers={"Origin": "https://evil.example"})
        with pytest.raises(urllib.error.HTTPError) as e:                  # another site posting to us
            urllib.request.urlopen(req)
        assert e.value.code == 403
        for rng in ("bytes=5000-", "bytes=-99999"):
            try:
                with urllib.request.urlopen(urllib.request.Request(base + "/audio/001", headers={"Range": rng})) as r:
                    status, n = r.status, len(r.read())
            except urllib.error.HTTPError as e:
                status, n = e.code, 0
            assert (status, n) == ((416, 0) if rng == "bytes=5000-" else (206, 1024))

        req = urllib.request.Request(base + "/audio/001", headers={"Range": "bytes=10-19"})
        with urllib.request.urlopen(req) as r:
            assert r.status == 206 and r.read() == bytes(range(10, 20))
            assert r.headers["Content-Range"] == "bytes 10-19/1024"

        sel = {"version": st["version"], "order": ["002", "001", "003"], "dropped": ["003"], "cut": {"001": [0, 1]}}
        code, p = post("/api/preview", sel)
        assert code == 200 and "## 003" not in p["text"]
        code, s = post("/api/save", sel)
        assert code == 200 and editor.edit_md.read_text() == p["text"]
        assert s["savedAt"] == editor.edit_md.stat().st_mtime == editor.state()["savedAt"]   # tells a render older than the edit
        assert post("/api/save", sel)[0] == 409                       # stale version
        assert post("/api/preview", {**sel, "order": ["001"]})[0] == 400

        editor.out_dir = tmp_path / "out"
        editor.out_dir.mkdir()
        (editor.out_dir / "ep-v1.mp3").write_bytes(b"0123456789")
        (editor.out_dir / "ep-v1.edit.md").write_text("# á")
        assert [r["name"] for r in json.load(urllib.request.urlopen(base + "/api/renders"))] == ["ep-v1.mp3"]
        with urllib.request.urlopen(urllib.request.Request(base + "/out/ep-v1.mp3", headers={"Range": "bytes=2-4"})) as r:
            assert r.status == 206 and r.read() == b"234" and r.headers["Content-Type"] == "audio/mpeg"
        assert urllib.request.urlopen(base + "/out/ep-v1.edit.md").read().decode() == "# á"
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(base + "/out/..%2Fedit.md")
        (editor.out_dir / "ep-v1.edit.md").write_text(p["text"])
        assert json.load(urllib.request.urlopen(base + "/api/cuts/ep-v1.mp3"))["order"] == ["002", "001", "003"]
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(base + "/api/cuts/nope.mp3")
        assert e.value.code == 404
    finally:
        srv.shutdown()


def test_a_renders_cut_list_loads_back_as_a_selection(editor, tmp_path):
    c = editor.sources
    out = tmp_path / "out"
    out.mkdir()
    old = Selection(["002", "001", "003"], {"003"}, {"001": {0, 1}, "002": set(), "003": set()})
    (out / "ep-v1.mp3").write_bytes(b"x")
    (out / "ep-v1.edit.md").write_text(written(c, old))
    (out / "ep-v2.mp3").write_bytes(b"x")                                       # no cut list
    (out / "ep-v3.mp3").write_bytes(b"x")
    (out / "ep-v3.edit.md").write_text(written(c, old).replace("## 002", "## 099"))   # clip since removed
    editor.out_dir = out
    got = editor.cuts_of("ep-v1.mp3")
    assert (got["order"], got["dropped"], got["cut"]["001"]) == (old.order, ["003"], [0, 1])
    assert got["notes"] == [] and got["text"] == {}
    assert editor.edit_md.read_text() == doc(c)                                 # loading never writes
    for bad in ("ep-v2.mp3", "ep-v1.edit.md", "../edit.md"):
        with pytest.raises(LookupError):
            editor.cuts_of(bad)
    with pytest.raises(ValueError, match="no longer fits"):
        editor.cuts_of("ep-v3.mp3")


def test_cuts_of_flags_clips_newer_than_the_render(editor, tmp_path):
    c = editor.sources
    out = tmp_path / "out"
    out.mkdir()
    two = {k: c[k] for k in ("001", "002")}
    (out / "ep-v1.mp3").write_bytes(b"x")
    (out / "ep-v1.edit.md").write_text(written(two, Selection(["001", "002"], set(), {})))
    editor.out_dir = out
    got = editor.cuts_of("ep-v1.mp3")
    assert "003" in got["dropped"] and got["notes"] == ["clip 003 is newer than ep-v1.mp3, so it loads as dropped"]


def auto3():
    from podcastificator import autoorder as ao
    pl = [ao.Placement("b.opus", "001", "Host", ao.ALTERNATION, True),
          ao.Placement("a.opus", "002", "Host", ao.NUMBERED, False),
          ao.Placement("c.opus", "003", "Host", ao.TIMESTAMP, False, "creation_time 2026-11-06")]
    return ao.AutoOrder(pl, {"received": ["002", "001", "003"], "alternation": ["001", "002", "003"]},
                        {"timestamp": "1 file(s) have no clue: g.mp3", "llm": "ollama not running", "heuristic": "runs in prepare"})


def test_state_offers_sorting_orders_and_greyed_reasons(editor):
    editor.auto = auto3()
    opts = editor.state()["sorting"]["options"]
    assert [o["method"] for o in opts] == ["received", "timestamp", "alternation", "heuristic", "llm"]
    by = {o["method"]: o for o in opts}
    assert by["received"]["order"] == ["002", "001", "003"] and by["alternation"]["order"] == ["001", "002", "003"]
    for m in ("timestamp", "heuristic", "llm"):
        assert by[m]["order"] is None and by[m]["reason"]
    assert by["llm"]["reason"] == "ollama not running"


def test_state_without_auto_order_offers_numbering_and_content_sorting_and_no_badges(editor):
    s = editor.state()
    by = {o["method"]: o["order"] for o in s["sorting"]["options"]}
    ids = sorted(editor.sources)
    assert list(by) == ["received", "heuristic"] and by["received"] == ids and sorted(by["heuristic"]) == ids
    assert s["provenance"] == {}


def test_an_order_that_no_longer_fits_the_clips_is_greyed(editor):
    editor.auto = auto3()
    editor.auto.orders["alternation"] = ["001", "002", "009"]
    alt = next(o for o in editor.state()["sorting"]["options"] if o["method"] == "alternation")
    assert alt["order"] is None and alt["reason"] == "clips changed since this order was made"


def test_state_has_provenance_per_clip(editor):
    editor.auto = auto3()
    prov = editor.state()["provenance"]
    assert set(prov) == {"001", "002", "003"}
    assert prov["001"]["guess"] is True and prov["001"]["method"] == "alternation" and prov["001"]["original"] == "b.opus"
    assert prov["003"]["clue"] == "creation_time 2026-11-06"
    assert prov["002"]["text"] == "numbered: a.opus"


def test_save_keeps_provenance_comments_on_headings(editor):
    editor.auto = auto3()
    sel = Selection(["002", "001", "003"], set(), {cid: set() for cid in editor.sources})
    editor.save(sel, editor.state()["version"])
    text = editor.edit_md.read_text()
    heads = [l for l in text.splitlines() if l.startswith("## ")]
    assert len(heads) == 3 and all("<!-- order:" in h for h in heads)
    assert editdoc.selection(text, words_of(editor.sources)) == sel


def test_page_has_the_sorting_selector():
    from podcastificator import webui
    html = webui.PAGE.read_text()
    assert 'id="sort"' in html and 'class="badge' in html and "S.order = [..." in html


def test_place_puts_sub_clips_where_the_source_was_and_gap_pieces_between_their_neighbours():
    from podcastificator.clipops import place as _place
    assert _place(["003", "001", "002", "005"], "002", ["002.1", "002.2"], False) == ["003", "001", "002.1", "002.2", "005"]
    assert _place(["003", "001", "002", "005", "007"], "002", ["002", "004", "006"], True) == \
        ["003", "001", "002", "004", "005", "006", "007"]


def split_editor(tmp_path, prepared_guest):
    from test_prepared import FakeTranscriber
    ep = Episode.open(prepared_guest(tmp_path))
    t = FakeTranscriber()
    return ep, Editor.open(ep, transcriber=t)


def test_split_preview_plans_without_writing(tmp_path, prepared_guest):
    ep, ed = split_editor(tmp_path, prepared_guest)
    p = ed.split_preview("002")
    assert p["fill"] and p["canFill"] and [x["name"] for x in p["pieces"]] == ["002_Guest.wav", "004_Guest.wav", "006_Guest.wav"]
    assert [x["id"] for x in ed.split_preview("002", pieces=2, fill=False)["pieces"]] == ["002.1", "002.2"]
    assert [x["id"] for x in ed.split_preview("002", fill=False)["pieces"]] == ["002.1", "002.2"]   # default: one cut
    assert [x["end"] for x in ed.split_preview("002", at=[5.0], fill=False)["pieces"]][0] == 5.0
    assert not (ep.raw / "original").exists()
    with pytest.raises(LookupError):
        ed.split_preview("009")


def test_split_prepares_the_pieces_and_keeps_the_other_clips_edits(tmp_path, prepared_guest):
    ep, ed = split_editor(tmp_path, prepared_guest)
    st = ed.state()
    assert st["canSplit"]
    version = ed.save(Selection(["003", "001", "002", "005", "007"], {"007"},
                                {cid: {0} if cid == "001" else set() for cid in st["order"]}), st["version"])
    with pytest.raises(Conflict):
        ed.split("002", "stale")
    assert not (ep.raw / "original").exists()

    r = ed.split("002", version)
    assert r["pieces"] == ["002", "004", "006"] and r["version"] == ed.state()["version"]
    assert (ep.raw / "original" / "002_Guest.wav").exists()
    st = ed.state()
    assert st["order"] == ["003", "001", "002", "004", "005", "006", "007"]
    assert st["dropped"] == ["007"] and st["cut"]["001"] == [0]
    assert set(st["clips"]) == {"001", "002", "003", "004", "005", "006", "007"}
    assert ed.edit_md.with_name("edit.md.bak").exists()


def test_split_over_http(tmp_path, prepared_guest):
    ep, ed = split_editor(tmp_path, prepared_guest)
    srv = server(ed, 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def post(path, obj):
        req = urllib.request.Request(base + path, json.dumps(obj).encode(), method="POST")
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)

    try:
        code, p = post("/api/split/preview", {"clip": "002", "fill": False, "at": ["0:05", "11.6"]})
        assert code == 200 and [x["id"] for x in p["pieces"]] == ["002.1", "002.2", "002.3"]
        assert post("/api/split/preview", {"clip": "002", "at": ["soon"]})[0] == 400
        assert post("/api/split/preview", {"clip": "009"})[0] == 404
        assert post("/api/split", {"clip": "002", "version": "stale"})[0] == 409
        code, r = post("/api/split", {"clip": "002", "fill": False, "pieces": 3, "version": ed.state()["version"]})
        assert code == 200 and r["pieces"] == ["002.1", "002.2", "002.3"]
        assert json.load(urllib.request.urlopen(base + "/api/state"))["order"][:4] == ["001", "002.1", "002.2", "002.3"]
    finally:
        srv.shutdown()


def test_page_has_the_split_dialog():
    from podcastificator import webui
    html = webui.PAGE.read_text()
    assert 'id="sp"' in html and "data-split" in html and "'api/split/preview'" in html and "data-sp-w" in html and "data-sp-cut" in html and 'id="sp-reset"' in html and 'id="sp-bar"' in html


def test_page_gone_mid_answer_is_not_an_error(editor):
    class Gone:
        def write(self, b):
            raise BrokenPipeError(32, "Broken pipe")
    H = _handler(editor)
    h = H.__new__(H)
    h.wfile, h.request_version, h.requestline, h.command = Gone(), "HTTP/1.1", "POST /api/split/preview HTTP/1.1", "POST"
    h._json({"ok": True})                                  # a reload while a preview was on its way: no traceback
    assert h.close_connection


def finish(ed, job):
    """Wait for the job `job` (a dump) to end; its final dump."""
    import time
    for _ in range(600):
        if ed.job.done:
            break
        time.sleep(0.05)
    assert ed.job.id == job["id"] and ed.job.done
    return ed.job.dump()


def test_render_runs_as_a_job_and_lists_the_new_version(tmp_path, prepared_guest):
    ep, ed = split_editor(tmp_path, prepared_guest)
    with pytest.raises(Conflict):
        ed.render("stale")
    j = finish(ed, ed.render(ed.state()["version"]))
    assert j["error"] is None and j["kind"] == "render" and "mastering" in j["log"]
    assert j["result"]["name"] == "ep-v1.mp3" and j["result"]["duration"] > 0
    assert [r["name"] for r in ed.renders()] == ["ep-v1.mp3"] and ed.renders()[0]["cutList"] == "ep-v1.edit.md"
    assert j["result"]["score"]["overall"] == ed.renders()[0]["score"]["overall"]   # kept beside the render
    assert ed.renders()[0]["score"]["notes"] == j["result"]["notes"]                 # and its notes, for after a reload
    assert ed.renders()[0]["score"]["fixed"] is True and ed.state()["fillers"]          # auto fix on by default
    assert ed.renders()[0]["score"]["max_speedup"] == 1.0                               # speed to fit off by default
    assert ed.state()["job"]["id"] == j["id"]

    c = finish(ed, ed.check())
    assert c["error"] is None and c["result"]["name"] == "ep-v1.mp3" and isinstance(c["result"]["notes"], list)
    assert {m["group"] for m in c["result"]["score"]["metrics"]} == {"audio", "edit"}
    with pytest.raises(LookupError):
        ed.check("../edit.md")


def test_fix_renders_an_earlier_versions_cuts_again_auto_fixed(tmp_path, prepared_guest):
    import dataclasses
    ep, ed = split_editor(tmp_path, prepared_guest)
    ep.fmt = dataclasses.replace(ep.fmt, edit=dataclasses.replace(ep.fmt.edit, auto_fix=False))
    v1 = finish(ed, ed.render(ed.state()["version"]))["result"]
    assert v1["score"]["fixed"] is False
    st = ed.state()
    ed.save(Selection(st["order"], {"003"}, {cid: set() for cid in st["order"]}), st["version"])   # edit.md moves on
    with pytest.raises(LookupError):
        ed.fix("../edit.md")
    j = finish(ed, ed.fix("ep-v1.mp3"))
    assert j["error"] is None and j["kind"] == "fix"
    assert j["result"]["name"] == "ep-v2.mp3" and j["result"]["from"] == "ep-v1.mp3"
    out = ep.out
    assert (out / "ep-v2.edit.md").read_text() == (out / "ep-v1.edit.md").read_text()   # v1's cuts, not edit.md's
    assert {r["name"]: r["score"]["fixed"] for r in ed.renders()} == {"ep-v1.mp3": False, "ep-v2.mp3": True}


def test_one_job_at_a_time(tmp_path, prepared_guest):
    from podcastificator.webui import Busy
    ep, ed = split_editor(tmp_path, prepared_guest)
    with ed._busy:                                   # a split or another job is running
        with pytest.raises(Busy):
            ed.render(ed.state()["version"])
    assert ed.job is None


def test_a_failing_job_reports_its_error_and_frees_the_editor(tmp_path, prepared_guest):
    ep, ed = split_editor(tmp_path, prepared_guest)
    from podcastificator.webui import _version
    broken = ed.edit_md.read_text().replace("## 001", "## 099")      # edited by hand into a clip that isn't there
    ed.edit_md.write_text(broken)
    j = finish(ed, ed.render(_version(broken)))
    assert "099" in j["error"] and j["result"] is None
    assert ed._busy.acquire(blocking=False)


def test_prepare_saves_vocabulary_and_reset_edit_keeps_a_backup(tmp_path, prepared_guest):
    import yaml
    ep, ed = split_editor(tmp_path, prepared_guest)
    st = ed.state()
    ed.save(Selection(st["order"], {"003"}, {cid: set() for cid in st["order"]}), st["version"])
    before = ed.edit_md.read_text()
    calls = len(ed.transcriber.calls)
    j = finish(ed, ed.prepare(ed.state()["version"], vocabulary=" Cuité, Palmas "))
    assert j["error"] is None and j["result"]["version"] == ed.state()["version"]
    assert yaml.safe_load((ep.root / "episode.yaml").read_text())["vocabulary"] == "Cuité, Palmas"
    assert len(ed.transcriber.calls) > calls                  # new vocabulary: every clip transcribed again
    assert ed.edit_md.read_text() == before                   # edit.md left alone
    assert ed.state()["vocabulary"] == "Cuité, Palmas"

    j = finish(ed, ed.prepare(ed.state()["version"], reset_edit=True))
    assert j["error"] is None and "003" not in ed.state()["dropped"]
    assert ed.edit_md.with_name("edit.md.bak").read_text() == before
    with pytest.raises(Conflict):
        ed.prepare("stale", reset_edit=True)


def test_jobs_over_http(tmp_path, prepared_guest):
    ep, ed = split_editor(tmp_path, prepared_guest)
    srv = server(ed, 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def post(path, obj):
        req = urllib.request.Request(base + path, json.dumps(obj).encode(), method="POST")
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)

    try:
        assert json.load(urllib.request.urlopen(base + "/api/job")) is None
        assert post("/api/render", {"version": "stale"})[0] == 409
        code, j = post("/api/render", {"version": ed.state()["version"]})
        assert code == 200 and j["kind"] == "render"
        finish(ed, j)
        got = json.load(urllib.request.urlopen(base + "/api/job"))
        assert got["done"] and got["result"]["name"] == "ep-v1.mp3"
        assert post("/api/check", {"name": "nope.mp3"})[0] == 404
        code, j = post("/api/check", {"name": "ep-v1.mp3"})
        assert code == 200 and finish(ed, j)["result"]["name"] == "ep-v1.mp3"
        code, j = post("/api/prepare", {"version": ed.state()["version"], "rebuild": False})
        assert code == 200 and finish(ed, j)["error"] is None
    finally:
        srv.shutdown()


def test_numbered_project_offers_the_local_models_check_under_sorting(editor):
    from podcastificator import autoorder as ao
    ids = sorted(editor.sources)
    editor.auto = ao.AutoOrder(orders={"llm": ids[::-1]})
    by = {o["method"]: o["order"] for o in editor.state()["sorting"]["options"]}
    assert list(by) == ["received", "heuristic", "llm"] and by["llm"] == ids[::-1]


def test_order_check_job_offers_the_models_order_or_says_why_it_cannot(tmp_path, prepared_guest):
    ep, ed = split_editor(tmp_path, prepared_guest)
    j = finish(ed, ed.check_order())                 # conftest: no local model
    assert ed.state()["aiUnavailable"] == "ollama not running (ollama serve)"   # the page greys the button
    assert "AI not available" in j["error"]
    ids = sorted(ed.sources)
    j = finish(ed, ed.check_order(ask=lambda p: json.dumps(ids[::-1])))
    assert j["error"] is None and any("moved" in n for n in j["result"]["notes"])
    by = {o["method"]: o["order"] for o in j["result"]["sorting"]["options"]}
    assert by["llm"] == ids[::-1] and ed.state()["sorting"] == j["result"]["sorting"]


def test_order_check_asks_again_only_when_the_model_or_provider_changes(tmp_path, prepared_guest):
    ep, ed = split_editor(tmp_path, prepared_guest)
    ids, asked = sorted(ed.sources), []

    def check():
        asked.append(0)
        def ask(p):
            asked[-1] += 1
            return json.dumps(ids[::-1])
        assert finish(ed, ed.check_order(ask=ask))["error"] is None
        return asked[-1]
    assert [check(), check()] == [1, 0]
    settings.save({"ollama_model": "qwen2.5:7b"})
    assert [check(), check()] == [1, 0]
    aiprovider.save("anthropic")
    assert [check(), check()] == [1, 0]
    ep.meta["order_check"] = "0123456789abcdef"      # a key from before it covered the model
    assert [check(), check()] == [1, 0]
    aiprovider.save("openai", {"openai": "m"}, base_url="http://127.0.0.1:1/v1")
    assert [check(), check()] == [1, 0]
    aiprovider.save("openai", base_url="http://127.0.0.1:2/v1")
    assert [check(), check()] == [1, 0]


def test_order_check_keeps_the_stored_order_while_the_new_model_is_not_available(tmp_path, prepared_guest):
    ep, ed = split_editor(tmp_path, prepared_guest)
    ids = sorted(ed.sources)
    finish(ed, ed.check_order(ask=lambda p: json.dumps(ids[::-1])))
    settings.save({"ollama_model": "qwen2.5:7b"})
    store = ep.prepared(ed.transcriber)
    assert ep.check_order([store.get(c, build=False) for c in ep.clips()[0]]) == []   # conftest: no local model
    assert ep.auto_order.orders["llm"] == ids[::-1]


def test_a_transcript_over_the_limit_is_asked_in_parts_or_refused_with_a_reason(tmp_path, prepared_guest, monkeypatch):
    ep, ed = split_editor(tmp_path, prepared_guest)
    sel = ed._selection(ed._text())
    monkeypatch.setattr(contentorder, "prompt_limit", lambda *a: 12)
    ed.max_duration = 1
    j = finish(ed, ed.fit_cuts(sel, ask=lambda p: "[]"))
    assert j["error"] is None and any(x.startswith("part 2 of") for x in j["log"])
    j = finish(ed, ed.episode_text(sel, ask=lambda p: '{"title": "T", "description": "d", "topics": []}'))
    assert any(x.startswith("part 2 of") for x in j["log"])

    def too_long(p):
        raise contentorder.Unavailable("llm: the transcript is too long for the local model")
    j = finish(ed, ed.check_order(ask=too_long))
    note, = i18n.localize(j["result"], "pt-BR")["notes"]
    assert note == "ordem dos clipes não verificada pela IA: llm: a transcrição é longa demais para o modelo local"


def test_retakes_job_proposes_without_writing_and_needs_the_local_ai(tmp_path, prepared_guest):
    ep, ed = split_editor(tmp_path, prepared_guest)
    sel = ed._selection(ed._text())
    assert "AI not available" in finish(ed, ed.retakes(sel))["error"]
    before = ep.edit_md.read_bytes()
    j = finish(ed, ed.retakes(sel, ask=lambda p: '[{"line": 1, "why": "retake"}]'))
    props = j["result"]["proposals"]
    assert j["error"] is None and props and all(set(p) == {"clip", "words", "why"} and p["why"] == "retake" for p in props)
    assert ep.edit_md.read_bytes() == before


def test_retakes_over_http_and_page(tmp_path, prepared_guest):
    ep, ed = split_editor(tmp_path, prepared_guest)
    srv = server(ed, 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        body = webui._dump(ed._selection(ed._text()))
        req = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}/api/retakes", json.dumps(body).encode(), method="POST")
        with urllib.request.urlopen(req) as r:
            assert r.status == 200 and json.load(r)["kind"] == "retakes"
        finish(ed, ed.job.dump())
    finally:
        srv.shutdown()
    page = webui.PAGE.read_text()
    assert all(x in page for x in ("data-ai-retakes", "data-accept-all", "function propsPanel"))


def test_fit_cuts_job_proposes_without_writing(tmp_path, prepared_guest):
    ep, ed = split_editor(tmp_path, prepared_guest)
    sel = ed._selection(ed._text())
    ed.max_duration = None
    with pytest.raises(ValueError):
        ed.fit_cuts(sel)
    ed.max_duration = 10_000
    with pytest.raises(ValueError, match="already fits"):
        ed.fit_cuts(sel)
    ed.max_duration = 1
    assert "AI not available" in finish(ed, ed.fit_cuts(sel))["error"]
    before = ep.edit_md.read_bytes()
    j = finish(ed, ed.fit_cuts(sel, ask=lambda p: "[1]"))
    r = j["result"]
    assert j["error"] is None and len(r["proposals"]) == 1 and r["over"] > 0
    assert ep.edit_md.read_bytes() == before
    page = webui.PAGE.read_text()
    assert "data-ai-fit" in page and "editor.ai.fit.fits" in page


def test_episode_text_job_writes_notes_and_keeps_a_bak(tmp_path, prepared_guest):
    ep, ed = split_editor(tmp_path, prepared_guest)
    sel = ed._selection(ed._text())
    assert "AI not available" in finish(ed, ed.episode_text(sel))["error"]
    assert not ep.notes_file.exists()
    ans = '{"title": " Ep ", "description": "D.", "topics": ["a", " ", 3, "b"]}'
    j = finish(ed, ed.episode_text(sel, ask=lambda p: ans))
    res = j["result"]
    assert j["error"] is None and res["name"] == f"{ep.root.name}-notes.md"
    assert ep.notes_file.read_text() == res["text"] == ed.state()["episodeText"]
    first = res["text"]
    finish(ed, ed.episode_text(sel, ask=lambda p: ans.replace("Ep", "Two")))
    assert ep.notes_file.with_name(ep.notes_file.name + ".bak").read_text() == first
    assert not [r for r in ed.renders() if str(r.get("name", "")).endswith(".md")]
    with pytest.raises(ValueError):
        ed.episode_text(Selection(sel.order, set(sel.order), sel.cut))
    page = webui.PAGE.read_text()
    assert "data-ai-text" in page and "data-copy-text" in page


def test_suggest_names_and_add_vocabulary(tmp_path, prepared_guest):
    import yaml
    ep, ed = split_editor(tmp_path, prepared_guest)
    assert "AI not available" in finish(ed, ed.suggest_names())["error"]
    calls = len(ed.transcriber.calls)
    j = finish(ed, ed.suggest_names(ask=lambda p: '["Cuité", "Xique-Xique"]'))
    assert j["error"] is None and j["result"]["names"] == ["Xique-Xique"]
    assert len(ed.transcriber.calls) == calls
    assert ed.add_vocabulary(["Xique-Xique"])["added"] == ["Xique-Xique"]
    assert "Xique-Xique" in yaml.safe_load((ep.root / "episode.yaml").read_text())["vocabulary"]
    assert "Xique-Xique" in ed.state()["vocabulary"]
    assert ed.add_vocabulary(["Xique-Xique"])["added"] == []
    with pytest.raises(TypeError):
        ed.add_vocabulary("x")
    with ed._busy, pytest.raises(webui.Busy):
        ed.add_vocabulary(["Y"])
    page = webui.PAGE.read_text()
    assert "data-ai-names" in page and "data-names-add" in page


def test_preview_speeds_up_to_the_target_not_the_limit(editor):
    import dataclasses
    sel = Selection(["001", "002", "003"], set(), {"001": set(), "002": set(), "003": set()})
    natural = editor.preview(sel)["duration"]
    editor.max_duration, editor.edit = natural - 0.5, dataclasses.replace(EDIT, max_speedup=1.5)
    to_limit = editor.preview(sel, speed=True)
    aimed = editor.preview(sel, speed=True, target=natural - 1.0)
    assert to_limit["duration"] == pytest.approx(natural - 0.5, abs=0.01)
    assert aimed["duration"] == pytest.approx(natural - 1.0, abs=0.01)
    assert editor.preview(sel, target=natural - 1.0)["duration"] == natural      # a target means nothing without speed
    above = editor.preview(sel, speed=True, target=natural - 0.2)                  # above the limit, below the recorded length
    assert natural - 0.5 < above["duration"] == pytest.approx(natural - 0.2, abs=0.01) and above["speeds"]
    assert editor.preview(sel, speed=True, target=natural + 5)["duration"] == natural   # past it: no speed-up


def test_render_and_fix_keep_the_speed_target(tmp_path, prepared_guest):
    import dataclasses
    ep, ed = split_editor(tmp_path, prepared_guest)
    natural = ep.plan(ed.transcriber).duration
    ep.fmt = dataclasses.replace(ep.fmt, max_duration=natural - 0.5, edit=dataclasses.replace(ep.fmt.edit, max_speedup=1.5))
    ed.max_duration = ep.fmt.max_duration
    j = finish(ed, ed.render(ed.state()["version"], speed=True, target=natural - 1.0))
    assert j["error"] is None and ed.renders()[0]["score"]["target"] == pytest.approx(natural - 1.0)
    assert j["result"]["duration"] < natural - 0.4                                    # sped up, not left at the natural length
    j = finish(ed, ed.fix("ep-v1.mp3"))
    assert j["error"] is None and {r["name"]: r["score"]["target"] for r in ed.renders()}["ep-v2.mp3"] == pytest.approx(natural - 1.0)


def test_removing_a_model_the_disk_or_socket_refuses_answers_502(tmp_path, monkeypatch):
    from podcastificator import localai
    srv = server(port=0, ws=webui.Workspace(tmp_path))
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def boom(name):
        raise OSError("disk")

    monkeypatch.setattr(localai, "remove_model", boom)
    req = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}/api/local-ai/delete", b'{"model": "x"}', method="POST")
    try:
        with pytest.raises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(req)
        assert err.value.code == 502
    finally:
        srv.shutdown()


def test_cancel_editor_job_over_http(tmp_path, prepared_guest):
    _, ed = split_editor(tmp_path, prepared_guest)
    started, resume = threading.Event(), threading.Event()

    def work(log):
        started.set()
        assert resume.wait(10)

    job = ed._start("prepare", work)
    srv = server(ed, 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        assert started.wait(5)
        url = f"http://127.0.0.1:{srv.server_port}/api/job/cancel"
        with urllib.request.urlopen(url, json.dumps({"token": job["token"]}).encode()) as response:
            assert json.load(response) == {"accepted": True}
        resume.set()
        assert finish(ed, job)["cancelled"]
    finally:
        resume.set()
        srv.shutdown()
        srv.server_close()
