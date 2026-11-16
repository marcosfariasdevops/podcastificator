"""What the local model suggests for an edit.

Pure apart from the injectable `ask(prompt) -> str` seam, like `contentorder.llm`. An answer that is not the JSON
asked for raises `contentorder.Unavailable`. Nothing is applied until the user accepts it.
"""

from __future__ import annotations

import json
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


def lines(words: list[Word], keep: set[int]) -> list[list[int]]:
    """The kept word indices of one clip grouped by Word.line, in order; empty lines and empty tokens left out."""
    out: list[list[int]] = []
    prev = None
    for i, w in enumerate(words):
        if i not in keep or not editdoc.tok(w.text):
            continue
        if not out or w.line != prev:
            out.append([])
        out[-1].append(i)
        prev = w.line
    return out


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
    # shortcut: whole lines only, word spans when the model can quote them reliably
    ls = lines(words, keep)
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
