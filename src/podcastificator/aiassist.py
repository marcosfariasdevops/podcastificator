"""What the local model suggests for an edit.

Pure apart from the injectable `ask(prompt) -> str` seam, like `contentorder.llm`. An answer that is not the JSON
asked for raises `contentorder.Unavailable`. Nothing is applied until the user accepts it.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass

from . import editdoc, prompts
from .contentorder import NoAnswer, Unavailable, tokens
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
        text = w.text.strip()
        short = editdoc.tok(text) in ABBREVIATIONS and re.search(r"\w\.$", text)   # "Sr.", not "Sr..." or "prof?"
        ends = SENTENCE_END.search(text) and not short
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


def retakes(clip_id: str, words: list[Word], keep: set[int], ask, instruction: str | None = None) -> list[Cut]:
    # shortcut: whole sentences only, word spans when the model can quote them reliably
    ls = sentences(words, keep)
    if not ls:
        return []
    got = answer_json(ask(prompts.build("retakes", CLIP, _numbered(words, ls), instruction)))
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


def per_clip(clips, read) -> tuple[list, list[tuple[str, str]]]:
    """read(clip id, words, kept indices) over the clips: (everything found, the clips not answered as (id, why)). A server
    that is gone or too slow is not asked about the rest."""
    found, failed, gone = [], [], None
    for cid, words, keep in clips:
        if gone:
            failed.append((cid, gone))
            continue
        try:
            found += read(cid, words, keep)
        except Unavailable as e:
            failed.append((cid, str(e)))
            gone = str(e) if isinstance(e, NoAnswer) else None
    return found, failed


def _numbered(words: list[Word], ls: list[list[int]]) -> str:
    return "\n".join(f"{n}. {' '.join(words[i].text.strip() for i in idx)}" for n, idx in enumerate(ls, 1))


def _line(e, ls: list[list[int]]) -> list[int] | None:
    """The word indices of the line an answer's entry names, None when there is no such line."""
    n = e.get("line") if isinstance(e, dict) else None
    return ls[n - 1] if isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= len(ls) else None


def _places(words: list[Word], idx: list[int], quote) -> list[tuple[int, ...]]:
    """Where in a line the quoted words are, as word indices; [] when they are not there as quoted."""
    want = [t for t in map(editdoc.tok, quote.split()) if t] if isinstance(quote, str) else []
    said = [editdoc.tok(words[i].text) for i in idx]
    return [tuple(idx[k:k + len(want)]) for k in range(len(idx) - len(want) + 1) if want and said[k:k + len(want)] == want]


def _place(words: list[Word], idx: list[int], quote, nth) -> tuple[int, ...] | None:
    """The one place in a line the quote names; None when it is not there, or is there more than once and nth does not say which."""
    at = _places(words, idx, quote)
    if nth is None and len(at) == 1:
        nth = 1
    return at[nth - 1] if isinstance(nth, int) and not isinstance(nth, bool) and 1 <= nth <= len(at) else None


CLIP = "This is the transcript of one audio clip of a podcast, one numbered line per sentence."


def corrections(clip_id: str, words: list[Word], keep: set[int], ask, vocabulary: str = "",
                instruction: str | None = None) -> list[dict]:
    """Words likely misheard: {clip, words, heard, text}, text holding one text per word of `words`. A quote that is not
    in its line is dropped, and so is one its line has more than once without its `nth`, or with fewer words said than heard: a word
    cannot be left without a text."""
    ls = sentences(words, keep)
    if not ls:
        return []
    known = f"Names and terms of this show, spelled right: {vocabulary}." if vocabulary else ""
    got = answer_json(ask(prompts.build("review", CLIP, _numbered(words, ls), instruction, known)))
    if not isinstance(got, list):
        raise Unavailable("llm: answer was not a list of lines")
    out, used = [], set()
    for e in got:
        if (idx := _line(e, ls)) is None or not isinstance(e.get("said"), str):
            continue
        said = editdoc.clean(e["said"]).split()
        at = _place(words, idx, e.get("heard"), e.get("nth"))
        if at is None or used & set(at) or len(said) < len(at):
            continue
        said = [*said[:len(at) - 1], " ".join(said[len(at) - 1:])]
        text = [_dressed(words[i].text.strip(), s) for i, s in zip(at, said)]
        # why: only the marks differ, so nothing was misheard
        if any(not editdoc.tok(s) for s in text) or all(_bare(words[i].text) == _bare(s) for i, s in zip(at, text)):
            continue
        used |= set(at)
        out.append({"clip": clip_id, "words": list(at), "heard": " ".join(words[i].text.strip() for i in at), "text": text})
    return out


