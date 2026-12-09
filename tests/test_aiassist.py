import pytest

from podcastificator import aiassist
from podcastificator.aiassist import Cut
from podcastificator.contentorder import Unavailable
from test_editing import words


def test_answer_json_finds_the_json_in_chatter():
    assert aiassist.answer_json("Sure! [1, 2] done") == [1, 2]
    assert aiassist.answer_json('x [{"line": 1}]') == [{"line": 1}]
    assert aiassist.answer_json('ok {"a": 1}') == {"a": 1}
    with pytest.raises(Unavailable):
        aiassist.answer_json("no idea")


def test_retakes_proposes_whole_kept_lines_and_ignores_bad_entries():
    w, prompts = words("a b c d e f", line_every=2), []

    def ask(p):
        prompts.append(p)
        return '[{"line": 1, "why": "retake"}, {"line": 9}, {"line": 1}, true]'
    assert aiassist.retakes("001", w, set(range(1, 6)), ask) == [Cut("001", (1,), "retake")]
    assert "1. b" in prompts[0] and "3. e f" in prompts[0]
    with pytest.raises(Unavailable):
        aiassist.retakes("001", w, {0}, lambda p: "nope")


def test_retakes_without_kept_words_does_not_ask():
    def ask(p):
        raise AssertionError("asked")
    assert aiassist.retakes("001", words("a b"), set(), ask) == []


def test_fit_cuts_takes_lines_in_the_models_order_until_the_overage_is_covered():
    w, seen = words("a b c d e f", line_every=2), []
    cuts, secs = aiassist.fit_cuts([("001", w, set(range(6)))], 1.0, ask=lambda p: seen.append(p) or "[3, 1, 2]")
    assert cuts == [Cut("001", (4, 5), "1s"), Cut("001", (0, 1), "1s")] and secs == pytest.approx(1.8)
    assert "1 seconds longer" in seen[0] and "3. (1s) e f" in seen[0]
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
