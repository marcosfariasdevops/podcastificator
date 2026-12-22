"""The AI provider: settings in ai.yaml, the cloud asks (on fake SDK clients), and the routing in contentorder."""

import stat
from types import SimpleNamespace as NS

import anthropic
import httpx2
import openai
import pytest

from podcastificator import aiprovider, contentorder, localai

REAL_UNAVAILABLE = contentorder.llm_unavailable   # conftest swaps it out per test


class FakeClaude:
    def __init__(self, text="[\"002\", \"001\"]", stop="end_turn", error=None):
        self.calls, self.text, self.stop, self.error = [], text, stop, error
        self.messages = NS(create=self.create)
        self.beta = NS(messages=NS(create=self.create))
        self.models = NS(list=lambda: [NS(id="claude-opus-5-5"), NS(id="claude-haiku-5-5")])

    def create(self, **kw):
        self.calls.append(kw)
        if self.error:
            raise self.error
        return NS(stop_reason=self.stop, content=[NS(type="thinking", thinking=""), NS(type="text", text=self.text)])


class FakeOpenAI:
    def __init__(self):
        self.calls = []
        self.chat = NS(completions=NS(create=self.create))

    def create(self, **kw):
        self.calls.append(kw)
        return NS(choices=[NS(message=NS(content="hello"))])


def test_the_local_model_is_the_default():
    assert aiprovider.provider() == "ollama"
    assert contentorder.model_label() == contentorder.MODEL


def test_save_keeps_the_key_private_and_status_never_shows_it():
    aiprovider.save("anthropic", {"anthropic": "claude-opus-5-5"}, {"anthropic": "sk-ant-secret"})
    assert stat.S_IMODE(aiprovider.SETTINGS.stat().st_mode) == 0o600
    assert aiprovider.provider() == "anthropic" and aiprovider.api_key("anthropic") == "sk-ant-secret"
    s = aiprovider.status()
    assert "sk-ant-secret" not in repr(s)
    assert s["cloud"]["anthropic"] == {"model": "claude-opus-5-5", "env": False, "envName": "ANTHROPIC_API_KEY",
                                       "saved": True, "unavailable": None}
    aiprovider.save("anthropic", keys={"anthropic": None})      # left out: kept
    assert aiprovider.api_key("anthropic") == "sk-ant-secret"
    aiprovider.save("anthropic", keys={"anthropic": ""})        # emptied: removed
    assert aiprovider.api_key("anthropic") == ""
    with pytest.raises(ValueError):
        aiprovider.save("gemini")


def test_a_key_in_the_environment_wins(monkeypatch):
    aiprovider.save("openai", {"openai": "some-model"}, {"openai": "saved"})
    monkeypatch.setenv("OPENAI_API_KEY", "from-env")
    assert aiprovider.api_key("openai") == "from-env" and aiprovider.status()["cloud"]["openai"]["env"]


def test_a_cloud_provider_says_what_is_missing():
    aiprovider.save("openai")
    assert aiprovider.unavailable() == "no OpenAI API key (set OPENAI_API_KEY or add one under Settings)"
    aiprovider.save("openai", keys={"openai": "k"})
    assert aiprovider.unavailable() == "no OpenAI API model chosen (pick one under Settings)"
    assert REAL_UNAVAILABLE() == aiprovider.unavailable()        # contentorder asks the provider, not Ollama
    with pytest.raises(contentorder.Unavailable, match="no OpenAI API model"):
        contentorder.default_ask("hi")


def test_claude_answers_with_its_text_and_server_side_fallbacks(monkeypatch):
    aiprovider.save("anthropic", keys={"anthropic": "k"})
    fake = FakeClaude()
    monkeypatch.setattr(aiprovider, "_client", lambda p: fake)
    items = [contentorder.Item("001", "Host", "tchau"), contentorder.Item("002", "Host", "bom dia")]
    assert contentorder.llm(items, {"001", "002"}, contentorder.default_ask) == ["002", "001"]
    call = fake.calls[0]
    assert call["model"] == "claude-opus-5-5" and call["fallbacks"] == "default"
    assert call["betas"] == ["server-side-fallback-2026-07-01"] and "temperature" not in call