def _bare(s: str) -> str:
    return re.sub(r"[^\w\s]", "", s).strip()


def _dressed(own: str, said: str) -> str:
    """said with the marks around the word it replaces ("quiter," and "Cuité" give "Cuité,"); its own stay ("C#")."""
    before, after = re.match(r"[^\w]*", own)[0], re.search(r"[^\w]*$", own)[0]
    return editdoc.clean(before + said.lstrip(before + "\"'“‘([").rstrip(after + ".,;:!?…\"'”’)]") + after)


def topics(words: list[Word], ask, count: int | None = None, instruction: str | None = None) -> tuple[list[float], list[str]]:
    """Where a clip's subject changes: (cut times halfway through the gap before a sentence, a label per piece). With
    `count`, exactly that many pieces: the breaks with the longest pauses when the model names more."""
    ls = sentences(words, set(range(len(words))))
    if len(ls) < 2 or (count and count > len(ls)):
        raise Unavailable("llm: the clip has too few sentences to split by topic")
    rule = f"Split it into exactly {count} pieces." if count else ""
    got = answer_json(ask(prompts.build("topics", CLIP, _numbered(words, ls), instruction, rule)))
    if not isinstance(got, list):
        raise Unavailable("llm: answer was not a list of lines")
    label = {}
    for e in got:
        if (idx := _line(e, ls)) is not None:
            label.setdefault(idx[0], " ".join(str(e.get("label") or "").split())[:60])
    first = ls[0][0]
    starts = sorted(i for i in label if i != first and i > 0)
    if count and len(starts) > count - 1:
        starts = sorted(sorted(starts, key=lambda i: words[i - 1].end - words[i].start)[:count - 1])
    if not starts or (count and len(starts) != count - 1):
        raise Unavailable("llm: the model found no topics to split at" if not starts else
                          "llm: the model did not split into the number of pieces asked for")
    return [round((words[i - 1].end + words[i].start) / 2, 3) for i in starts], [label.get(i, "") for i in (first, *starts)]


def fillers(clip_id: str, words: list[Word], keep: set[int], ask, known: set[str] = frozenset(),
            instruction: str | None = None) -> list[dict]:
    """Words that only fill time where they are: Cut's keys and `line`, the word indices of the sentence around. Only at the
    exact place named: a word its line has more than once needs its `nth`. `known`: the format's own list, which has its
    own button."""
    ls = sentences(words, keep)
    if not ls:
        return []
    got = answer_json(ask(prompts.build("fillers", CLIP, _numbered(words, ls), instruction)))
    if not isinstance(got, list):
        raise Unavailable("llm: answer was not a list of lines")
    out, used = [], set()
    for e in got:
        if (idx := _line(e, ls)) is None:
            continue
        place = _place(words, idx, e.get("word"), e.get("nth"))
        if place is None or used & set(place) or all(editdoc.tok(words[i].text) in known for i in place):
            continue
        used |= set(place)
        out.append({"clip": clip_id, "words": list(place), "why": "", "line": idx})
    return sorted(out, key=lambda x: x["words"])


def _parts(items: list, limit: int | None, size) -> list[list]:
    """`items` in runs whose `size` adds up to at most `limit` (one run without a limit)."""
    out, room = [[]], limit
    for x in items:
        if limit is not None:
            if out[-1] and size(x) > room:
                out.append([])
                room = limit
            room -= size(x)
        out[-1].append(x)
    return out


