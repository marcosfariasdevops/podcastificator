"""Corrected words: from the page to edit.md and back, without moving a cut, and into what the AI features read."""

import json
import threading
import urllib.error
import urllib.request

import pytest

from podcastificator import contentorder, editdoc, webui
from podcastificator.cutlist import plan
from podcastificator.editdoc import Selection
from podcastificator.episode import Episode
from podcastificator.webui import Editor, server

from test_editing import EDIT, clip, doc, heard
from test_webui import clips3, finish, split_editor, words_of, written


def none_cut(c):
    return {cid: set() for cid in c}


def test_a_hand_correction_is_read_and_written_back():
    c = clips3()
    md = doc(c).replace("cinco", "Cinko").replace("dia", "Dia,")     # a misheard word, and only case and punctuation
    sel = editdoc.selection(md, words_of(c))
    assert sel.text == {"001": {3: "Dia,"}, "003": {0: "Cinko"}} and sel.cut == none_cut(c)
    again = written(c, sel)
    assert "Cinko<!--was cinco-->" in again
    assert editdoc.selection(again, words_of(c)) == sel


def test_a_document_without_corrections_is_written_as_before():
    c = clips3()
    sel = editdoc.selection(doc(c, {"001": {0}}), words_of(c))
    assert sel.text == {} and written(c, sel) == doc(c, {"001": {0}})


def test_one_word_can_become_several():
    c = {"001": clip("001", "fui a neuiorque ontem")}
    sel = Selection(["001"], set(), none_cut(c), {"001": {2: "New York"}})
    md = written(c, sel)
    assert "{New York}<!--was neuiorque-->" in md and editdoc.selection(md, words_of(c)) == sel
    assert plan(md, c, EDIT).pieces == plan(doc(c), c, EDIT).pieces
    c = {"001": clip("001", "oi newyork ontem")}                                  # by hand, close enough to be matched
    sel = editdoc.selection(doc(c).replace("newyork", "New York"), words_of(c))
    assert sel.text == {"001": {1: "New York"}} and sel.cut == none_cut(c)


def test_a_correction_moves_no_cut_whatever_it_says():
    c = {"001": clip("001", "a b c a a d um dois")}
    cut = {"001": {1, 4, 6}}
    plain = Selection(["001"], set(), cut)
    fixed = Selection(["001"], set(), cut, {"001": {0: "xyz", 1: "c", 2: "b", 3: "nada parecido", 6: "a", 7: "d"}})
    md = written(c, fixed)
    assert editdoc.selection(md, words_of(c)) == fixed                              # the struck words' text too
    assert heard(plan(md, c, EDIT), c) == [("001", "a c a d dois")] and plan(md, c, EDIT).notes == ()
    del fixed.text["001"][3]                                                        # "a ~~a~~": two equal words
    assert editdoc.selection(written(c, fixed), words_of(c)).cut == plain.cut


def test_a_corrected_document_can_still_be_edited_by_hand():
    c = {"001": clip("001", "bom dia quiter hoje é um dia")}
    md = written(c, Selection(["001"], set(), {"001": {5}}, {"001": {2: "Cuité", 5: "Um"}}))
    cut = editdoc.selection(md.replace("hoje ", ""), words_of(c))
    assert cut.cut == {"001": {3, 5}} and cut.text == {"001": {2: "Cuité", 5: "Um"}}
    typed = editdoc.selection(md.replace("Cuité<", "Cuitégi<").replace("quiter-->", "quiter-->,"), words_of(c))
    assert typed.text["001"][2] == "Cuitégi," and typed.cut == {"001": {5}}
    gone = editdoc.selection(md.replace("Cuité<!--was quiter-->", ""), words_of(c))
    assert gone.cut == {"001": {2, 5}}


def test_a_new_transcript_keeps_marked_corrections_only():
    c = {"001": clip("001", "bom dia quiter de novo")}
    md = written(c, Selection(["001"], set(), none_cut(c), {"001": {2: "Cuité"}}))
    better = {"001": clip("001", "bom dia, Cuité de novo")}
    assert editdoc.selection(md, words_of(better)).text == {}          # the transcript says it now, and its comma stays
    same = {"001": clip("001", "bom dia, quiter de novo")}
    assert editdoc.selection(md, words_of(same)).text == {"001": {2: "Cuité"}}


