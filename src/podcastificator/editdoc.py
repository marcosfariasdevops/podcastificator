"""The editable transcript (edit.md): write it from transcripts, read the user's edits back.

Editing rules, also printed at the top of the file:
  * delete words or lines        -> that audio is cut
  * ~~text~~                     -> cut (auto-suggestions come pre-struck; remove the ~~ to keep them)
  * fix a misheard word          -> fine, a same-length substitution keeps the audio
  * Cuité<!--was quiter-->       -> a corrected word as the page writes it ({New York}<!--was neuiorque--> for several
                                    words): it is matched by the transcript's word, so it cannot move a cut
  * move a whole "## " section   -> clips play in the order of the sections
  * delete a whole "## " section -> clip dropped
Headings may carry an `<!-- order: ... -->` comment (how the clip got its place); it is informational only.
"""

from __future__ import annotations

import difflib
import hashlib
import re
from dataclasses import dataclass, field, replace

from . import i18n
from .autocut import norm
from .transcribe import Word

HEADER = """<!--
EDIT THIS FILE, then run `podcastificator render`.
  - delete words/lines to cut them           - ~~text~~ is cut (remove the ~~ to keep it)
  - fixing a misheard word keeps its audio   - move or delete whole "## " sections to reorder/drop clips
  - [m:ss] at line starts are just timestamps; leave or delete them, they are ignored
  - a "was" note against a word holds the transcript's word: edit the text before it, or delete both to cut
-->
"""
SECTION_RE = re.compile(r"^##\s+(\S+)", re.M)
STAMP_RE = re.compile(r"^\s*\[\d+:\d\d\]\s*", re.M)
STRIKE_RE = re.compile(r"~~.*?~~", re.S)
STAMPS_RE = re.compile(r"<!-- transcripts: (.*?) -->")
WAS_RE = re.compile(r"([^\s~{}<>]*)(?:\{([^{}]*)\})?<!--was (.*?)-->([^\s~{}<>]*)")   # the rest: what a hand typed against it
MARK_RE = re.compile(r"\x02(\d+)\x02")   # stands for a WAS_RE match while a section is split into words
UNSAFE = "~{}<>"   # would be read as edit.md's own marks, so a corrected text cannot hold them


def fingerprint(words: list[Word]) -> str:
    """Identifies one transcript; edit.md records it per clip so a re-transcription is noticed."""
    return hashlib.sha256(repr([(w.start, w.end, w.text) for w in words]).encode()).hexdigest()[:10]


def tok(s: str) -> str:
    return norm(s).replace("?", "")


def clean(text: str) -> str:
    """A word's text as a correction may hold it: single spaces, nothing of UNSAFE."""
    return " ".join(re.sub(f"[{UNSAFE}]", "", text).split())


def corrected(words: list[Word], text: dict[int, str] | None) -> list[Word]:
    """The words with the user's corrections (word index -> text): same count, same times."""
    return [replace(w, text=text[i]) if i in text else w for i, w in enumerate(words)] if text else words


def mmss(t: float) -> str:
    return f"{int(t // 60)}:{int(t % 60):02d}"


def parse_mmss(text: str) -> float:
    """Seconds in "12:10" (minutes:seconds), or in a plain number of seconds. Raises ValueError for anything else."""
    m = re.fullmatch(r"\s*(?:(\d+):([0-5]?\d(?:\.\d+)?)|(\d+(?:\.\d+)?))\s*", text)
    if not m:
        raise ValueError(f"{text!r} is not a time like 12:10")
    return int(m[1]) * 60 + float(m[2]) if m[1] is not None else float(m[3])


def _comment_text(s: str) -> str:
    return s.replace("--", "-")  # a "--" in the text could end the HTML comment early


def _shown(w: Word, text: str | None) -> str:
    own = w.text.strip()
    if text is None or text == own:
        return own
    return (f"{{{text}}}" if " " in text else text) + f"<!--was {_comment_text(own)}-->"


