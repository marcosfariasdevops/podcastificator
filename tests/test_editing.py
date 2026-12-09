"""Edit.md in, cut list out: what the listener will hear."""

from pathlib import Path

from podcastificator import autocut, editdoc
from podcastificator.config import EditSettings
from podcastificator.cutlist import Source, plan
from podcastificator.transcribe import Word

EDIT = EditSettings(gap=0.35, max_pause=0.9, pad=0.06, autocut_phrases=(), edge_window=8)
PHRASES = [r"vou (come[cç]ar|gravar)( (o|a))?( (primeiro|pr[oó]ximo))? ?([aá]udio)?"]


def words(text, line_every=100):
    return [Word(i * 0.5, i * 0.5 + 0.4, " " + t, i // line_every) for i, t in enumerate(text.split())]


def clip(cid, text):
    w = words(text)
    return Source(Path(f"{cid}.wav"), w[-1].end + 0.5, w)


def doc(clips: dict[str, Source], strike=None):
    strike = strike or {}
    return editdoc.write("T", [(cid, "Host", s.words, strike.get(cid, set())) for cid, s in clips.items()])


def heard(cut, clips):
    """Per piece: (clip id, the words whose middle falls inside a kept span)."""
    by_path = {s.path: (cid, s.words) for cid, s in clips.items()}
    out = []
    for p in cut.pieces:
        cid, ws = by_path[p.source]
        out.append((cid, " ".join(w.text.strip() for w in ws
                                  if any(a <= (w.start + w.end) / 2 <= b for a, b in p.spans))))
    return out


def test_autocut_marks_production_talk_at_clip_start():
    w = words("Vou começar o primeiro áudio agora. Bom dia, Ingrid, bom dia a todos")
    assert autocut.suggest(w, PHRASES, edge_window=8) == {0, 1, 2, 3, 4, 5}


def test_autocut_ignores_phrase_in_the_middle_of_a_long_clip():
    w = words("palavra " * 40 + "vou começar o áudio " + "palavra " * 40)
    assert autocut.suggest(w, PHRASES, edge_window=8) == set()


def test_untouched_doc_keeps_everything_except_strikes():
    c = {"004": clip("004", "vou começar agora bom dia a todos")}
    md = doc(c, {"004": {0, 1, 2}})
    assert "~~vou começar agora~~" in md
    cut = plan(md, c, EDIT)
    assert heard(cut, c) == [("004", "bom dia a todos")]
    assert cut.notes == ()


def test_deleting_words_cuts_them_and_typo_fix_keeps_audio():
    c = {"001": clip("001", "bom dia quiter hoje é um ótimo dia")}
    md = doc(c).replace("quiter", "Cuité").replace("hoje é um ", "")
    assert heard(plan(md, c, EDIT), c) == [("001", "bom dia quiter ótimo dia")]


def test_section_order_and_removal():
    c = {"001": clip("001", "um dois"), "002": clip("002", "três quatro"), "003": clip("003", "cinco")}
    head, s1, s2, s3 = doc(c).split("\n## ")
    cut = plan(head + "\n## " + s3 + "\n## " + s1, c, EDIT)     # 003 first, 002 dropped
    assert heard(cut, c) == [("003", "cinco"), ("001", "um dois")]


def test_long_pauses_shrink_and_spans_never_bleed_into_cut_words():
    w = [Word(0.0, 0.5, "a", 0), Word(0.6, 1.0, "b", 0), Word(5.0, 5.5, "c", 0), Word(5.6, 6.0, "d", 0)]
    c = {"001": Source(Path("001.wav"), 7.0, w)}
    cut = plan(doc(c).replace(" d\n", "\n"), c, EditSettings(0.35, 0.8, 0.05, (), 8))
    (piece,) = cut.pieces
    assert piece.duration < 2.5                                  # 4 s pause shrank
    assert piece.spans[-1][1] <= 5.6                             # never bleeds into cut word "d"


def test_duration_counts_gaps_and_bookends_and_flags_overrun():
    c = {"001": clip("001", "um dois"), "002": clip("002", "três")}
    intro, outro = Source(Path("intro.mp3"), 10.0), Source(Path("outro.mp3"), 5.0)
    cut = plan(doc(c), c, EDIT, intro=intro, outro=outro, max_duration=15)
    assert [p.source.name for p in cut.pieces] == ["intro.mp3", "001.wav", "002.wav", "outro.mp3"]
    assert abs(cut.duration - (15.0 + sum(p.duration for p in cut.pieces[1:3]) + 3 * EDIT.gap)) < 1e-9
    assert any(n.startswith("OVER max duration") for n in cut.notes)


def test_retranscribed_clip_and_new_clip_are_flagged():
    c = {"001": clip("001", "bom dia a todos")}
    md = doc(c)
    later = {"001": clip("001", "bom dia a todas"), "002": clip("002", "novo")}
    notes = plan(md, later, EDIT).notes
    assert any("001: transcript changed" in n for n in notes)
    assert any("clip 002 is not in edit.md" in n for n in notes)


def test_edit_md_without_stamps_still_works_silently():
    c = {"001": clip("001", "bom dia")}
    md = "\n".join(line for line in doc(c).splitlines() if "transcripts:" not in line)
    cut = plan(md, c, EDIT)
    assert heard(cut, c) == [("001", "bom dia")] and cut.notes == ()


def _write(c, **kw):
    return editdoc.write("T", [(cid, "Host", s.words, set()) for cid, s in c.items()], **kw)


def test_headings_carry_provenance_comments():
    c = {"001": clip("001", "um dois"), "002": clip("002", "três quatro")}
    md = _write(c, provenance={"001": "timestamp: a.m4a (creation_time ...)"})
    heads = [ln for ln in md.splitlines() if ln.startswith("## ")]
    assert heads[0] == "## 001 · Host · 0:00 <!-- order: timestamp: a.m4a (creation_time ...) -->"
    assert heads[1] == "## 002 · Host · 0:00"


def test_provenance_and_note_do_not_change_what_is_heard():
    c = {"001": clip("001", "um dois"), "002": clip("002", "três quatro"), "003": clip("003", "cinco")}
    prov = {"001": "alternation (guess): a.mp3", "003": "b"}
    plain, noted = _write(c), _write(c, provenance=prov, note="section order was guessed")
    assert plain != noted

    def swapped(md):
        head, s1, s2, s3 = md.split("\n## ")
        return head + "\n## " + s3 + "\n## " + s1 + "\n## " + s2

    for a, b in ((plain, noted), (swapped(plain), swapped(noted))):
        assert heard(plan(a, c, EDIT), c) == heard(plan(b, c, EDIT), c)
        assert plan(b, c, EDIT).notes == plan(a, c, EDIT).notes
        assert editdoc.selection(a, {k: v.words for k, v in c.items()}) == \
            editdoc.selection(b, {k: v.words for k, v in c.items()})
    sel = editdoc.selection(noted, {k: v.words for k, v in c.items()})
    again = editdoc.write_selection("T", sel, {k: ("Host", v.words) for k, v in c.items()}, prov, "n")
    assert "<!-- order: alternation (guess): a.mp3 -->" in again


def test_order_note_is_written_once_below_the_stamps():
    c = {"001": clip("001", "um dois")}
    lines = _write(c, note="section order was guessed").splitlines()
    i = next(n for n, ln in enumerate(lines) if ln.startswith("<!-- transcripts:"))
    assert lines[i + 1] == "<!-- section order was guessed -->"
    assert sum("section order was guessed" in ln for ln in lines) == 1


def test_comment_text_cannot_close_the_comment_early():
    c = {"001": clip("001", "um dois")}
    md = _write(c, provenance={"001": "x --> sneaky"}, note="a --> b")
    head = next(ln for ln in md.splitlines() if ln.startswith("## "))
    assert head.count("-->") == 1 and head.endswith("-->")
    assert "<!-- a -> b -->" in md
    assert heard(plan(md, c, EDIT), c) == [("001", "um dois")]
