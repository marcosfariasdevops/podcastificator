import json

import pytest

from podcastificator import aiassist, contentorder, prompts
from podcastificator.aiassist import Cut
from podcastificator.contentorder import NoAnswer, Unavailable, tokens
from podcastificator.transcribe import Word
from test_editing import words


def test_answer_json_finds_the_json_in_chatter():
    assert aiassist.answer_json("Sure! [1, 2] done") == [1, 2]
    assert aiassist.answer_json('x [{"line": 1}]') == [{"line": 1}]
    assert aiassist.answer_json('ok {"a": 1}') == {"a": 1}
    with pytest.raises(Unavailable):
        aiassist.answer_json("no idea")


def test_sentences_ignore_whisper_segments():
    w = words('one two three. four five? "six." seven', line_every=2)   # segments end mid-sentence
    assert aiassist.sentences(w, set(range(7))) == [[0, 1, 2], [3, 4], [5], [6]]


def test_sentences_struck_words_still_separate_what_is_kept():
    w = words("a b. c - d. e")
    assert aiassist.sentences(w, {0, 2, 3, 4, 5}) == [[0], [2, 4], [5]]   # "b." struck; "-" is no word


def test_sentences_without_punctuation_end_at_long_pauses_and_are_never_unbounded():
    w = [Word(0, 1, "a", 0), Word(1.2, 2, "b", 0), Word(4, 5, "c", 0)]
    assert aiassist.sentences(w, {0, 1, 2}) == [[0, 1], [2]]
    n = aiassist.MAX_WORDS + 10
    long = [Word(i + (0.5 if i >= 20 else 0), i + 0.9 + (0.5 if i >= 20 else 0), "a", 0) for i in range(n)]
    assert [len(s) for s in aiassist.sentences(long, set(range(n)))] == [20, n - 20]   # at its longest pause
    even = [Word(i, i + 0.9, "a", 0) for i in range(1000)]
    got = aiassist.sentences(even, set(range(1000)))
    assert max(map(len, got)) <= aiassist.MAX_WORDS and sum(got, []) == list(range(1000))


def test_sentences_do_not_end_at_an_abbreviation_nor_leave_a_stray_word():
    w = words("O Sr. Silva veio. Oi Dra. Ana.")
    assert aiassist.sentences(w, set(range(7))) == [[0, 1, 2, 3], [4, 5, 6]]
    w = words("Tudo bem, prof? Tudo. O Sr... O Sr. Silva.")
    assert aiassist.sentences(w, set(range(9))) == [[0, 1, 2], [3], [4, 5], [6, 7, 8]]
    n = aiassist.MAX_WORDS + 1
    late = [Word(i + (1 if i == n - 1 else 0), i + 0.9 + (1 if i == n - 1 else 0), "a", 0) for i in range(n)]   # its longest pause is before the last word
    assert min(map(len, aiassist.sentences(late, set(range(n))))) >= aiassist.EDGE


def test_fit_cuts_does_not_count_the_time_of_struck_words():
    w = words("a b c d.")
    cuts, secs, _ = aiassist.fit_cuts([("001", w, {0, 3})], 5, ask=lambda p: "[1]")
    assert cuts[0].words == (0, 3) and secs == pytest.approx(0.8)


def test_retakes_proposes_whole_kept_sentences_and_ignores_bad_entries():
    w, prompts = words("a b. c d. e f."), []

    def ask(p):
        prompts.append(p)
        return '[{"line": 1, "why": "retake"}, {"line": 9}, {"line": 1}, true]'
    assert aiassist.retakes("001", w, set(range(1, 6)), ask) == [Cut("001", (1,), "retake")]
    assert "1. b" in prompts[0] and "3. e f." in prompts[0]
    with pytest.raises(Unavailable):
        aiassist.retakes("001", w, {0}, lambda p: "nope")


def test_retakes_without_kept_words_does_not_ask():
    def ask(p):
        raise AssertionError("asked")
    assert aiassist.retakes("001", words("a b"), set(), ask) == []


def test_fit_cuts_takes_sentences_in_the_models_order_until_the_overage_is_covered():
    w, seen = words("a b. c d. e f."), []
    cuts, secs, _ = aiassist.fit_cuts([("001", w, set(range(6)))], 1.0, ask=lambda p: seen.append(p) or "[3, 1, 2]")
    assert cuts == [Cut("001", (4, 5), "1s"), Cut("001", (0, 1), "1s")] and secs == pytest.approx(1.8)
    assert "1 seconds longer" in seen[0] and "3. (1s) e f." in seen[0]
    assert aiassist.fit_cuts([("001", w, set(range(6)))], 1.0, ask=lambda p: "[99, true]") == ([], 0, [])
    with pytest.raises(Unavailable):
        aiassist.fit_cuts([("001", w, set(range(6)))], 1.0, ask=lambda p: "no")


def test_kept_text_and_episode_text():
    w = words("a b c")
    assert aiassist.kept_text([("Host", w, {0, 2}), ("Guest", w, set())]) == "Host: a c"
    prompts = []

    def ask(p):
        prompts.append(p)
        return '{"title": " Ep ", "description": "D.", "topics": ["a", " ", 3, "b"]}'
    assert aiassist.episode_text("T", "Host: oi", ask) == "# Ep\n\nD.\n\n- a\n- b\n"
    assert "Host: oi" in prompts[0]
    for bad in ('{"title": ""}', "[]"):
        with pytest.raises(Unavailable):
            aiassist.episode_text("T", "x", lambda p: bad)