def test_a_claude_model_without_fallbacks_is_asked_plainly(monkeypatch):
    aiprovider.save("anthropic", {"anthropic": "claude-haiku-5-5"}, {"anthropic": "k"})
    fake = FakeClaude(text="ok")
    monkeypatch.setattr(aiprovider, "_client", lambda p: fake)
    assert aiprovider.ask("hi") == "ok" and "fallbacks" not in fake.calls[0]


def test_a_refusal_or_a_refused_key_is_unavailable(monkeypatch):
    aiprovider.save("anthropic", keys={"anthropic": "k"})
    monkeypatch.setattr(aiprovider, "_client", lambda p: FakeClaude(stop="refusal"))
    with pytest.raises(contentorder.Unavailable, match="declined"):
        aiprovider.ask("hi")
    resp = httpx2.Response(401, request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages"))
    err = anthropic.AuthenticationError("bad key", response=resp, body=None)
    monkeypatch.setattr(aiprovider, "_client", lambda p: FakeClaude(error=err))
    with pytest.raises(contentorder.Unavailable, match="refused the API key") as e:
        aiprovider.ask("hi")
    assert not isinstance(e.value, aiprovider.NoAnswer)
    slow = anthropic.APITimeoutError(request=resp.request)   # gone or too slow: the job does not ask for more
    monkeypatch.setattr(aiprovider, "_client", lambda p: FakeClaude(error=slow))
    with pytest.raises(aiprovider.NoAnswer, match="cannot reach"):
        aiprovider.ask("hi")


def test_openai_answers_with_the_chosen_model(monkeypatch):
    aiprovider.save("openai", {"openai": "gpt-test"}, {"openai": "k"})
    fake = FakeOpenAI()
    monkeypatch.setattr(aiprovider, "_client", lambda p: fake)
    assert contentorder.default_ask("hi") == "hello"
    assert fake.calls == [{"model": "gpt-test", "messages": [{"role": "user", "content": "hi"}]}]
    assert contentorder.model_label() == "gpt-test"


def test_opencode_answers_through_its_openai_endpoint(monkeypatch):
    aiprovider.save("opencode", {"opencode": "kimi-k3"}, {"opencode": "k"}, base_url="http://other.example/v1")
    assert str(aiprovider._client("opencode").base_url) == "https://opencode.ai/inference/openai/v1/"   # not OpenAI's URL
    fake = FakeOpenAI()
    monkeypatch.setattr(aiprovider, "_client", lambda p: fake)
    assert contentorder.default_ask("hi") == "hello" and fake.calls[0]["model"] == "kimi-k3"


def _opencode_server(monkeypatch, status, body, headers=None):
    """The real client on a transport that answers every request with body; the requests it got."""
    seen = []

    def answer(request):
        seen.append(request)
        return httpx2.Response(status, json=body, headers=headers)
    real = openai.DefaultHttpxClient
    monkeypatch.setattr(openai, "DefaultHttpxClient", lambda **kw: real(transport=httpx2.MockTransport(answer), **kw))
    return seen


def test_opencode_lists_the_paid_chat_models_the_account_has_enabled(monkeypatch):
    def entry(name, **more):
        return {"id": name, "object": "model", "created": 1, "owned_by": "opencode", **more}

    def cost(i, o):
        return {"text": {"input": {"price": i}, "output": {"price": o}}}
    seen = _opencode_server(monkeypatch, 200, {"object": "list", "data": [
        entry("kimi-k3", type="chat", cost=cost(3, 15)), entry("big-pickle", type="chat", cost=cost(0, 0)),
        entry("bge-m3", type="embedding", cost=cost(0.01, 0)), entry("only-an-id"),
        entry("claude-opus-5-5", type="chat", cost=cost(5, 25))]})
    aiprovider.save("opencode", keys={"opencode": "k"})
    assert aiprovider.models("opencode") == ["claude-opus-5-5", "kimi-k3", "only-an-id"]
    assert str(seen[0].url) == "https://opencode.ai/inference/v1/models"
    assert seen[0].headers["authorization"] == "Bearer k"        # without the key it would list every public model


def test_opencode_says_when_it_refuses_the_key(monkeypatch):
    _opencode_server(monkeypatch, 401, {"error": {"type": "authentication_error", "message": "Invalid credential"}})
    aiprovider.save("opencode", {"opencode": "kimi-k3"}, {"opencode": "k"})
    with pytest.raises(contentorder.Unavailable, match="OpenCode API refused the API key"):
        aiprovider.models("opencode")
    with pytest.raises(contentorder.Unavailable, match="OpenCode API refused the API key"):
        aiprovider.ask("hi")


def test_opencode_gets_nothing_the_environment_sets_for_openai(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "openai-secret")
    monkeypatch.setenv("OPENAI_ORG_ID", "org-secret")
    monkeypatch.setenv("OPENAI_PROJECT_ID", "proj-secret")
    monkeypatch.setenv("OPENAI_CUSTOM_HEADERS", "Authorization: Bearer other-secret\nX-Gateway-Token: gateway-secret")
    aiprovider.save("opencode", {"opencode": "kimi-k3"}, {"opencode": "k"})
    seen = _opencode_server(monkeypatch, 200, {"object": "list", "data": [], "id": "1", "created": 1, "model": "kimi-k3",
                                               "choices": [{"index": 0, "finish_reason": "stop",
                                                            "message": {"role": "assistant", "content": "hello"}}]})
    assert aiprovider.models("opencode") == [] and aiprovider.ask("hi") == "hello"
    assert [r.url.path for r in seen] == ["/inference/v1/models", "/inference/openai/v1/chat/completions"]
    for r in seen:
        assert r.headers["authorization"] == "Bearer k" and "secret" not in repr(r.headers.raw)


@pytest.mark.parametrize("call", [lambda: aiprovider.models("opencode"), lambda: aiprovider.ask("hi")])
def test_a_redirect_does_not_take_the_opencode_key_elsewhere(monkeypatch, call):
    seen = _opencode_server(monkeypatch, 307, {}, {"location": "https://other.example/v1"})
    aiprovider.save("opencode", {"opencode": "kimi-k3"}, {"opencode": "k"})
    with pytest.raises(contentorder.Unavailable, match=r"OpenCode API error \(307\)"):
        call()
    assert [r.url.host for r in seen] == ["opencode.ai"]


@pytest.mark.parametrize("status, call, reason, pt", [
    (403, lambda: aiprovider.models("opencode"), "OpenCode API key cannot list models (it needs the Models › Read permission)",
     "a chave de OpenCode API não pode listar os modelos (ela precisa da permissão Models › Read)"),
    (403, lambda: aiprovider.ask("hi"), "OpenCode API key lacks access to this model",
     "a chave de OpenCode API não tem acesso a este modelo"),
    (402, lambda: aiprovider.ask("hi"), "OpenCode API account is out of credits", "a conta de OpenCode API está sem créditos"),
])
def test_opencode_says_why_it_cannot_answer(monkeypatch, status, call, reason, pt):
    _opencode_server(monkeypatch, status, {"error": {"message": "no"}})
    aiprovider.save("opencode", {"opencode": "kimi-k3"}, {"opencode": "k"})
    with pytest.raises(contentorder.Unavailable) as e:
        call()
    assert str(e.value) == f"llm: {reason}" and aiprovider.reason_text(reason, "pt-BR") == pt


def test_ensure_starts_no_ollama_for_a_cloud_provider(monkeypatch):
    aiprovider.save("anthropic", keys={"anthropic": "k"})
    monkeypatch.setattr(contentorder, "llm_unavailable", REAL_UNAVAILABLE)
    monkeypatch.setattr(localai, "serve", lambda log=print: pytest.fail("started ollama"))
    assert localai.ensure() is None


def test_models_lists_what_the_key_can_use(monkeypatch):
    aiprovider.save("anthropic", keys={"anthropic": "k"})
    monkeypatch.setattr(aiprovider, "_client", lambda p: FakeClaude())
    assert aiprovider.models("anthropic") == ["claude-opus-5-5", "claude-haiku-5-5"]
    with pytest.raises(contentorder.Unavailable, match="no OpenAI API key"):
        aiprovider.models("openai")
