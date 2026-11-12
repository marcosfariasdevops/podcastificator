import importlib.util

from podcastifiator import contentorder
from podcastifiator.contentorder import Item, propose, heuristic


def test_heuristic_puts_greeting_first_and_goodbye_last():
    items = [
        Item("001", "A", "isso foi tudo, obrigado e tchau"),
        Item("002", "B", "Olá pessoal, bom dia"),
        Item("003", "A", "então vamos falar do tema"),
    ]
    order = heuristic(items, {"001", "002", "003"})
    assert order[0] == "002" and order[-1] == "001"


def test_heuristic_keeps_fixed_clips_in_place():
    items = [Item("001", "A", "oi"), Item("002", "B", "tchau"), Item("003", "A", "meio"), Item("004", "B", "x")]
    order = heuristic(items, {"002", "003"})
    assert order[0] == "001" and order[3] == "004"
    assert sorted(order) == ["001", "002", "003", "004"]


def test_heuristic_prefers_an_answer_after_a_question():
    items = [Item("001", "A", "o que acha?"), Item("002", "A", "mais uma coisa"), Item("003", "B", "acho bom")]
    order = heuristic(items, {"002", "003"})
    assert order == ["001", "003", "002"]


ITEMS = [Item("001", "A", "alpha text"), Item("002", "B", "beta text"), Item("003", "A", "gamma text")]


def test_claude_order_is_used_when_ask_answers():
    prompts = []

    def ask(prompt):
        prompts.append(prompt)
        return 'Sure: ["003", "001", "002"]'

    p = propose(ITEMS, {"001", "002", "003"}, ask=ask)
    assert p.orders["claude"] == ["003", "001", "002"]
    assert "heuristic" in p.orders and not p.unavailable
    assert all(i.text in prompts[0] for i in ITEMS)


def test_claude_without_key_is_unavailable_and_never_called(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    def boom(prompt):
        raise AssertionError("network seam called")

    monkeypatch.setattr(contentorder, "_anthropic_ask", boom)
    p = propose(ITEMS, {"001", "002"})
    assert p.unavailable["claude"] == "no API key"
    assert "claude" not in p.orders


def test_claude_missing_package_is_unavailable(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    real = importlib.util.find_spec
    monkeypatch.setattr(
        contentorder.importlib.util, "find_spec", lambda name, *a: None if name == "anthropic" else real(name, *a)
    )
    p = propose(ITEMS, {"001", "002"})
    assert p.unavailable["claude"] == "anthropic not installed (uv sync --extra llm)"


def test_claude_bad_answer_falls_back_to_heuristic_only():
    for answer in ('["001", "002"]', '["001", "001", "002"]', "no json", '["002", "001", "003"]'):
        p = propose(ITEMS, {"002", "003"}, ask=lambda _p, a=answer: a)
        assert "claude" not in p.orders, answer
        assert p.unavailable["claude"] == "claude: answer was not a valid order"
        assert "heuristic" in p.orders