def test_a_several_word_correction_keeps_its_word_after_a_new_transcript():
    c = {"001": clip("001", "fui a neuiorque ontem")}
    md = written(c, Selection(["001"], set(), none_cut(c), {"001": {2: "New York"}}))
    for said, text in (("fui a niuiorque ontem", {"001": {2: "New York"}}),         # neither the old word nor the correction
                       ("fui a niuiorque ontem york new", {"001": {2: "New York"}}),   # its words, but not together
                       ("fui a New York ontem", {})):                               # the transcript says it now
        new = {"001": clip("001", said)}
        sel = editdoc.selection(md, words_of(new))
        kept = [i for i in range(4) if i not in sel.cut["001"]]
        assert kept == [0, 1, 2, 3] and sel.text == text, said


@pytest.mark.parametrize("old, now, fixed, text", [
    ("eu amo New York mas fui a neuiorque ontem", "eu amo New York mas fui a niuiorque ontem", [8], {8: "New York"}),   # said right elsewhere
    ("vi neuiorque e depois neuiorque hoje", "vi New York e depois neuiorque hoje", [1, 4], {5: "New York"}),   # only the first right now
    ("vi neuiorque e depois neuiorque hoje", "vi niuiorque e depois New York hoje", [1, 4], {1: "New York"}),
])
def test_a_several_word_correction_of_a_name_said_twice_cuts_nothing(old, now, fixed, text):
    c, new = {"001": clip("001", old)}, {"001": clip("001", now)}
    md = written(c, Selection(["001"], set(), none_cut(c), {"001": {i: "New York" for i in fixed}}))
    sel = editdoc.selection(md, words_of(new))
    assert sel.cut == {"001": set()} and sel.text == {"001": text}
    assert not editdoc.read(md, words_of(new))[0][0].notes


@pytest.fixture
def editor(tmp_path):
    c = clips3()
    (tmp_path / "edit.md").write_text(doc(c).replace("cinco", "Cinko"))
    return Editor(tmp_path / "edit.md", "T", {cid: "Host" for cid in c}, c, EDIT, max_duration=60)


def test_the_page_saves_and_reloads_corrections_with_the_same_cut(editor):
    st = editor.state()
    assert st["text"] == {"003": {0: "Cinko"}} and "respelled" not in st
    assert st["clips"]["003"]["words"][0]["t"] == "cinco"                       # the transcript's, to go back to
    sent = {**st, "cut": {"001": [0]}, "text": {"001": {"3": "Dia!", "0": "Vô"}, "003": {"0": "Cinko"}, "099": {"0": "x"}}}
    sel = webui._load(json.loads(json.dumps(sent)), editor.sources)
    bare = editor.preview(Selection(sel.order, sel.dropped, sel.cut))
    assert {**editor.preview(sel), "text": ""} == {**bare, "text": ""}          # no length, piece or note changes
    editor.save(sel, st["version"])
    again = editor.state()
    assert again["text"] == {"001": {0: "Vô", 3: "Dia!"}, "003": {0: "Cinko"}} and again["cut"]["001"] == [0]


def test_the_page_says_a_clip_was_transcribed_again_until_it_is_saved(editor):
    assert editor.state()["retranscribed"] == []
    editor.sources["003"] = clip("003", "cinco sete")
    st = editor.state()
    assert st["retranscribed"] == ["003"]
    editor.save(webui._load(st, editor.sources), st["version"])
    assert editor.state()["retranscribed"] == []


def test_a_renders_cut_list_brings_its_corrections(editor, tmp_path):
    editor.out_dir = tmp_path / "out"
    editor.out_dir.mkdir()
    (editor.out_dir / "ep-v1.mp3").write_bytes(b"x")
    (editor.out_dir / "ep-v1.edit.md").write_text(editor.edit_md.read_text())
    assert editor.cuts_of("ep-v1.mp3")["text"] == {"003": {0: "Cinko"}}


