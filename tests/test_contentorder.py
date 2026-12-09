import json

from podcastificator import contentorder
from podcastificator.contentorder import Item, propose, heuristic

REAL_UNAVAILABLE = contentorder.llm_unavailable   # conftest swaps it out per test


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


def test_llm_order_is_used_when_ask_answers():
    prompts = []

    def ask(prompt):
        prompts.append(prompt)
        return 'Sure: ["003", "001", "002"]'

    p = propose(ITEMS, {"001", "002", "003"}, ask=ask)
    assert p.orders["llm"] == ["003", "001", "002"]
    assert "heuristic" in p.orders and not p.unavailable
    assert all(i.text in prompts[0] for i in ITEMS)


class Tags:
    def __init__(self, names):
        self.body = json.dumps({"models": [{"name": n} for n in names]}).encode()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def read(self, *a):
        return self.body


def test_llm_without_ollama_is_unavailable_and_never_asked(monkeypatch):
    monkeypatch.setattr(contentorder, "llm_unavailable", REAL_UNAVAILABLE)
    monkeypatch.setattr(contentorder, "OLLAMA", "http://127.0.0.1:1")
    def down(*a, **k):
        raise OSError("refused")

    monkeypatch.setattr(contentorder.urllib.request, "urlopen", down)
    monkeypatch.setattr(contentorder, "_ollama_ask", lambda p: (_ for _ in ()).throw(AssertionError("asked")))
    p = propose(ITEMS, {"001", "002"})
    assert p.unavailable["llm"] == "ollama not running (ollama serve)"
    assert "llm" not in p.orders


def test_llm_model_not_pulled_is_unavailable(monkeypatch):
    monkeypatch.setattr(contentorder, "llm_unavailable", REAL_UNAVAILABLE)
    monkeypatch.setattr(contentorder, "OLLAMA", "http://127.0.0.1:1")
    monkeypatch.setattr(contentorder.urllib.request, "urlopen", lambda *a, **k: Tags(["qwen3:4b"]))
    assert propose(ITEMS, {"001"}).unavailable["llm"] == f"model not pulled (ollama pull {contentorder.MODEL})"
    monkeypatch.setattr(contentorder.urllib.request, "urlopen", lambda *a, **k: Tags([contentorder.MODEL]))
    assert contentorder.llm_unavailable() is None


def test_llm_bad_answer_falls_back_to_heuristic_only():
    for answer in ('["001", "002"]', '["001", "001", "002"]', "no json", '["002", "001", "003"]'):
        p = propose(ITEMS, {"002", "003"}, ask=lambda _p, a=answer: a)
        assert "llm" not in p.orders, answer
        assert p.unavailable["llm"] == "llm: answer was not a valid order"
        assert "heuristic" in p.orders
