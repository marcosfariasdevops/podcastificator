"""Propose a play order from the clips' transcripts.

A heuristic (each answer after the question it shares words with, greetings first, goodbyes last, speakers
alternating) always runs. When the AI provider can answer, it
also proposes an order. By default that is a local Ollama server (`sudo dnf install ollama`, `ollama pull
llama3.2:3b`) and the transcripts go only to it: podcastificator's own `ollama serve` on a free localhost port (see
localai), the system's Ollama or another URL; Settings picks the instance and the model, and PODCASTIFICATOR_OLLAMA and
PODCASTIFICATOR_LLM override them. With a cloud provider chosen in Settings
(see aiprovider), default_ask sends them to that API instead.
Each Proposal says why a method could not run. Pure apart from the injectable `ask` seam.
"""

from __future__ import annotations

import json
import math
import os
import random
import re
import unicodedata
import urllib.error
import urllib.request
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache

from . import aiprovider, prompts, settings
from .aiprovider import NoAnswer, Unavailable  # noqa: F401  (raised by every ask, local or cloud)
from .autocut import norm

MODEL = "llama3.2:3b"   # the default; model() is the one in use (Settings, or PODCASTIFICATOR_LLM)
OLLAMA: str | None = os.environ.get("PODCASTIFICATOR_OLLAMA")   # the app's own instance: None until localai.serve starts it

# Matched against _plain() text: lower case, no accents, no punctuation but "?".
GREETING = [
    re.compile(p)
    for p in (r"\bbom dia\b", r"\bboa (tarde|noite)\b", r"\bola\b", r"\boi\b", r"\bbem ?vind",
              r"\bgood (morning|afternoon|evening)\b", r"\bhello\b", r"\bwelcome\b")
]
GOODBYE = [
    re.compile(p)
    for p in (r"\btchau\b", r"\bate (a proxima|mais|logo|amanha)\b", r"\bobrigad[oa]\b", r"\bum abraco\b", r"\bfui\b",
              r"\bfoi mais um", r"\b(good)?bye\b", r"\bsee you\b", r"\bthanks? (you )?for (listening|joining)\b")
]
CONTEXTS = (4096, 8192, 16384)   # tokens; few sizes, since Ollama loads the model again for each new one, and 16k of
                                 # llama3.2:3b still fits the memory of a machine without a GPU
ANSWER = 1024         # tokens kept free for the answer
INSTRUCTIONS = 512    # tokens kept free for what a prompt says around the transcript and the instruction
EDGE = 15        # words at a clip's start and end where a greeting or a goodbye counts
STEM = 6         # letters of a word compared, so "exame" and "exames" or "prevenir" and "prevenção" meet
STARTS = 4       # orders the search starts from: the one given and shuffles of it
MAX_TRIES = 60_000   # orders scored per search, so a long episode cannot hang the editor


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


class _Scorer:
    """How well clips follow each other: an answer shares words with its question, speakers alternate, the show opens
    with a greeting and closes with a goodbye."""

    def __init__(self, items: list[Item], host: str | None = None) -> None:
        words = {i.clip_id: _plain(i.text) for i in items}
        self.speaker = {i.clip_id: i.speaker for i in items}
        self.asks = {i.clip_id: i.text.rstrip().endswith("?") for i in items}
        # a greeting at each end counts once, however long: "olá, bom dia" greets no more than "bom dia"
        self.opens = {c: (_score(w[:EDGE], GREETING) > 0) + (len(w) > EDGE and _score(w[-EDGE:], GREETING) > 0)
                      for c, w in words.items()}
        self.closes = {c: _score(w[-EDGE:], GOODBYE) > 0 for c, w in words.items()}   # once, like a greeting
        # the host opens the show and asks: only a step from the host to someone else is question to answer
        if host not in self.speaker.values():   # not told, or not in these clips: whoever greets the most
            host = self.speaker[max(items, key=lambda i: self.opens[i.clip_id]).clip_id]
        self.host = host
        counts = {c: Counter(x[:STEM] for x in w if len(x) > 2) for c, w in words.items()}
        found_in = Counter(x for n in counts.values() for x in n)
        self._vectors = {}
        for c, n in counts.items():   # TF-IDF: a word every clip has weighs nothing, a rare one a lot
            v = {x: (1 + math.log(k)) * math.log(len(items) / found_in[x]) for x, k in n.items()}
            size = math.sqrt(sum(x * x for x in v.values())) or 1.0
            self._vectors[c] = {x: y / size for x, y in v.items()}
        self._steps: dict[tuple[str, str], float] = {}

    def step(self, a: str, b: str) -> float:
        """The score of b playing right after a."""
        if (a, b) not in self._steps:
            s = 0.0
            if self.speaker[a] != self.speaker[b]:
                s = 1.5 if self.asks[a] else 1.0
                if self.speaker[a] == self.host:
                    va, vb = self._vectors[a], self._vectors[b]
                    s += 2 * sum(x * vb.get(w, 0.0) for w, x in va.items())
            self._steps[a, b] = s
        return self._steps[a, b]

    def first(self, cid: str) -> float:
        """The score of cid opening the episode."""
        return 3 * self.opens[cid] + (2 if self.speaker[cid] == self.host else 0)

    def total(self, order: list[str]) -> float:
        back = sum(self.opens[c] for c in order[1:2])   # the guest greets back
        return (self.first(order[0]) + back + 3 * self.closes[order[-1]]
                + sum(self.step(a, b) for a, b in zip(order, order[1:])))


