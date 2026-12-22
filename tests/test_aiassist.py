import pytest

from podcastificator import aiassist
from podcastificator.aiassist import Cut
from podcastificator.contentorder import Unavailable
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
    n = aiassist.MAX_WORDS + 1
    late = [Word(i + (1 if i == n - 1 else 0), i + 0.9 + (1 if i == n - 1 else 0), "a", 0) for i in range(n)]   # its longest pause is before the last word
    assert min(map(len, aiassist.sentences(late, set(range(n))))) >= aiassist.EDGE


def test_fit_cuts_does_not_count_the_time_of_struck_words():
    w = words("a b c d.")
    cuts, secs = aiassist.fit_cuts([("001", w, {0, 3})], 5, ask=lambda p: "[1]")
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
    cuts, secs = aiassist.fit_cuts([("001", w, set(range(6)))], 1.0, ask=lambda p: seen.append(p) or "[3, 1, 2]")
    assert cuts == [Cut("001", (4, 5), "1s"), Cut("001", (0, 1), "1s")] and secs == pytest.approx(1.8)
    assert "1 seconds longer" in seen[0] and "3. (1s) e f." in seen[0]
    assert aiassist.fit_cuts([("001", w, set(range(6)))], 1.0, ask=lambda p: "[99, true]") == ([], 0)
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