def test_names_cleans_the_answer_and_new_names_skips_known_ones():
    got = aiassist.names("x", ask=lambda p: '["Xique-Xique", "  Zé da Silva ", "Palmas,PB", 3, "a", ""]')
    assert got == ["Xique-Xique", "Zé da Silva", "Palmas PB"]
    assert aiassist.names("  ", ask=lambda p: pytest.fail("asked")) == []
    with pytest.raises(Unavailable):
        aiassist.names("x", ask=lambda p: '"nope"')
    assert aiassist.new_names(["Cuité", "palmas", "Palmas", "João"], "Cuité, Recife") == ["palmas", "João"]


def test_fit_cuts_asks_a_long_episode_in_parts_that_share_the_overage():
    w, prompts = words("a b. " * 40), []

    def ask(p):
        prompts.append(p)
        numbers = [int(row.split(".")[0]) for row in p.split("\n\n", 1)[1].splitlines()]
        return str([999, 1, *numbers])   # 1 is of the first part only
    cuts, secs, _ = aiassist.fit_cuts([("001", w, set(range(80)))], 9, ask, limit=60)
    assert len(prompts) > 2 and all(tokens(p.split("\n\n", 1)[1]) <= 60 for p in prompts)
    assert 9 <= secs < 11 and len({c.words for c in cuts}) == len(cuts)
    assert max(c.words[0] for c in cuts) > 40   # not all from the start
    prompts.clear()
    aiassist.fit_cuts([("001", w, set(range(80)))], 9, ask)
    assert len(prompts) == 1


def test_fit_cuts_later_parts_make_up_for_one_that_gives_nothing():
    w, n = words("a b. " * 40), []

    def ask(p):
        n.append(0)
        rows = p.split("\n\n", 1)[1].splitlines()
        return "[]" if len(n) == 1 else str([int(r.split(".")[0]) for r in rows])
    assert aiassist.fit_cuts([("001", w, set(range(80)))], 9, ask, limit=60)[1] >= 9


def test_fit_cuts_one_bad_part_does_not_lose_the_others_and_empty_parts_are_skipped():
    w, n = words("a b. " * 40), []

    def ask(p):
        n.append(0)
        rows = p.split("\n\n", 1)[1].splitlines()
        return "sorry" if len(n) == 2 else str([int(r.split(".")[0]) for r in rows])
    cuts, secs, _ = aiassist.fit_cuts([("001", w, set(range(80)))], 9, ask, limit=60)
    assert secs >= 9 and len(n) > 2
    with pytest.raises(Unavailable):   # no part answered
        aiassist.fit_cuts([("001", w, set(range(80)))], 9, lambda p: "sorry", limit=60)
    flat = [Word(i * 0.5, i * 0.5 + (0.4 if i < 20 else 0), "a.", 0) for i in range(80)]   # the last parts last 0 s
    assert aiassist.fit_cuts([("001", flat, set(range(80)))], 9, lambda p: "[]", limit=60) == ([], 0, [])


def test_episode_text_sums_up_a_long_transcript_in_parts_first():
    prompts = []

    def ask(p):
        prompts.append(p)
        return '{"title": "T", "description": "short", "topics": ["x"]}'
    text = "Host: " + "olá mundo " * 100 + "\nGuest: fim"
    seen = []
    assert aiassist.episode_text("E", text, ask, limit=100, on_part=lambda *a: seen.append(a)) == "# T\n\nshort\n\n- x\n"
    bodies = [p.split("\n\n", 1)[1] for p in prompts]
    said = " ".join(b.replace("Host: ", " ") for b in bodies[:-1]).split()
    assert said == text.replace("Host: ", "").split() and all(tokens(b) <= 100 for b in bodies)
    assert all(b.startswith("Host: ") for b in bodies[:-2]) and seen == [(n, len(bodies) - 1) for n in range(1, len(bodies))]
    assert "part 1 of" in prompts[0] and "a summary, part by part," in prompts[-1] and "short x" in bodies[-1]
    with pytest.raises(Unavailable):   # summaries that do not get shorter must not loop for ever
        aiassist.episode_text("E", text, lambda p: json.dumps({"title": "T", "description": "d" * 999, "topics": []}), limit=100)


def test_fit_cuts_says_which_parts_got_no_answer_and_stops_at_a_dead_server():
    w, n = words("a b. " * 40), []

    def ask(p):
        n.append(0)
        if len(n) == 2:
            return "sorry"
        if len(n) == 3:
            raise NoAnswer("llm: the local model took too long to answer")
        return "[1]"
    cuts, _, failed = aiassist.fit_cuts([("001", w, set(range(80)))], 30, ask, limit=60)
    total = failed[0][1]
    assert len(n) == 3 < total and len(cuts) == 1
    assert failed[0] == (2, total, "llm: answer was not valid JSON")
    assert failed[1:] == [(k, total, "llm: the local model took too long to answer") for k in range(3, total + 1)]


def test_a_changed_instruction_replaces_the_default_and_keeps_the_answer_format():
    w, seen = words("a b. c d."), []
    ask = lambda p: seen.append(p) or '["x"]'  # noqa: E731
    text = lambda p: seen.append(p) or '{"title": "T", "description": "", "topics": []}'  # noqa: E731
    aiassist.retakes("001", w, {0, 1}, ask, "MINE")
    aiassist.fit_cuts([("001", w, {0, 1})], 1, ask, instruction="MINE")
    aiassist.names("x", ask, "MINE")
    aiassist.episode_text("Show", "x", text, instruction="MINE")
    order = contentorder.order_prompt([contentorder.Item("001", "Host", "x")], set(), "MINE")
    for feature, p in zip(("retakes", "fitcuts", "names", "eptext", "order"), [*seen, order]):
        assert "MINE" in p and prompts.DEFAULTS[feature] not in p and prompts.ANSWER[feature] in p
    assert "at least 1." in seen[1] and '"Show"' in seen[3]   # what the request itself needs is always said
    assert prompts.DEFAULTS["names"] in prompts.build("names", "", "x")
