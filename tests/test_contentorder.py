import json
import random
from itertools import permutations

import pytest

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


TALK = [
    Item("h1", "Host", "Bom dia, ouvinte, começa mais um programa. Seja bem -vindo, doutor"),
    Item("h2", "Host", "Quais são os sintomas da doença"),
    Item("g1", "Guest", "Bom dia a todos, eu sou médico"),
    Item("h3", "Host", "E a partir de que idade fazer o exame"),
    Item("g2", "Guest", "Os sintomas aparecem tarde, a doença é silenciosa"),
    Item("h4", "Host", "Esse foi mais um programa, tchau"),
    Item("g3", "Guest", "O exame é anual a partir dessa idade, cinquenta anos"),
]
PLAYED = ["h1", "g1", "h2", "g2", "h3", "g3", "h4"]


def test_heuristic_puts_each_answer_after_the_question_it_shares_words_with():
    ids = {i.clip_id for i in TALK}
    for shift in range(len(TALK)):
        order = heuristic(TALK[shift:] + TALK[:shift], ids, host="Host")
        assert order[:2] == ["h1", "g1"] and order[-1] == "h4"
        assert order.index("g2") == order.index("h2") + 1 and order.index("g3") == order.index("h3") + 1


def test_sequenced_clips_keep_the_order_within_their_speaker():
    ids = {i.clip_id for i in TALK}
    assert heuristic(TALK, ids, ids) == PLAYED


def test_a_guest_who_greets_more_than_the_host_does_not_open_the_show():
    items = [Item("h1", "Host", "Bom dia, ouvinte, começa mais um programa"), *TALK[1:2],
             Item("g1", "Guest", "Olá, bom dia a todos, eu sou médico"), *TALK[3:]]
    ids = {i.clip_id for i in items}
    assert heuristic(items, ids, ids, "Host") == PLAYED
    assert heuristic(items, ids, host="Host")[:2] == ["h1", "g1"]


def test_a_guest_greeting_back_does_not_play_before_the_question():
    items = [Item("h1", "Host", "Começa agora mais um programa sobre foguetes"), Item("g1", "Guest", "Olá, Ana, obrigado pelo convite"),
             Item("h2", "Host", "Como nasceu a ideia da pesquisa"), Item("g2", "Guest", "A ideia da pesquisa nasceu na escola"),
             Item("h3", "Host", "Qual o próximo passo do projeto"), Item("g3", "Guest", "O próximo passo do projeto é o teste")]
    ids = {i.clip_id for i in items}
    assert heuristic(items, ids, ids, "Host") == ["h1", "g1", "h2", "g2", "h3", "g3"]


def test_a_guest_with_a_long_goodbye_does_not_close_the_show():
    items = [*TALK[:6], Item("g3", "Guest", "O exame é anual a partir dessa idade. Muito obrigado, um abraço a todos, tchau")]
    ids = {i.clip_id for i in items}
    assert heuristic(items, ids, ids, "Host") == PLAYED


def test_merging_sequences_finds_the_best_total():
    rnd = random.Random(0)
    words = ["bom dia", "tchau", "obrigado", "exame", "foguete", "escola", "idade", "projeto", "o que acha?"]
    for _ in range(100):
        items = [Item(f"{s}{n}", s, " ".join(rnd.choices(words, k=4))) for s in "AB" for n in range(3)]
        ids, sc = [i.clip_id for i in items], contentorder._Scorer(items, "A")
        in_turn = [p for p in permutations(ids) if all([c for c in p if c[0] == s] == [f"{s}{n}" for n in range(3)] for s in "AB")]
        assert abs(sc.total(contentorder._merge(ids, set(ids), sc)) - max(sc.total(list(p)) for p in in_turn)) < 1e-9


