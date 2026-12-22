"""Which model the AI features ask: the local Ollama one (see contentorder and localai) or a cloud API.

The settings live in ai.yaml in the XDG config folder, beside formats/: provider (ollama, anthropic, openai,
opencode), the model for each cloud provider, its API key, and a base URL for an OpenAI-compatible server. An API key
in the environment (ANTHROPIC_API_KEY, OPENAI_API_KEY, OPENCODE_API_KEY) wins over a saved one; PODCASTIFICATOR_AI
picks the provider.
With a cloud provider, the transcripts the AI features read go to that provider; with Ollama they stay local.
Every ask raises Unavailable with a short reason when the provider cannot answer, as the Ollama one does.
"""

from __future__ import annotations

import os
import re
from functools import cache
from pathlib import Path

import yaml

from . import i18n

SETTINGS = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "podcastificator" / "ai.yaml"
PROVIDERS = {"ollama": "Local (Ollama)", "anthropic": "Claude (Anthropic API)", "openai": "OpenAI API",
             "opencode": "OpenCode API"}
CLOUD = ("anthropic", "openai", "opencode")
ENV_KEY = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY", "opencode": "OPENCODE_API_KEY"}
SDK = {"anthropic": "anthropic", "openai": "openai", "opencode": "openai"}   # the package that speaks to each one
# OpenCode Console, paid from the account's credits: every text model answers on Chat Completions, whatever its own
# protocol is. OpenCode Go has another URL and is not used: it is limited to coding agents.
OPENCODE = "https://opencode.ai/inference"
DEFAULT_MODEL = {"anthropic": "claude-opus-5-5"}
# Claude models that take server-side fallbacks: a declined request is answered by another model in the same call
FALLBACKS = {"claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5"}
TIMEOUT = 600   # seconds: fit_cuts and the episode text send every transcript


class Unavailable(RuntimeError):
    pass


class NoAnswer(Unavailable):
    """The server is gone or too slow, so asking it for more is no use (another bad answer may be worth it)."""


def load() -> dict:
    try:
        data = yaml.safe_load(SETTINGS.read_text())
    except (OSError, yaml.YAMLError):
        return {}
    return data if isinstance(data, dict) else {}


def save(provider: str, models: dict | None = None, keys: dict | None = None, base_url: str | None = None) -> None:
    """Write ai.yaml (readable only by the user, since it can hold API keys). A key given as "" removes the saved
    one; a key left out keeps it. Raises ValueError for an unknown provider."""
    if provider not in PROVIDERS:
        raise i18n.Invalid("err.unknown_provider", value=repr(provider), choices=", ".join(PROVIDERS))
    data = load()
    data["provider"] = provider
    for p, m in (models or {}).items():
        if p in CLOUD:
            data.setdefault("models", {})[p] = str(m).strip()
    for p, k in (keys or {}).items():
        if p in CLOUD and k is not None:
            if str(k).strip():
                data.setdefault("keys", {})[p] = str(k).strip()
            else:
                data.get("keys", {}).pop(p, None)
    if base_url is not None:
        data["openai_base_url"] = base_url.strip()
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    tmp = SETTINGS.with_suffix(".tmp")
    tmp.touch(mode=0o600)
    tmp.chmod(0o600)
    tmp.write_text(yaml.safe_dump(data, sort_keys=False))
    tmp.replace(SETTINGS)


def provider() -> str:
    p = os.environ.get("PODCASTIFICATOR_AI") or load().get("provider") or "ollama"
    return p if p in PROVIDERS else "ollama"


def model(p: str | None = None) -> str:
    p = p or provider()
    return (load().get("models") or {}).get(p) or os.environ.get("PODCASTIFICATOR_AI_MODEL") or DEFAULT_MODEL.get(p, "")


def api_key(p: str) -> str:
    return os.environ.get(ENV_KEY[p]) or (load().get("keys") or {}).get(p) or ""


def base_url() -> str | None:
    return load().get("openai_base_url") or os.environ.get("OPENAI_BASE_URL") or None


def unavailable(p: str | None = None) -> str | None:
    """Why the cloud provider p cannot be asked (no key, no model), None when it can."""
    p = p or provider()
    if not api_key(p):
        return f"no {PROVIDERS[p]} key (set {ENV_KEY[p]} or add one under Settings)"
    if not model(p):
        return f"no {PROVIDERS[p]} model chosen (pick one under Settings)"
    return None


def status() -> dict:
    """The settings as the Settings page shows them: never the keys, only where each comes from."""
    data = load()
    return {"provider": provider(), "providers": PROVIDERS, "baseUrl": data.get("openai_base_url") or "",
            "cloud": {p: {"model": model(p), "env": bool(os.environ.get(ENV_KEY[p])), "envName": ENV_KEY[p],
                          "saved": bool((data.get("keys") or {}).get(p)), "unavailable": reason_text(unavailable(p))}
                      for p in CLOUD}}


# The reasons the AI is not available, as catalogue keys: contentorder, localai and this module word them in English
# (they are also compared and logged), and reason_text() words one for the page in the language in use.
REASONS = ("status.ollama_not_running", "status.ollama_unreachable", "status.model_not_pulled", "status.no_key",
           "status.no_model", "status.ai_off", "status.key_refused", "status.key_no_access", "status.no_such_model",
           "status.rate_limit", "status.api_error_code", "status.api_error", "status.cannot_reach_provider",
           "status.declined", "status.too_long", "status.timeout", "status.no_topics", "status.topics_count", "status.topics_few",
           "status.key_no_list", "status.no_credits")


@cache
def _reason_patterns() -> list[tuple[str, re.Pattern]]:
    """Each REASONS key with the regular expression its English text makes: a {placeholder} matches anything."""
    english = i18n.catalogue(i18n.DEFAULT)
    return [(key, re.compile(re.sub(r"\\\{(\w+)\\\}", r"(?P<\1>.+?)", re.escape(english[key])))) for key in REASONS]