def _merge(order: list[str], movable: set[str], sc: _Scorer) -> list[str]:
    """The best order that keeps each speaker's movable clips in sequence and the other clips in their slots."""
    queues: dict[str, list[str]] = {}
    for cid in order:
        if cid in movable:
            queues.setdefault(sc.speaker[cid], []).append(cid)
    names = list(queues)
    # (clips taken from each queue, last clip) -> best score and order so far, one slot at a time
    states = {(tuple(0 for _ in names), None): (0.0, [])}
    for slot, fixed in enumerate(order):
        nxt: dict = {}
        for (taken, last), (score, so_far) in states.items():
            if fixed not in movable:
                choices = [(taken, fixed)]
            else:
                choices = [(taken[:k] + (taken[k] + 1,) + taken[k + 1:], queues[s][taken[k]])
                           for k, s in enumerate(names) if taken[k] < len(queues[s])]
            for now, cid in choices:
                s = score + (sc.step(last, cid) if last else sc.first(cid))
                if slot == 1:   # the terms of _Scorer.total, one slot at a time
                    s += sc.opens[cid]
                if slot == len(order) - 1:
                    s += 3 * sc.closes[cid]
                if (now, cid) not in nxt or s > nxt[now, cid][0]:
                    nxt[now, cid] = (s, so_far + [cid])
        states = nxt
    return max(states.values(), key=lambda v: v[0])[1]


def _search(order: list[str], movable: set[str], sc: _Scorer) -> list[str]:
    """A good order found by moving runs of one to three movable clips while that raises the score. The other clips
    keep their slots. The shuffles are seeded: the same clips always give the same order."""
    loose = [c for c in order if c in movable]

    def fill(seq: list[str]) -> list[str]:
        it = iter(seq)
        return [next(it) if c in movable else c for c in order]

    def better(seq: list[str], score: float):
        nonlocal tries
        for i in range(len(seq)):
            for n in (1, 2, 3):
                run, rest = seq[i:i + n], seq[:i] + seq[i + n:]
                for k in range(len(rest) + 1):
                    if tries >= MAX_TRIES:
                        return None
                    tries += 1
                    new = rest[:k] + run + rest[k:]
                    if (s := sc.total(fill(new))) > score + 1e-9:
                        return new, s
        return None

    tries, rnd = 0, random.Random(0)
    best, best_score = loose, sc.total(order)
    for start in range(STARTS):
        seq = loose if start == 0 else rnd.sample(loose, len(loose))
        score = sc.total(fill(seq))
        while found := better(seq, score):
            seq, score = found
        if score > best_score + 1e-9:
            best, best_score = seq, score
    return fill(best)


def heuristic(items: list[Item], movable: set[str], sequenced: set[str] = frozenset(), host: str | None = None) -> list[str]:
    """A play order from what the clips say. Clips not in `movable` keep their slots. When every movable clip is in
    `sequenced` (its order within its speaker is known), only how the speakers interleave is worked out.
    `host` is the speaker who opens and asks (the format's first); without it, the one who greets the most."""
    return list(_heuristic(tuple(items), frozenset(movable), frozenset(sequenced), host))


