"""What the local model suggests for an edit.

Pure apart from the injectable `ask(prompt) -> str` seam, like `contentorder.llm`. An answer that is not the JSON
asked for raises `contentorder.Unavailable`. Nothing is applied until the user accepts it.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from . import editdoc
from .contentorder import Unavailable
from .transcribe import Word


def answer_json(answer: str):
    """The first JSON array or object in the answer (a small model often wraps it in chatter)."""
    dec = json.JSONDecoder()
    for i, ch in enumerate(answer):
        if ch in "[{":
            try:
                return dec.raw_decode(answer[i:])[0]
            except ValueError:
                pass
    raise Unavailable("llm: answer was not valid JSON")


SENTENCE_END = re.compile(r"[.?!…][\"'”’»)\]]*$")
# words whose full stop does not end a sentence, in Portuguese and English
ABBREVIATIONS = {"sr", "sra", "srta", "dr", "dra", "prof", "profa", "av", "mr", "mrs", "ms", "st", "vs"}
PAUSE = 1.5        # s between two words that ends a sentence Whisper left without punctuation
EDGE = 5           # words a break leaves on each side, so no part is one stray word
MAX_WORDS = 40     # a longer run without punctuation is broken at its longest pause


def sentences(words: list[Word], keep: set[int]) -> list[list[int]]:
    """The kept word indices of one clip grouped by sentence, in order; empty tokens left out. Not by Word.line: a
    Whisper segment often ends mid-sentence. Struck words still end a sentence, so what is kept around them is not
    joined into one."""
    out: list[list[int]] = [[]]
    for i, w in enumerate(words):
        if i in keep and editdoc.tok(w.text):
            out[-1].append(i)
        ends = SENTENCE_END.search(w.text.strip()) and editdoc.tok(w.text) not in ABBREVIATIONS
        if ends or (i + 1 < len(words) and words[i + 1].start - w.end >= PAUSE):
            out.append([])
    return [part for idx in out if idx for part in _broken(words, idx)]


def _broken(words: list[Word], idx: list[int]) -> list[list[int]]:
    """`idx` in parts of at most MAX_WORDS, each break at the longest pause (the most central one on a tie)."""
    if len(idx) <= MAX_WORDS:
        return [idx]
    k = max(range(EDGE, len(idx) - EDGE + 1), key=lambda k: (round(words[idx[k]].start - words[idx[k - 1]].end, 2), -abs(k - len(idx) / 2)))
    return _broken(words, idx[:k]) + _broken(words, idx[k:])


def _seconds(words: list[Word], idx: list[int]) -> float:
    """How long the words of `idx` play, without what is struck between them."""
    return sum(words[i].end - words[i].start for i in idx) + sum(
        max(0.0, words[b].start - words[a].end) for a, b in zip(idx, idx[1:]) if b == a + 1)


@dataclass(frozen=True)
class Cut:
    clip_id: str
    words: tuple[int, ...]
    why: str

    def dump(self) -> dict:
        return {"clip": self.clip_id, "words": list(self.words), "why": self.why}


PROMPT = (
    "This is the transcript of one audio clip of a podcast, one numbered line per sentence. "
    "List the lines to cut: (a) false starts and retakes: a sentence the speaker abandons or gets wrong and then "
    "says again; keep the last complete take and list the earlier ones; (b) production talk meant for the people "
    "recording, not for listeners (about the recording itself, e.g. 'vou gravar de novo', 'pode cortar essa parte', "
    "'deixa eu começar de novo'). Answer with a JSON array of objects like [{\"line\": 3, \"why\": \"retake\"}] "
    "where why is \"retake\" or \"production talk\", and nothing else. Answer [] if nothing should be cut."
)


def retakes(clip_id: str, words: list[Word], keep: set[int], ask) -> list[Cut]:
    # shortcut: whole sentences only, word spans when the model can quote them reliably
    ls = sentences(words, keep)
    if not ls:
        return []
    text = "\n".join(f"{n}. {' '.join(words[i].text.strip() for i in idx)}" for n, idx in enumerate(ls, 1))
    got = answer_json(ask(f"{PROMPT}\n\n{text}"))
    if not isinstance(got, list):
        raise Unavailable("llm: answer was not a list of lines")
    out, seen = [], set()
    for e in got:
        n = e.get("line") if isinstance(e, dict) else e
        if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= len(ls) or n in seen:
            continue
        seen.add(n)
        out.append(Cut(clip_id, tuple(ls[n - 1]), str(e.get("why") or "") if isinstance(e, dict) else ""))
    return out


def fit_cuts(clips: list[tuple[str, list[Word], set[int]]], over: float, ask) -> tuple[list[Cut], float]:
    """Whole sentences to cut, least essential first, until their seconds reach `over`: (cuts, seconds taken)."""
    # shortcut: one prompt for the whole episode, chunk it if long episodes give poor picks
    flat = [(cid, idx, _seconds(words, idx), " ".join(words[i].text.strip() for i in idx))
            for cid, words, keep in clips for idx in sentences(words, keep)]
    text = "\n".join(f"{n}. ({s:.0f}s) {t}" for n, (_, _, s, t) in enumerate(flat, 1))
    got = answer_json(ask(
        f"This podcast episode is {over:.0f} seconds longer than allowed. Below is its transcript, one numbered "
        "line per sentence with its length in seconds. Pick whole lines to cut, least essential to the conversation "
        "first (asides, repetition, digressions); never the greetings at the start or the goodbye at the end. Their "
        f"seconds must add up to at least {over:.0f}. Answer with a JSON array of line numbers, least essential "
        f"first, and nothing else.\n\n{text}"))
    if not isinstance(got, list):
        raise Unavailable("llm: answer was not a list of lines")
    out, seen, taken = [], set(), 0.0
    for n in got:
        if taken >= over:
            break
        if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= len(flat) or n in seen:
            continue
        seen.add(n)
        cid, idx, secs, _ = flat[n - 1]
        out.append(Cut(cid, tuple(idx), f"{secs:.0f}s"))
        taken += secs
    return out, taken


def kept_text(clips: list[tuple[str, list[Word], set[int]]]) -> str:
    """One `speaker: kept words` line per clip, in the order given; clips with nothing kept are left out."""
    rows = [(spk, " ".join(w.text.strip() for i, w in enumerate(words) if i in keep and w.text.strip()))
            for spk, words, keep in clips]
    return "\n".join(f"{spk}: {t}" for spk, t in rows if t)


def episode_text(title: str, text: str, ask) -> str:
    # shortcut: the whole kept text goes in one prompt, chunk it if long episodes overflow a small model's context
    got = answer_json(ask(
        f'Below is the edited transcript of a podcast episode titled "{title}". In the language the episode is '
        "spoken in, write: a short title, a description of two or three sentences, and the topics discussed, in "
        'order. Answer with a JSON object {"title": "...", "description": "...", "topics": ["...", "..."]} and '
        f"nothing else.\n\n{text}"))
    t = got.get("title") if isinstance(got, dict) else None
    d = got.get("description") if isinstance(got, dict) else None
    if not (isinstance(t, str) and t.strip() and isinstance(d, str) and isinstance(got.get("topics"), list)):
        raise Unavailable("llm: answer was not the episode text asked for")
    return (f"# {t.strip()}\n\n{d.strip()}\n\n"
            + "".join(f"- {x.strip()}\n" for x in got["topics"] if isinstance(x, str) and x.strip()))


NAMES_PROMPT = (
    "List the proper names in this podcast transcript: people, places, organisations, brands and show names, "
    "spelled as they are normally written. Answer with a JSON array of strings and nothing else; [] if there are none."
)


def names(text: str, ask) -> list[str]:
    if not text.strip():
        return []
    got = answer_json(ask(f"{NAMES_PROMPT}\n\n{text}"))
    if not isinstance(got, list):
        raise Unavailable("llm: answer was not a list of names")
    out = (e.replace(",", " ").strip() for e in got if isinstance(e, str))   # the vocabulary is comma-separated
    return [n for n in out if 2 <= len(n) <= 60 and any(c.isalpha() for c in n)]


def new_names(found: list[str], vocabulary: str) -> list[str]:
    """`found` without repeats and without what `vocabulary` (comma-separated) has, case-insensitively."""
    seen = {v.strip().casefold() for v in vocabulary.split(",")}
    out = []
    for n in found:
        if n.casefold() not in seen:
            seen.add(n.casefold())
            out.append(n)
    return out