def write(title: str, clips: list[tuple[str, str, list[Word], set[int]]], dropped: set[str] = frozenset(),
          provenance: dict[str, str] | None = None, note: str | None = None,
          text: dict[str, dict[int, str]] | None = None) -> str:
    """clips: (clip_id, speaker, words, indices_to_strike). Dropped clips get no section, as if deleted by hand.

    provenance: clip id -> text for an `<!-- order: ... -->` comment on that clip's heading. note: a comment
    written below the transcripts line. Both are informational only; `read` ignores them. text: Selection.text."""
    stamps = " ".join(f"{cid}={fingerprint(words)}" for cid, _, words, _ in clips)
    out = [f"# {title}\n", HEADER, f"<!-- transcripts: {stamps} -->\n"]
    if note:
        out.append(f"<!-- {_comment_text(note)} -->\n")
    provenance = provenance or {}
    for cid, speaker, words, strike in clips:
        if cid in dropped:
            continue
        dur = words[-1].end if words else 0
        why = f" <!-- order: {_comment_text(provenance[cid])} -->" if cid in provenance else ""
        out.append(f"\n## {cid} · {speaker} · {mmss(dur)}{why}\n")
        if not words:
            out.append("(no speech detected)\n")
            continue
        shown = [_shown(w, (text or {}).get(cid, {}).get(i)) for i, w in enumerate(words)]
        line, cur = [], words[0].line
        lines = []
        for i, w in enumerate(words):
            if w.line != cur and line:
                lines.append(line); line = []; cur = w.line
            line.append(i)
        lines.append(line)
        for idxs in lines:
            parts, run = [], []
            for i in idxs:  # group consecutive struck words into one ~~...~~
                if i in strike:
                    run.append(shown[i])
                    continue
                if run:
                    parts.append(f"~~{' '.join(run)}~~"); run = []
                parts.append(shown[i])
            if run:
                parts.append(f"~~{' '.join(run)}~~")
            out.append(f"[{mmss(words[idxs[0]].start)}] {' '.join(parts)}\n")
    return "".join(out)


def _fuzzy(orig: list[str], edited: list[str]) -> tuple[list[tuple[int, int]], list[str]]:
    """Inside a changed block, keep an original word if an edited word is a respelling of it: (original, edited) pairs."""
    kept, extra, j = [], [], 0
    for n, t in enumerate(edited):
        for k in range(j, len(orig)):
            if difflib.SequenceMatcher(None, orig[k], t).ratio() >= 0.5:
                kept.append((k, n)); j = k + 1
                break
        else:
            extra.append(t)
    return kept, extra


@dataclass
class ClipEdit:
    clip_id: str
    keep: list[int]          # indices into that clip's words
    notes: list[str]
    text: dict[int, str] = field(default_factory=dict)   # words the user corrected; that text lives only in edit.md


@dataclass
class Selection:
    """What edit.md keeps, as data: play order, dropped clips, struck word indices and corrected words per clip."""
    order: list[str]                 # every clip id in play order, dropped ones included
    dropped: set[str]
    cut: dict[str, set[int]]
    text: dict[str, dict[int, str]] = field(default_factory=dict)   # clip id -> word index -> corrected text


def selection(text: str, words_by_clip: dict[str, list[Word]]) -> Selection:
    """edit.md as a Selection. A clip with no section (deleted, or added after edit.md) counts as dropped."""
    edits, _ = read(text, words_by_clip)
    keep = {e.clip_id: set(e.keep) for e in edits}
    order = [e.clip_id for e in edits] + [cid for cid in words_by_clip if cid not in keep]
    cut = {cid: {i for i, w in enumerate(words) if i not in keep[cid] and tok(w.text)} if cid in keep else set()
           for cid, words in words_by_clip.items()}
    return Selection(order, set(words_by_clip) - set(keep), cut, {e.clip_id: e.text for e in edits if e.text})