@lru_cache(maxsize=8)   # the editor asks for it on every page load
def _heuristic(items: tuple[Item, ...], movable: frozenset[str], sequenced: frozenset[str],
               host: str | None) -> tuple[str, ...]:
    order = [i.clip_id for i in items]
    if not movable.intersection(order):
        return tuple(order)
    sc = _Scorer(items, host)
    return tuple((_merge if movable <= sequenced else _search)(order, movable, sc))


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


def tokens(text: str) -> int:
    """About how many tokens text takes, on the high side: one per digit, mark and line break, and one per 3 bytes of a word.
    Checked against a real tokenizer with Portuguese, English, Russian and Japanese, and rows of short sentences."""
    return sum(math.ceil(len(x.encode()) / 3) if len(x) > 1 or x.isalpha() else 1
               for x in re.findall(r"[^\W\d_]+|[\d_]|[^\w\s]|\n", text))


def _num_ctx(prompt: str) -> int:
    """The context to ask Ollama for. Its own default is 4096 tokens without a large GPU, and it drops what does not
    fit without a word. Raises Unavailable when not even the largest size holds the prompt and its answer."""
    # shortcut: a model with a smaller context of its own is still cut short; read it from /api/show if one is offered
    need = tokens(prompt) + ANSWER
    for size in CONTEXTS:
        if need <= size:
            return size
    raise Unavailable("llm: the transcript is too long for the local model")


def prompt_limit(instruction: str = "") -> int | None:
    """Tokens of transcript that fit in one request with this instruction to the provider in use; None for a cloud one
    (sent whole)."""
    return CONTEXTS[-1] - ANSWER - INSTRUCTIONS - tokens(instruction) if aiprovider.provider() == "ollama" else None


def _ollama_ask(prompt: str) -> str:
    body = {"model": model(), "stream": False, "options": {"temperature": 0, "num_ctx": _num_ctx(prompt)},
            "messages": [{"role": "user", "content": prompt}]}
    req = urllib.request.Request(f"{ollama_url()}/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=900) as r:   # CPU inference over every transcript is slow
            return json.load(r)["message"]["content"]
    except urllib.error.HTTPError as e:   # it answered, so the next prompt may do better
        raise Unavailable(f"llm: {e.__class__.__name__}") from e
    except OSError as e:
        slow = isinstance(e, TimeoutError) or isinstance(getattr(e, "reason", None), TimeoutError)
        raise NoAnswer("llm: the local model took too long to answer" if slow else f"llm: {e.__class__.__name__}") from e
    except (ValueError, KeyError) as e:
        raise Unavailable(f"llm: {e.__class__.__name__}") from e


def default_ask(prompt: str) -> str:
    """Ask the provider chosen in Settings: the local Ollama model, or a cloud API."""
    return _ollama_ask(prompt) if aiprovider.provider() == "ollama" else aiprovider.ask(prompt)


def order_prompt(items: list[Item], movable: set[str], instruction: str | None = None) -> str:
    lines = [f"[{i.clip_id}] {i.speaker}, {'movable' if i.clip_id in movable else 'fixed'}: {i.text}" for i in items]
    return prompts.build("order", "These are transcripts of audio clips from a conversation.", "\n".join(lines), instruction)


def llm(items: list[Item], movable: set[str], ask, instruction: str | None = None) -> list[str]:
    base = [i.clip_id for i in items]
    answer = ask(order_prompt(items, movable, instruction))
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


def propose(items: list[Item], movable: set[str], ask=None, sequenced: set[str] = frozenset(),
            host: str | None = None, instruction: str | None = None) -> Proposal:
    p = Proposal(orders={"heuristic": heuristic(items, movable, sequenced, host)})
    if ask is None and not settings.ai_enabled("order"):
        return p   # the order check is switched off: no model order, and no "not available" note
    reason = llm_unavailable() if ask is None else None
    if reason:
        p.unavailable["llm"] = reason
        return p
    try:
        p.orders["llm"] = llm(items, movable, ask or default_ask, instruction)
    except Unavailable as e:
        p.unavailable["llm"] = str(e)
    return p
