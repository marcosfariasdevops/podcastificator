from podcastifiator import autocut, editdoc, render
from podcastifiator.transcribe import Word


def words(text, line_every=100):
    return [Word(i * 0.5, i * 0.5 + 0.4, " " + t, i // line_every) for i, t in enumerate(text.split())]


PHRASES = [r"vou (come[cç]ar|gravar)( (o|a))?( (primeiro|pr[oó]ximo))? ?([aá]udio)?"]


def test_autocut_marks_production_talk_at_clip_start():
    w = words("Vou começar o primeiro áudio agora. Bom dia, Ingrid, bom dia a todos")
    assert autocut.suggest(w, PHRASES, edge_window=8) == {0, 1, 2, 3, 4, 5}


def test_autocut_ignores_phrase_in_the_middle_of_a_long_clip():
    w = words("palavra " * 40 + "vou começar o áudio " + "palavra " * 40)
    assert autocut.suggest(w, PHRASES, edge_window=8) == set()


def test_roundtrip_untouched_doc_keeps_everything_except_strikes():
    w = words("vou começar agora bom dia a todos")
    doc = editdoc.write("T", [("004", "Guest", w, {0, 1, 2})])
    assert "~~vou começar agora~~" in doc
    (e,) = editdoc.read(doc, {"004": w})
    assert e.keep == [3, 4, 5, 6]


def test_deleting_words_cuts_them_and_typo_fix_keeps_audio():
    w = words("bom dia quiter hoje é um ótimo dia")
    doc = editdoc.write("T", [("001", "Host", w, set())])
    doc = doc.replace("quiter", "Cuité").replace("hoje é um ", "")
    (e,) = editdoc.read(doc, {"001": w})
    assert e.keep == [0, 1, 2, 6, 7]


def test_section_order_and_removal():
    a, b, c = words("um dois"), words("três quatro"), words("cinco")
    doc = editdoc.write("T", [("001", "Host", a, set()), ("002", "Guest", b, set()), ("003", "Host", c, set())])
    s1, s2, s3 = doc.split("\n## ")[1:]
    doc = doc.split("\n## ")[0] + "\n## " + s3 + "\n## " + s1        # 003 first, 002 dropped
    assert [e.clip_id for e in editdoc.read(doc, {"001": a, "002": b, "003": c})] == ["003", "001"]


def test_spans_shorten_long_pauses_and_skip_cut_words():
    w = [Word(0.0, 0.5, "a", 0), Word(0.6, 1.0, "b", 0), Word(5.0, 5.5, "c", 0), Word(5.6, 6.0, "d", 0)]
    sp = render.spans(w, [0, 1, 2], pad=0.05, max_pause=0.8, clip_len=7.0)
    assert len(sp) == 2
    assert sum(b - a for a, b in sp) < 2.5                       # 4 s pause shrank
    assert sp[-1][1] <= 5.6                                      # never bleeds into cut word "d"
