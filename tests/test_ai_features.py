"""Transcript corrections, filler words by context, split by topic, and the search for retakes after prepare."""
import json
import re
import shutil
import subprocess
from dataclasses import replace

import pytest

from podcastificator import aiassist, contentorder, editdoc, i18n, localai, settings, webui
from podcastificator.contentorder import NoAnswer, Unavailable
from podcastificator.transcribe import Word

from test_editing import words
from test_prepared import FakeTranscriber
from test_webui import finish, split_editor

ALL = lambda w: set(range(len(w)))  # noqa: E731


def test_corrections_are_placed_in_their_line_with_the_marks_around_kept():
    w = words("oi gente. moro em quiter, sabe. fui a neuiorque ontem.")
    got = aiassist.corrections("001", w, ALL(w), lambda p: json.dumps([
        {"line": 2, "heard": "quiter", "said": "Cuité"}, {"line": 3, "heard": "neuiorque", "said": "New York."}]))
    assert got == [{"clip": "001", "words": [4], "heard": "quiter,", "text": ["Cuité,"]},
                   {"clip": "001", "words": [8], "heard": "neuiorque", "text": ["New York"]}]
    two = aiassist.corrections("001", words("a jose iran veio."), {0, 1, 2, 3}, lambda p: '[{"line": 1, "heard": "jose iran", "said": "José Irã"}]')
    assert two[0]["words"] == [1, 2] and two[0]["text"] == ["José", "Irã"]


@pytest.mark.parametrize("entry", [
    {"line": 1, "heard": "quiter", "said": "Cuité"},      # another line
    {"line": 2, "heard": "guitar", "said": "Cuité"},      # not said there
    {"line": 9, "heard": "quiter", "said": "Cuité"}, {"line": 2, "heard": "quiter"}, "quiter", {"line": True, "heard": "oi", "said": "x"},
    {"line": 2, "heard": "em quiter", "said": "Cuité"},   # two words cannot become one
    {"line": 2, "heard": "quiter", "said": "quiter."},    # only a mark
    {"line": 2, "heard": "quiter", "said": "<>"}])
def test_a_correction_that_does_not_fit_its_place_is_dropped(entry):
    w = words("oi gente. moro em quiter.")
    assert aiassist.corrections("001", w, ALL(w), lambda p: json.dumps([entry])) == []


def test_corrections_are_told_the_vocabulary_and_need_a_list():
    w, seen = words("oi."), []
    aiassist.corrections("001", w, ALL(w), lambda p: seen.append(p) or "[]", "Cuité, Irã")
    assert "spelled right: Cuité, Irã." in seen[0]
    with pytest.raises(Unavailable, match="not a list"):
        aiassist.corrections("001", w, ALL(w), lambda p: "{}")


def test_fillers_only_at_the_exact_place_named():
    w = words("um tipo de som. eu tipo fui. tipo era tipo isso. hum sei.")
    ask = lambda *e: lambda p: json.dumps(list(e))  # noqa: E731
    got = aiassist.fillers("001", w, ALL(w), ask({"line": 2, "word": "tipo"}))
    assert got == [{"clip": "001", "words": [5], "why": "", "line": [4, 5, 6]}]   # the real word of line 1 stays
    assert [x["words"] for x in aiassist.fillers("001", w, ALL(w), ask({"line": 3, "word": "tipo", "nth": 2}))] == [[9]]
    for bad in ({"line": 3, "word": "tipo"}, {"line": 3, "word": "tipo", "nth": 3}, {"line": 4, "word": "tipo"}, {"line": 7, "word": "tipo"}):
        assert aiassist.fillers("001", w, ALL(w), ask(bad)) == []
    assert aiassist.fillers("001", w, ALL(w), ask({"line": 4, "word": "hum"}), known={"hum"}) == []   # has its own button


def test_topics_cut_in_the_gap_before_a_sentence_and_respect_the_count():
    w = words("a b. c d. e f. g h.")
    ask = lambda *n: lambda p: json.dumps([{"line": k, "label": f"L{k}"} for k in n])  # noqa: E731
    cuts, labels = aiassist.topics(w, ask(1, 3))
    assert cuts == [pytest.approx((w[3].end + w[4].start) / 2, abs=1e-3)] and labels == ["L1", "L3"]
    assert aiassist.topics(w, ask(3))[1] == ["", "L3"]            # the first piece may come without a label
    assert len(aiassist.topics(w, ask(1, 2, 3, 4), count=3)[0]) == 2
    with pytest.raises(Unavailable, match="number of pieces"):
        aiassist.topics(w, ask(1, 3), count=4)
    for none in (ask(1), ask(9), lambda p: "[]"):
        with pytest.raises(Unavailable, match="no topics"):
            aiassist.topics(w, none)
    with pytest.raises(Unavailable, match="too few sentences"):
        aiassist.topics(words("a b."), ask(1))