def reason_text(reason: str | None, lang: str | None = None) -> str | None:
    """The English reason the AI is not available (unavailable(), contentorder, localai.ensure, an Unavailable's text) in
    the language in use; a "llm: " prefix is kept, and a text that is no known reason (a status code, an exception
    class) stays as it is."""
    if not reason:
        return reason
    prefix = "llm: " if reason.startswith("llm: ") else ""
    for key, rx in _reason_patterns():
        if m := rx.fullmatch(reason[len(prefix):]):
            return prefix + i18n.t(key, lang, **m.groupdict())
    if isinstance(note := i18n.recognize(reason), i18n.Note):   # the sorting reasons of autoorder
        return note.message(lang)
    return reason


def _opencode_headers(request) -> None:
    """Send OpenCode only its own key and what the request needs: the OpenAI SDK also adds what the environment sets for
    OpenAI (OPENAI_ORG_ID, OPENAI_PROJECT_ID, OPENAI_CUSTOM_HEADERS, which can hold another provider's token)."""
    needed = ("host", "accept", "accept-encoding", "connection", "content-type", "content-length", "transfer-encoding")
    for name in set(request.headers) - set(needed):
        del request.headers[name]
    request.headers["Authorization"] = f"Bearer {api_key('opencode')}"
    request.headers["User-Agent"] = "podcastificator"


def _client(p: str):
    if p == "anthropic":
        import anthropic
        return anthropic.Anthropic(api_key=api_key(p), timeout=TIMEOUT)
    import openai
    if p == "opencode":
        return openai.OpenAI(api_key=api_key(p), base_url=f"{OPENCODE}/openai/v1", timeout=TIMEOUT,
                             # the hook runs on every hop, so a redirect would take the key to another host
                             http_client=openai.DefaultHttpxClient(event_hooks={"request": [_opencode_headers]},
                                                                   follow_redirects=False))
    return openai.OpenAI(api_key=api_key(p), base_url=base_url(), timeout=TIMEOUT)


def _errors(p: str):
    """The SDK's errors, most specific first, each with the reason it gives."""
    sdk = __import__(SDK[p])
    name = PROVIDERS[p]
    return [(sdk.AuthenticationError, f"{name} refused the API key"),
            (sdk.PermissionDeniedError, f"{name} key lacks access to this model"),
            (sdk.NotFoundError, f"{name} has no model {model(p)!r}"),
            (sdk.RateLimitError, f"{name} rate limit reached; try again later"),
            (sdk.APIStatusError, f"{name} error"),
            (sdk.APIConnectionError, f"cannot reach the {name}")]


def _reason(p: str, e: Exception) -> str:
    """The reason an SDK error gives, with the status code when nothing more is known."""
    code = getattr(e, "status_code", None)
    if p == "opencode" and code == 402:
        return f"{PROVIDERS[p]} account is out of credits"
    reason = next(r for cls, r in _errors(p) if isinstance(e, cls))
    return f"{reason} ({code})" if code and reason.endswith("error") else reason


def ask(prompt: str, p: str | None = None) -> str:
    """The cloud model's answer to one user prompt."""
    p = p or provider()
    if reason := unavailable(p):
        raise Unavailable(f"llm: {reason}")
    try:
        if p == "anthropic":
            return _ask_anthropic(_client(p), prompt)
        r = _client(p).chat.completions.create(model=model(p), messages=[{"role": "user", "content": prompt}])
        return r.choices[0].message.content or ""
    except tuple(e for e, _ in _errors(p)) as e:
        gone = isinstance(e, __import__(SDK[p]).APIConnectionError)   # also a timeout
        raise (NoAnswer if gone else Unavailable)(f"llm: {_reason(p, e)}") from e


def _ask_anthropic(client, prompt: str) -> str:
    m = model("anthropic")
    kwargs = dict(model=m, max_tokens=16000, messages=[{"role": "user", "content": prompt}])
    if m in FALLBACKS:
        r = client.beta.messages.create(**kwargs, betas=["server-side-fallback-2026-07-01"], fallbacks="default")
    else:
        r = client.messages.create(**kwargs)
    if r.stop_reason == "refusal":
        raise Unavailable("llm: the model declined to answer")
    return "".join(b.text for b in r.content if b.type == "text")


def _opencode_models(client) -> list[str]:
    """The models the key's workspace has enabled, without the ones that cannot answer here: other types than chat
    (images, embeddings...) and the free ones, which OpenCode refuses outside its own client. A model listed with
    only its id (OpenCode does that when its model data is down) stays in."""
    def free(m) -> bool:
        text = (getattr(m, "cost", None) or {}).get("text") or {}
        return [(text.get(side) or {}).get("price") for side in ("input", "output")] == [0, 0]
    listed = client.with_options(base_url=f"{OPENCODE}/v1").models.list()
    return sorted(m.id for m in listed if getattr(m, "type", "chat") == "chat" and not free(m))


def models(p: str) -> list[str]:
    """The model ids the provider's API lists for the key: newest first as the API gives them, OpenCode's by name."""
    if not api_key(p):
        raise Unavailable(f"llm: {unavailable(p)}")
    try:
        if p == "opencode":
            return _opencode_models(_client(p))
        return [m.id for m in _client(p).models.list()]
    except tuple(e for e, _ in _errors(p)) as e:
        if p == "opencode" and getattr(e, "status_code", None) == 403:   # here it is about the list, not about a model
            raise Unavailable(f"llm: {PROVIDERS[p]} key cannot list models (it needs the Models › Read permission)") from e
        raise Unavailable(f"llm: {_reason(p, e)}") from e