def test_sequenced_clips_allow_two_in_a_row_from_one_speaker():
    """The host opens and asks right away: the first answer goes after the question, not after the opening."""
    items = [Item("001", "Host", "Bom dia, ouvinte, começa o programa"), Item("002", "Guest", "O foguete nasceu numa aula de biologia"),
             Item("003", "Host", "Como nasceu o foguete na aula"), Item("004", "Guest", "Plantar árvores na caatinga seca"),
             Item("005", "Host", "Por que plantar árvores na caatinga"), Item("006", "Host", "Esse foi mais um programa, tchau")]
    ids = {i.clip_id for i in items}
    assert heuristic(items, ids, ids) == ["001", "003", "002", "005", "004", "006"]


def test_sequenced_clips_leave_a_fixed_clip_in_its_slot():
    ids = {i.clip_id for i in TALK} - {"h3"}
    order = heuristic(TALK, ids, ids)
    assert order[3] == "h3" and sorted(order) == sorted(PLAYED)
    assert [c for c in order if c in {"h1", "h2", "h4"}] == ["h1", "h2", "h4"]


def test_heuristic_handles_one_clip_and_silent_clips():
    assert heuristic([Item("001", "A", "")], {"001"}) == ["001"]
    assert heuristic([], set()) == []
    silent = [Item("001", "A", ""), Item("002", "B", ""), Item("003", "A", "")]
    assert heuristic(silent, {"001", "002", "003"}) == ["001", "002", "003"]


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


def test_ollama_gets_a_context_that_holds_the_prompt_and_its_answer(monkeypatch):
    sent = []

    class Answer(Tags):
        def read(self, *a):
            return b'{"message": {"content": "[]"}}'

    def urlopen(req, timeout):
        sent.append(json.loads(req.data)["options"]["num_ctx"])
        return Answer([])
    monkeypatch.setattr(contentorder.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(contentorder, "OLLAMA", "http://127.0.0.1:1")
    limit = contentorder.prompt_limit()
    for prompt in ("hi", "ab " * 4_000, "ab " * limit, "1. (1s) Sim.\n" * (limit // 9)):
        contentorder.default_ask(prompt)
    assert sent == [4096, 8192, 16384, 16384]
    with pytest.raises(contentorder.Unavailable, match="too long for the local model"):
        contentorder.default_ask("ab " * 16_000)
    assert len(sent) == 4   # refused before asking, not cut short by Ollama


def test_an_episode_too_long_for_the_order_check_says_so():
    from podcastificator import aiprovider
    p = propose(ITEMS, {"001"}, ask=lambda prompt: contentorder._num_ctx(prompt + "ab " * 16_000))
    assert "llm" not in p.orders
    assert aiprovider.reason_text(p.unavailable["llm"], "pt-BR") == "llm: a transcrição é longa demais para o modelo local"
    aiprovider.save("anthropic")
    assert contentorder.prompt_limit() is None   # a cloud provider gets the whole transcript


def test_tokens_are_counted_on_the_high_side_for_numbers_and_underscores():
    assert contentorder.tokens("1234") == 4 and contentorder.tokens("a_b") == 3 and contentorder.tokens("snake_case_name") > 4
    assert contentorder.tokens("abcdefghijklmnop²") == 6 and contentorder.tokens("²") == 1


def test_a_slow_or_missing_server_is_told_from_a_bad_answer(monkeypatch):
    monkeypatch.setattr(contentorder, "OLLAMA", "http://127.0.0.1:1")
    for error, text in ((TimeoutError(), "took too long"), (contentorder.urllib.request.URLError(TimeoutError()), "took too long"),
                        (ConnectionRefusedError(), "ConnectionRefusedError")):
        def urlopen(*a, **k):
            raise error
        monkeypatch.setattr(contentorder.urllib.request, "urlopen", urlopen)
        with pytest.raises(contentorder.NoAnswer, match=text):
            contentorder.default_ask("hi")
    monkeypatch.setattr(contentorder.urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(
        contentorder.urllib.error.HTTPError("http://x", 500, "no", {}, None)))
    with pytest.raises(contentorder.Unavailable) as e:   # it answered, so the next prompt is still asked
        contentorder.default_ask("hi")
    assert not isinstance(e.value, contentorder.NoAnswer)