def test_the_jobs_propose_without_writing(tmp_path, prepared_guest):
    ep, ed = split_editor(tmp_path, prepared_guest)
    sel, before = ed._selection(ed._text()), ep.edit_md.read_bytes()
    cid = max(ed.sources, key=lambda c: ed.sources[c].duration)
    ed.sources[cid] = replace(ed.sources[cid], words=[Word(0.1, 0.4, "olá.", 0), Word(2.0, 2.4, "tchau.", 0)])
    first = "olá"
    sel.cut = {c: set() for c in ed.sources}
    j = finish(ed, ed.review(sel, ask=lambda p: json.dumps([{"line": 1, "heard": first, "said": "Zzz"}])))
    assert any(x["clip"] == cid and x["words"] == [0] for x in j["result"]["corrections"])
    j = finish(ed, ed.find_fillers(sel, ask=lambda p: json.dumps([{"line": 1, "word": first, "nth": 1}])))
    assert any(x["clip"] == cid for x in j["result"]["proposals"])
    j = finish(ed, ed.topics(cid, ask=lambda p: '[{"line": 2, "label": "b"}]'))
    cuts = j["result"]["cuts"]
    assert len(cuts) == 1 and len(ed.split_preview(cid, at=cuts, fill=False)["pieces"]) == 2
    j = finish(ed, ed.topics(cid, ask=lambda p: "[]"))
    assert "no topics" in j["error"]
    with pytest.raises(LookupError):
        ed.topics("999")
    assert ep.edit_md.read_bytes() == before


def test_prepare_looks_for_retakes_only_when_asked_to(tmp_path, prepared_guest):
    ep, ed = split_editor(tmp_path, prepared_guest)
    asked = []

    def ask(p):
        asked.append(p)
        return '[{"line": 1, "why": "retake"}]' if "retake" in p else "[]"
    run = lambda **k: [str(n) for n in ep.prepare(log=lambda m: None, transcriber=FakeTranscriber(), ask=ask, **k)]  # noqa: E731
    settings.save({"ai_features": {"order": False}})
    run()
    assert not asked and ed.state()["proposals"] == []                 # off by default
    settings.save({"ai_after_prepare": True})
    before = ep.edit_md.read_bytes()
    assert any("They wait in the Assistant" in n for n in run()) and ep.edit_md.read_bytes() == before
    n, props = len(asked), ed.state()["proposals"]
    assert props and {p["why"] for p in props} == {"retake"}
    run()
    assert len(asked) == n                                             # the same clips are not asked about again
    sel = ed._selection(ed._text())
    sel.cut[props[0]["clip"]] |= set(props[0]["words"])
    assert len(ep.kept_retakes(ed._words(), sel.cut)) == len(props) - 1   # already cut
    stale = {**ed._words(), props[0]["clip"]: words("outra coisa.")}
    assert all(p["clip"] != props[0]["clip"] for p in ep.kept_retakes(stale, {}))
    ep.forget_retakes()
    run()
    assert ed.state()["proposals"] == [] and len(asked) == n           # dismissed stays dismissed
    settings.save({"ai_prompts": {"retakes": "Another question about a retake."}})
    run(retakes=False)
    assert len(asked) == n
    run()
    assert len(asked) == 2 * n


def test_a_failed_ai_never_fails_prepare(tmp_path, prepared_guest):
    ep, ed = split_editor(tmp_path, prepared_guest)
    settings.save({"ai_after_prepare": True, "ai_features": {"order": False}})
    notes = ep.prepare(log=lambda m: None, transcriber=FakeTranscriber())
    assert any("não procuradas" in n for n in i18n.localize({"warnings": notes}, "pt-BR")["warnings"])   # no AI here

    def gone(p):
        raise NoAnswer("llm: the local model took too long to answer")
    notes = ep.prepare(log=lambda m: None, transcriber=FakeTranscriber(), ask=gone)
    assert sum("took too long" in str(n) for n in notes) == len(ed.sources)
    ep.retakes_file.write_text('{"001": 3, "002": {"cuts": 1}}')       # a damaged file is no proposals
    assert ed.state()["proposals"] == []
    settings.save({"ai_features": {"retakes": False}})
    assert ep.prepare(log=lambda m: None, transcriber=FakeTranscriber(), ask=gone) is not None and ed.state()["proposals"] == []


def test_the_page_has_the_new_features():
    page = webui.PAGE.read_text()
    assert all(x in page for x in ("data-ai-review", "data-ai-fillers", "function fixesPanel", 'id="sp-ai"', "api/proposals/forget"))
    assert "aif-after" in webui.PAGE.with_name("projects.html").read_text()


