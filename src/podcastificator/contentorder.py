"""Propose a play order from the clips' transcripts.

A heuristic (greetings first, goodbyes last, speakers alternating) always runs. When the AI provider can answer, it
also proposes an order. By default that is a local Ollama server (`sudo dnf install ollama`, `ollama pull
llama3.2:3b`) and the transcripts go only to it: podcastificator's own `ollama serve` on a free localhost port (see
localai), the system's Ollama or another URL; Settings picks the instance and the model, and PODCASTIFICATOR_OLLAMA and
PODCASTIFICATOR_LLM override them. With a cloud provider chosen in Settings
(see aiprovider), default_ask sends them to that API instead.
Each Proposal says why a method could not run. Pure apart from the injectable `ask` seam.
"""

from __future__ import annotations

import json
import os
import re
import unicodedata
import urllib.request
from dataclasses import dataclass, field

from . import aiprovider, settings
from .aiprovider import Unavailable  # noqa: F401  (raised by every ask, local or cloud)
from .autocut import norm

MODEL = "llama3.2:3b"   # the default; model() is the one in use (Settings, or PODCASTIFICATOR_LLM)
OLLAMA: str | None = os.environ.get("PODCASTIFICATOR_OLLAMA")   # the app's own instance: None until localai.serve starts it

GREETING = [re.compile(p) for p in (r"\bbom dia\b", r"\bboa (tarde|noite)\b", r"\bola\b", r"\boi\b", r"\bbem[- ]vindo")]
GOODBYE = [
    re.compile(p)
    for p in (r"\btchau\b", r"\bate (a proxima|mais|logo|amanha)\b", r"\bobrigad[oa]\b", r"\bum abraco\b", r"\bfui\b")
]


@dataclass(frozen=True)
class Item:
    clip_id: str
    speaker: str
    text: str  # the clip's transcript, words joined by spaces


@dataclass
class Proposal:
    orders: dict[str, list[str]] = field(default_factory=dict)
    unavailable: dict[str, str] = field(default_factory=dict)


def _plain(s: str) -> list[str]:
    """norm() plus accent stripping, as a word list."""
    s = unicodedata.normalize("NFD", norm(s))
    return "".join(c for c in s if not unicodedata.combining(c)).split()


def _score(words: list[str], patterns: list[re.Pattern]) -> int:
    s = " ".join(words)
    return sum(len(p.findall(s)) for p in patterns)


def heuristic(items: list[Item], movable: set[str]) -> list[str]:
    by_id = {i.clip_id: i for i in items}
    order = [i.clip_id for i in items]
    slots = [n for n, cid in enumerate(order) if cid in movable]
    greet = {cid: _score(_plain(by_id[cid].text)[:15], GREETING) for cid in movable if cid in by_id}
    bye = {cid: _score(_plain(by_id[cid].text)[-15:], GOODBYE) for cid in movable if cid in by_id}
    remaining = [cid for cid in order if cid in movable]
    last = len(order) - 1
    for slot in slots:
        prev = by_id[order[slot - 1]] if slot > 0 else None

        def score(cid: str) -> float:
            s = 0.0
            if slot == 0:
                s += 3 * greet[cid]
            if slot == last:
                s += 3 * bye[cid]
            else:
                s -= 3 * bye[cid]
            if prev is not None and by_id[cid].speaker != prev.speaker:
                s += 1
                if prev.text.rstrip().endswith("?"):
                    s += 0.5
            return s

        best = max(remaining, key=lambda c: (score(c), -remaining.index(c)))
        remaining.remove(best)
        order[slot] = best
    return order


def model() -> str:
    """The Ollama model in use: PODCASTIFICATOR_LLM, else the one chosen in Settings, else MODEL. Read on every use, so
    a change in Settings applies to the next AI job."""
    return settings.get("ollama_model") or MODEL


def own_instance() -> bool:
    """True when the Ollama is podcastificator's own (or PODCASTIFICATOR_OLLAMA names where to start it), not one
    someone else runs."""
    return not settings.get("ollama") or settings.overridden("ollama") is not None


def ollama_url() -> str | None:
    """Where the Ollama instance in use answers: the system's, another URL, or the app's own (None until started)."""
    v = settings.get("ollama")
    if v == "system":
        return settings.SYSTEM_OLLAMA
    return v or OLLAMA


def model_label() -> str:
    """The model the AI features ask, for logs: the Ollama model, or the cloud provider's."""
    return model() if aiprovider.provider() == "ollama" else aiprovider.model()


def llm_unavailable() -> str | None:
    """Why the provider chosen in Settings cannot answer, None when it can."""
    return ollama_unavailable() if aiprovider.provider() == "ollama" else aiprovider.unavailable()


def ollama_unavailable() -> str | None:
    """Why the local Ollama model cannot answer, None when it can."""
    url, mine = ollama_url(), own_instance()
    if url is None:
        return "ollama not running (ollama serve)"
    try:
        with urllib.request.urlopen(f"{url}/api/tags", timeout=3) as r:
            names = {m["name"] for m in json.load(r).get("models", [])}
    except (OSError, ValueError):
        return "ollama not running (ollama serve)" if mine else f"ollama not reachable at {url}"
    m = model()
    if m not in names and f"{m}:latest" not in names:
        return f"model not pulled (ollama pull {m})"
    return None


def _ollama_ask(prompt: str) -> str:
    body = {"model": model(), "stream": False, "options": {"temperature": 0},
            "messages": [{"role": "user", "content": prompt}]}
    req = urllib.request.Request(f"{ollama_url()}/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=900) as r:   # CPU inference over every transcript is slow
            return json.load(r)["message"]["content"]
    except (OSError, ValueError, KeyError) as e:
        raise Unavailable(f"llm: {e.__class__.__name__}") from e


def default_ask(prompt: str) -> str:
    """Ask the provider chosen in Settings: the local Ollama model, or a cloud API."""
    return _ollama_ask(prompt) if aiprovider.provider() == "ollama" else aiprovider.ask(prompt)


def llm(items: list[Item], movable: set[str], ask) -> list[str]:
    base = [i.clip_id for i in items]
    lines = [f"[{i.clip_id}] {i.speaker}, {'movable' if i.clip_id in movable else 'fixed'}: {i.text}" for i in items]
    prompt = (
        "These are transcripts of audio clips from a conversation. List the clips in the order they were "
        "recorded. Clips marked fixed must stay in their current positions; only movable clips may change place.\n"
        'Answer with a JSON array of the clip ids as strings, e.g. ["001", "002"], and nothing else.\n\n' + "\n".join(lines)
    )
    answer = ask(prompt)
    bad = Unavailable("llm: answer was not a valid order")
    m = re.search(r"\[.*?\]", answer, re.S)
    if not m:
        raise bad
    try:
        got = json.loads(m.group(0))
    except ValueError:
        raise bad from None
    if not isinstance(got, list) or sorted(map(str, got)) != sorted(base) or len(set(map(str, got))) != len(base):
        raise bad
    got = [str(g) for g in got]
    if any(got[n] != cid for n, cid in enumerate(base) if cid not in movable):
        raise bad
    return got


def propose(items: list[Item], movable: set[str], ask=None) -> Proposal:
    p = Proposal(orders={"heuristic": heuristic(items, movable)})
    if ask is None and not settings.ai_enabled("order"):
        return p   # the order check is switched off: no model order, and no "not available" note
    reason = llm_unavailable() if ask is None else None
    if reason:
        p.unavailable["llm"] = reason
        return p
    try:
        p.orders["llm"] = llm(items, movable, ask or default_ask)
    except Unavailable as e:
        p.unavailable["llm"] = str(e)
    return p