def write_selection(title: str, sel: Selection, clips: dict[str, tuple[str, list[Word]]],
                    provenance: dict[str, str] | None = None, note: str | None = None) -> str:
    """clips: clip id -> (speaker, words). Cuts come out struck (~~), so they stay visible and reversible."""
    return write(title, [(cid, *clips[cid], sel.cut.get(cid, set())) for cid in sel.order], sel.dropped,
                 provenance, note, sel.text)


@dataclass(frozen=True)
class _Token:
    key: str             # what it is aligned by: tok() of the text, or of the transcript's word for a marked correction
    text: str
    marked: bool = False
    struck: bool = False


def _keys(text: str) -> list[str]:
    return [k for k in map(tok, text.split()) if k]


def _tokens(body: str, orig: list[str]) -> tuple[list[_Token], list[_Token]]:
    """A section's words: (the ones outside ~~strikes~~, all of them)."""
    marks, known = [], {o for o in orig if o}

    def mark(m) -> str:
        text = clean(m[1] + (m[2] or "") + m[4])
        if not tok(text):
            return " "
        was = tok(m[3])
        now = " ".join(_keys(text))
        if was not in known and now in known:   # transcribed again, and it says the correction now; several words: see _blocks
            was = now
        marks.append(_Token(was or now, text, True))
        return f"\x02{len(marks) - 1}\x02"

    def words(s: str, struck: bool = False) -> list[_Token]:
        found = (replace(marks[int(m[1])], struck=struck) if (m := MARK_RE.search(x)) else
                 _Token(tok(x), clean(x), struck=struck) for x in s.split())
        return [t for t in found if t.key]

    def rest(s: str) -> str:   # without the rest of the header line
        return s.split("\n", 1)[1] if "\n" in s else ""

    body = re.sub(r"<!--.*?-->", "", WAS_RE.sub(mark, body), flags=re.S)
    kept = words(rest(STAMP_RE.sub("", STRIKE_RE.sub(" ", body))))
    parts = re.split(r"~~(.*?)~~", STAMP_RE.sub("", rest(body)), flags=re.S)
    return kept, [t for k, s in enumerate(parts) for t in words(s, struck=k % 2 == 1)]


def _blocks(opcodes, orig: list[str], tokens: list[_Token]):
    """The opcodes of a transcript that changed since, with a "said" block (every word kept) where the words that replace
    a several-word correction are the correction itself; the rest of that block is aligned on its own."""
    for op, a0, a1, b0, b1 in opcodes:
        if op != "replace":
            yield op, a0, a1, b0, b1
            continue
        a, b, found = a0, b0, []
        for n in range(b0, b1):
            want = _keys(tokens[n].text) if tokens[n].marked else []
            at = [i for i in range(a, a1) if orig[i]]
            k = next((k for k in range(len(at)) if [orig[i] for i in at[k:k + len(want)]] == want), None) if len(want) > 1 else None
            if k is not None:
                end = at[k + len(want) - 1] + 1
                found += [(a, at[k], b, n), ("said", at[k], end, n, n + 1)]
                a, b = end, n + 1
        for block in [*found, (a, a1, b, b1)]:
            if len(block) == 5:
                yield block
            elif block[0] < block[1] or block[2] < block[3]:
                yield ("insert" if block[0] == block[1] else "delete" if block[2] == block[3] else "replace", *block)


def _struck_text(orig: list[str], own: set[str], every: list[_Token], keep: set[int]) -> list[tuple[int, _Token]]:
    """The struck words whose text is not the transcript's, each with its place, so restoring one keeps its correction."""
    if not any(t.struck and (t.marked or t.text not in own) for t in every):
        return []
    sm = difflib.SequenceMatcher(None, orig, [t.key for t in every], autojunk=False)
    return [(a, every[b]) for op, a0, a1, b0, b1 in sm.get_opcodes() if a1 - a0 == b1 - b0
            for a, b in zip(range(a0, a1), range(b0, b1)) if every[b].struck and a not in keep]