def test_a_text_that_cannot_be_kept_is_refused(editor):
    srv = server(editor, 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    st = editor.state()
    try:
        def post(text):
            body = json.dumps({"order": st["order"], "dropped": [], "cut": {}, "text": text}).encode()
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{srv.server_address[1]}/api/preview", body) as r:
                    return r.status, json.load(r)
            except urllib.error.HTTPError as e:
                return e.code, json.load(e).get("code")
        assert post({"001": {"1": " New   York "}})[0] == 200
        for bad in ("~~x~~", "a<!--b", "{x}", "...", ""):
            assert post({"001": {"1": bad}}) == (400, "err.word_text"), bad
        for bad in ({"001": {"99": "x"}}, {"001": ["x"]}, ["x"]):
            assert post(bad) == (400, "err.text_map"), bad
    finally:
        srv.shutdown()


def test_corrections_survive_prepare_and_a_split_of_another_clip(tmp_path, prepared_guest):
    ep, ed = split_editor(tmp_path, prepared_guest)
    st = ed.state()
    own = st["clips"]["001"]["words"][0]["t"]
    sel = webui._load({**st, "cut": {}, "text": {"001": {"0": "Cuité"}}}, ed.sources)
    version = ed.save(sel, st["version"])
    before = ep.edit_md.read_text()
    assert f"Cuité<!--was {own}-->" in before
    assert finish(ed, ed.prepare(version))["error"] is None
    assert ep.edit_md.read_text() == before and ed.state()["text"] == {"001": {0: "Cuité"}}
    ed.split("002", version)
    assert ed.state()["text"] == {"001": {0: "Cuité"}}


def test_the_ai_features_read_the_corrected_text(tmp_path, prepared_guest):
    ep, ed = split_editor(tmp_path, prepared_guest)
    st = ed.state()
    sel = webui._load({**st, "cut": {}, "text": {"001": {"0": "Xique-Xique"}}}, ed.sources)
    prompts = []

    def ask(answer):
        return lambda p: prompts.append(p) or answer
    notes = '{"title": "T", "description": "D.", "topics": []}'
    ed.max_duration = 0.1
    runs = [lambda: ed.retakes(sel, ask("[]")), lambda: ed.fit_cuts(sel, ask("[]")), lambda: ed.episode_text(sel, ask(notes)),
            lambda: ed.suggest_names(ask("[]"), sel.text), lambda: ed.check_order(ask(json.dumps(st["order"])), sel.text)]
    for run in runs:                                       # what the page sends, saved or not
        prompts.clear()
        assert finish(ed, run())["error"] is None
        assert "Xique-Xique" in "".join(prompts)
    ed.save(sel, ed.state()["version"])
    ep.meta.pop("order_check")                             # asked before with the same text, so it would not ask again
    for run in (lambda: ed.suggest_names(ask("[]")), lambda: ed.check_order(ask(json.dumps(st["order"])))):
        prompts.clear()                                    # nothing sent: the saved edit.md's
        assert finish(ed, run())["error"] is None
        assert "Xique-Xique" in "".join(prompts)


def test_the_order_check_of_a_split_reads_the_corrections_and_is_not_asked_again(tmp_path, prepared_guest, monkeypatch):
    ep, ed = split_editor(tmp_path, prepared_guest)
    st, prompts = ed.state(), []
    version = ed.save(webui._load({**st, "cut": {}, "text": {"001": {"0": "Xique-Xique"}}}, ed.sources), st["version"])

    def ask(p):
        prompts.append(p)
        return json.dumps(sorted(c.id for c in ep.clips()[0]))
    monkeypatch.setattr(contentorder, "llm_unavailable", lambda: None)
    monkeypatch.setattr(contentorder, "default_ask", ask)
    ed.split("002", version)
    assert len(prompts) == 1 and "Xique-Xique" in prompts[0]
    assert finish(ed, ed.check_order(ask))["error"] is None and len(prompts) == 1


def test_corrections_of_a_broken_edit_md_do_not_stop_the_order_check(tmp_path, prepared_guest):
    ep = Episode.open(prepared_guest(tmp_path))
    ep.edit_md.write_text("## 099 · Host\nx\n")
    assert ep.corrections({"001": []}) == {}


def test_the_page_offers_the_correction_visibly():
    html = webui.PAGE.read_text()
    assert 'id="fixw"' in html and "function setText(cid, i, text)" in html and "data-save" in html and "respelled" not in html
