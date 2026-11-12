"""Propose a play order from the clips' transcripts.

A heuristic (greetings first, goodbyes last, speakers alternating) always runs. When the optional `anthropic`
package is installed (`uv sync --extra llm`) and ANTHROPIC_API_KEY is set, Claude also proposes an order.
PRIVACY: in that case the transcripts are sent to the Anthropic API. Nothing is sent otherwise.
Each Proposal says why a method could not run. Pure apart from the injectable `ask` seam.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import unicodedata
from dataclasses import dataclass, field

from .autocut import norm

MODEL = "claude-haiku-5-5"

GREETING = [re.compile(p) for p in (r"\bbom dia\b", r"\bboa (tarde|noite)\b", r"\bola\b", r"\boi\b", r"\bbem[- ]vindo")]
GOODBYE = [
    re.compile(p)
    for p in (r"\btchau\b", r"\bate (a proxima|mais|logo|amanha)\b", r"\bobrigad[oa]\b", r"\bum abraco\b", r"\bfui\b")
]


class Unavailable(RuntimeError):
    pass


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


def claude_unavailable() -> str | None:
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return "no API key"
    if importlib.util.find_spec("anthropic") is None:
        return "anthropic not installed (uv sync --extra llm)"
    return None


def _anthropic_ask(prompt: str) -> str:
    import anthropic

    try:
        client = anthropic.Anthropic()
        r = client.messages.create(
            model=MODEL,
            max_tokens=1024,
            output_config={"effort": "low"},
            messages=[{"role": "user", "content": prompt}],
        )
    except (anthropic.APIConnectionError, anthropic.APIError) as e:
        raise Unavailable(f"claude: {e.__class__.__name__}") from e
    if r.stop_reason == "refusal":
        raise Unavailable("claude: declined")
    return "".join(b.text for b in r.content if b.type == "text")


def claude(items: list[Item], movable: set[str], ask) -> list[str]:
    base = [i.clip_id for i in items]
    lines = [f"[{i.clip_id}] {i.speaker}, {'movable' if i.clip_id in movable else 'fixed'}: {i.text}" for i in items]
    prompt = (
        "These are transcripts of audio clips from a conversation. List the clips in the order they were "
        "recorded. Clips marked fixed must stay in their current positions; only movable clips may change place.\n"
        'Answer with a JSON array of the clip ids as strings, e.g. ["001", "002"], and nothing else.\n\n' + "\n".join(lines)
    )
    answer = ask(prompt)
    bad = Unavailable("claude: answer was not a valid order")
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
    reason = claude_unavailable() if ask is None else None
    if reason:
        p.unavailable["claude"] = reason
        return p
    try:
        p.orders["claude"] = claude(items, movable, ask or _anthropic_ask)
    except Unavailable as e:
        p.unavailable["claude"] = str(e)
    return p