def _texts(words: list[Word], pairs: list[tuple[int, _Token]], stale: bool) -> dict[int, str]:
    """The corrections among (word index, its text in edit.md). When the transcript changed since, only the marked
    ones: any other difference is the old transcript's text, not the user's."""
    return {i: t.text for i, t in sorted(pairs, key=lambda p: p[0])
            if tok(words[i].text) and t.text != clean(words[i].text) and (t.marked or not stale)}


def read(text: str, words_by_clip: dict[str, list[Word]]) -> tuple[list[ClipEdit], list[str]]:
    """Sections in document order, each with the word indices the user kept, plus document-wide notes."""
    edits, notes = [], []
    m = STAMPS_RE.search(text)  # absent in edit.md files written before stamps existed
    stamps = dict(kv.split("=", 1) for kv in m[1].split()) if m else None
    for cid in words_by_clip:
        if stamps is not None and cid not in stamps:
            notes.append(i18n.Note("note.clip_not_in_doc", cid=cid, doc="edit.md"))
    heads = list(SECTION_RE.finditer(text))
    for n, h in enumerate(heads):
        cid = h[1]
        if cid not in words_by_clip:
            raise i18n.Invalid("err.section_no_clip", cid=cid)
        body = text[h.end(): heads[n + 1].start() if n + 1 < len(heads) else len(text)]
        orig_words = words_by_clip[cid]
        orig = [tok(w.text) for w in orig_words]
        tokens, every = _tokens(body, orig)
        edited = [t.key for t in tokens]
        stale = bool(stamps and cid in stamps and stamps[cid] != fingerprint(orig_words))
        if stale:
            notes.append(i18n.Note("note.transcript_changed", cid=cid, doc="edit.md"))
        real = [i for i, o in enumerate(orig) if o]
        if any(t.marked for t in every) and [t.key for t in every] == [orig[i] for i in real]:
            # every word is there, as the page writes it: no guessing which of two equal words is the struck one
            pairs = list(zip(real, every))
            edits.append(ClipEdit(cid, [i for i, t in pairs if not t.struck], [], _texts(orig_words, pairs, stale)))
            continue
        keep, cnotes, pairs = [], [], []
        sm = difflib.SequenceMatcher(None, orig, edited, autojunk=False)
        for op, a0, a1, b0, b1 in _blocks(sm.get_opcodes(), orig, tokens) if stale else sm.get_opcodes():
            if op == "said":
                keep += range(a0, a1)
            elif op == "equal":
                keep += range(a0, a1); pairs += zip(range(a0, a1), tokens[b0:b1])
            elif op == "replace" and a1 - a0 == b1 - b0:
                keep += range(a0, a1); pairs += zip(range(a0, a1), tokens[b0:b1])   # same-length replace = typo fix
            elif op == "replace":
                kept, extra = _fuzzy(orig[a0:a1], edited[b0:b1])
                keep += [a0 + k for k, _ in kept]
                if kept and a1 - a0 == 1 and not stale:   # one word corrected to several
                    pairs.append((a0, _Token("", " ".join(t.text for t in tokens[b0:b1]))))
                    continue
                pairs += [(a0 + k, tokens[b0 + n]) for k, n in kept]
                if extra:
                    cnotes.append(i18n.Note("note.text_no_audio", cid=cid, text=repr(" ".join(extra))))
            elif op == "insert":
                cnotes.append(i18n.Note("note.text_no_audio", cid=cid, text=repr(" ".join(edited[b0:b1]))))
        pairs += _struck_text(orig, {clean(w.text) for w in orig_words}, every, set(keep))
        edits.append(ClipEdit(cid, [i for i in keep if orig[i]], cnotes, _texts(orig_words, pairs, stale)))
    return edits, notes
