import pytest

from podcastifiator import aiassist
from podcastifiator.aiassist import Cut
from podcastifiator.contentorder import Unavailable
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