def fit_cuts(clips: list[tuple[str, list[Word], set[int]]], over: float, ask, limit: int | None = None,
             on_part=lambda n, total: None, instruction: str | None = None
             ) -> tuple[list[Cut], float, list[tuple[int, int, str]]]:
    """Whole sentences to cut, least essential first, until their seconds reach `over`: (cuts, seconds taken, the parts
    not answered as (part, how many parts, why)). An episode over `limit` tokens is asked for in parts, each to give up
    its share of the seconds; one with no usable answer leaves its share to the next ones. on_part(n, total) is called
    before each part."""
    flat = [(cid, idx, _seconds(words, idx), " ".join(words[i].text.strip() for i in idx))
            for cid, words, keep in clips for idx in sentences(words, keep)]
    rows = [(n, secs, f"{n}. ({secs:.0f}s) {t}\n") for n, (_, _, secs, t) in enumerate(flat, 1)]
    left = sum(r[1] for r in rows) or 1.0
    out, taken, answered, failed = [], 0.0, False, []
    parts = _parts(rows, limit, lambda r: tokens(r[2]))
    for k, part in enumerate(parts, 1):
        length = sum(r[1] for r in part)
        if taken >= over:
            break
        if length <= 0:   # nothing to gain
            continue
        if len(parts) > 1:
            on_part(k, len(parts))
        try:
            cuts, secs = _fit_part(flat, {r[0] for r in part}, "".join(r[2] for r in part),
                                   (over - taken) * min(1.0, length / left), ask, instruction)
            answered = True
            out += cuts
            taken += secs
        except Unavailable as e:
            failed.append((k, len(parts), str(e)))
            if not answered and (k == len(parts) or isinstance(e, NoAnswer)):
                raise
            if isinstance(e, NoAnswer):   # the server is gone or too slow: do not wait for it once per part
                failed += [(n, len(parts), str(e)) for n in range(k + 1, len(parts) + 1)]
                break
        left = max(left - length, 1e-9)   # what one part does not give up, the next ones share
    if failed and not answered:   # the last parts had nothing to gain
        raise Unavailable(failed[-1][2])
    return out, taken, failed


def _fit_part(flat: list, numbers: set[int], text: str, over: float, ask, instruction) -> tuple[list[Cut], float]:
    asked = math.ceil(over)
    got = answer_json(ask(prompts.build(
        "fitcuts", f"This podcast episode is {asked} seconds longer than allowed. Below is its transcript, one numbered line "
        "per sentence with its length in seconds.", text, instruction, f"Their seconds must add up to at least {asked}.")))
    if not isinstance(got, list):
        raise Unavailable("llm: answer was not a list of lines")
    out, seen, taken = [], set(), 0.0
    for n in got:
        if taken >= over:
            break
        if isinstance(n, bool) or not isinstance(n, int) or n not in numbers or n in seen:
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


def _text_parts(text: str, limit: int) -> list[str]:
    """`text` in parts of at most `limit` tokens, cut between lines (clips), or between words in a longer line, whose
    speaker is then repeated in each part."""
    rows = []
    for line in text.splitlines():
        if tokens(line) < limit:
            rows.append(line + "\n")
            continue
        speaker, sep, said = line.partition(": ")
        if not sep or tokens(speaker) * 2 > limit:   # no speaker: a summary
            speaker, sep, said = "", "", line
        room = limit - tokens(speaker + sep) - 1
        rows += [speaker + sep + "".join(p).strip() + "\n" for p in _parts(re.findall(r"\S+\s*", said), room, tokens)]
    return ["".join(p) for p in _parts(rows, limit, tokens)]


def episode_text(title: str, text: str, ask, limit: int | None = None, on_part=lambda n, total: None,
                 instruction: str | None = None) -> str:
    """The title, description and topics as Markdown. A text over `limit` tokens is summed up in parts first, and the
    episode text is written from those. on_part(n, total) is called before each part."""
    what = "the edited transcript"
    while limit is not None and tokens(text) > limit:
        parts, rows = _text_parts(text, limit), []
        for n, part in enumerate(parts, 1):
            on_part(n, len(parts))
            _, d, topics = _ask_text(title, f"part {n} of {len(parts)} of {what}", part, ask, instruction)
            rows.append(f"{d} {'; '.join(topics)}")
        shorter = "\n".join(rows)
        if len(shorter) >= len(text):
            raise Unavailable("llm: answer was not the episode text asked for")
        text, what = shorter, "a summary, part by part,"
    t, d, topics = _ask_text(title, what, text, ask, instruction)
    return f"# {t}\n\n{d}\n\n" + "".join(f"- {x}\n" for x in topics)


def _ask_text(title: str, what: str, text: str, ask, instruction) -> tuple[str, str, list[str]]:
    got = answer_json(ask(prompts.build("eptext", f'Below is {what} of a podcast episode titled "{title}".', text, instruction)))
    t = got.get("title") if isinstance(got, dict) else None
    d = got.get("description") if isinstance(got, dict) else None
    if not (isinstance(t, str) and t.strip() and isinstance(d, str) and isinstance(got.get("topics"), list)):
        raise Unavailable("llm: answer was not the episode text asked for")
    return t.strip(), d.strip(), [x.strip() for x in got["topics"] if isinstance(x, str) and x.strip()]


def names(text: str, ask, instruction: str | None = None) -> list[str]:
    if not text.strip():
        return []
    got = answer_json(ask(prompts.build("names", "This is the transcript of one audio clip of a podcast.", text, instruction)))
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