def test_a_word_said_twice_is_corrected_only_where_nth_says():
    w = words("a sao joao fica em sao paulo.")
    ask = lambda **k: lambda p: json.dumps([{"line": 1, "heard": "sao", "said": "São", **k}])  # noqa: E731
    assert aiassist.corrections("001", w, ALL(w), ask()) == []
    assert [x["words"] for x in aiassist.corrections("001", w, ALL(w), ask(nth=2))] == [[5]]


def test_a_correction_keeps_the_marks_that_belong_to_it():
    w = words("programo em cisharp, sabe.")
    got = aiassist.corrections("001", w, ALL(w), lambda p: '[{"line": 1, "heard": "cisharp", "said": "C#."}]')
    assert got[0]["text"] == ["C#,"]


def test_prepare_reads_only_what_the_saved_edit_keeps(tmp_path, prepared_guest):
    ep, ed = split_editor(tmp_path, prepared_guest)
    settings.save({"ai_after_prepare": True, "ai_features": {"order": False}})
    w = {"001": words("um dois. tres quatro."), "002": words("cinco seis.")}
    ep.edit_md.write_text(editdoc.write("T", [("001", "Host", w["001"], {0, 1}), ("002", "Guest", w["002"], set())], {"002"}))
    asked = []
    ep.find_retakes(w, log=lambda m: None, ask=lambda p: asked.append(p) or "[]")
    assert len(asked) == 1 and "tres quatro" in asked[0] and "um dois" not in asked[0]


def test_ollama_that_does_not_start_is_a_warning_and_starts_only_when_needed(tmp_path, prepared_guest, monkeypatch):
    ep, ed = split_editor(tmp_path, prepared_guest)
    settings.save({"ai_after_prepare": True, "ai_features": {"order": False}})
    started = []

    def broken(error):
        def ensure(log=print):
            started.append(1)
            raise error
        return ensure
    for e in (i18n.Failed("err.not_running"), OSError("no such file")):
        monkeypatch.setattr(localai, "ensure", broken(e))
        notes = ep.prepare(log=lambda m: None, transcriber=FakeTranscriber())
        assert any("não procuradas" in n for n in i18n.localize({"warnings": notes}, "pt-BR")["warnings"])
    assert len(started) == 2
    ep.prepare(log=lambda m: None, transcriber=FakeTranscriber(), ask=lambda p: "[]")
    ep.prepare(log=lambda m: None, transcriber=FakeTranscriber())
    assert len(started) == 2   # every clip was read already


def test_dismiss_while_prepare_asks_is_kept(tmp_path, prepared_guest):
    ep, ed = split_editor(tmp_path, prepared_guest)
    settings.save({"ai_after_prepare": True, "ai_features": {"order": False}})
    w = {"001": words("um dois.")}
    ep.edit_md.unlink()
    ep.find_retakes(w, log=lambda m: None, ask=lambda p: '[{"line": 1, "why": "retake"}]')
    assert len(ep.kept_retakes(w, {})) == 1
    w["002"] = words("tres quatro.")
    ep.find_retakes(w, log=lambda m: None, ask=lambda p: ep.forget_retakes() or "[]")
    assert ep.kept_retakes(w, {}) == []


def test_accepting_corrections_in_the_page_is_one_undoable_change(tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    page = webui.PAGE.read_text(encoding="utf-8")
    cut = lambda a, b: re.search(rf"^{a}.*?(?=^{b})", page, re.S | re.M)[0]  # noqa: E731
    script = (cut("const wt = ", "const norm") + cut(r"function change\(", "const setCut") + cut("const fixes = ", r"function fixesPanel")
              + cut(r"function acceptFixes\(", r"function namesPanel")) + """
const changed = () => {}, w = t => ({ t });
const S = { order: ['001'], dropped: new Set(), cut: { '001': new Set() }, text: {}, undo: [],
  clips: { '001': { words: ['em', 'quiter', 'e', 'neuiorque'].map(w) } },
  fixes: [{ clip: '001', words: [1], heard: 'quiter', text: ['Cuité'] }, { clip: '001', words: [3], heard: 'neuiorque', text: ['New York'] }] };
const out = [], see = () => out.push([fixes().length, S.undo.length, [0, 1, 2, 3].map(i => wt('001', i)).join(' ')]);
see(); acceptFixes([fixes()[0]]); see(); undo(); see(); acceptFixes(fixes()); see(); undo(); see();
console.log(JSON.stringify(out));
"""
    (tmp_path / "f.js").write_text(script)
    out = json.loads(subprocess.run([node, str(tmp_path / "f.js")], capture_output=True, text=True, check=True).stdout)
    heard = "em quiter e neuiorque"
    assert out == [[2, 0, heard], [1, 1, "em Cuité e neuiorque"], [2, 0, heard], [0, 1, "em Cuité e New York"], [2, 0, heard]]
