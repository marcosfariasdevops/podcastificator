"""The editable transcript (edit.md): write it from transcripts, read the user's edits back.

Editing rules, also printed at the top of the file:
  * delete words or lines        -> that audio is cut
  * ~~text~~                     -> cut (auto-suggestions come pre-struck; remove the ~~ to keep them)
  * fix a misheard word          -> fine, a same-length substitution keeps the audio
  * move a whole "## " section   -> clips play in the order of the sections
  * delete a whole "## " section -> clip dropped
Headings may carry an `<!-- order: ... -->` comment (how the clip got its place); it is informational only.
"""

from __future__ import annotations

import difflib
import hashlib
import re
from dataclasses import dataclass

from .autocut import norm
from .transcribe import Word

HEADER = """<!--
EDIT THIS FILE, then run `podcastificator render`.
  - delete words/lines to cut them           - ~~text~~ is cut (remove the ~~ to keep it)
  - fixing a misheard word keeps its audio   - move or delete whole "## " sections to reorder/drop clips
  - [m:ss] at line starts are just timestamps; leave or delete them, they are ignored
-->
"""
SECTION_RE = re.compile(r"^##\s+(\S+)", re.M)
STAMP_RE = re.compile(r"^\s*\[\d+:\d\d\]\s*", re.M)
STRIKE_RE = re.compile(r"~~.*?~~", re.S)
STAMPS_RE = re.compile(r"<!-- transcripts: (.*?) -->")


def fingerprint(words: list[Word]) -> str:
    """Identifies one transcript; edit.md records it per clip so a re-transcription is noticed."""
    return hashlib.sha256(repr([(w.start, w.end, w.text) for w in words]).encode()).hexdigest()[:10]


def tok(s: str) -> str:
    return norm(s).replace("?", "")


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


def write(title: str, clips: list[tuple[str, str, list[Word], set[int]]], dropped: set[str] = frozenset(),
          provenance: dict[str, str] | None = None, note: str | None = None) -> str:
    """clips: (clip_id, speaker, words, indices_to_strike). Dropped clips get no section, as if deleted by hand.

    provenance: clip id -> text for an `<!-- order: ... -->` comment on that clip's heading. note: a comment
    written below the transcripts line. Both are informational only; `read` ignores them."""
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
                    run.append(words[i].text.strip())
                    continue
                if run:
                    parts.append(f"~~{' '.join(run)}~~"); run = []
                parts.append(words[i].text.strip())
            if run:
                parts.append(f"~~{' '.join(run)}~~")
            out.append(f"[{mmss(words[idxs[0]].start)}] {' '.join(parts)}\n")
    return "".join(out)


def _fuzzy(orig: list[str], edited: list[str]) -> tuple[list[int], list[str]]:
    """Inside a changed block, keep an original word if an edited word is a respelling of it."""
    kept, extra, j = [], [], 0
    for t in edited:
        for k in range(j, len(orig)):
            if difflib.SequenceMatcher(None, orig[k], t).ratio() >= 0.5:
                kept.append(k); j = k + 1
                break
        else:
            extra.append(t)
    return kept, extra


@dataclass
class ClipEdit:
    clip_id: str
    keep: list[int]          # indices into that clip's words
    notes: list[str]
    respelled: bool = False  # the user corrected words; that text lives only in edit.md


@dataclass
class Selection:
    """What edit.md keeps, as data: play order, dropped clips, and struck word indices per clip."""
    order: list[str]                 # every clip id in play order, dropped ones included
    dropped: set[str]
    cut: dict[str, set[int]]


def selection(text: str, words_by_clip: dict[str, list[Word]]) -> Selection:
    """edit.md as a Selection. A clip with no section (deleted, or added after edit.md) counts as dropped."""
    edits, _ = read(text, words_by_clip)
    keep = {e.clip_id: set(e.keep) for e in edits}
    order = [e.clip_id for e in edits] + [cid for cid in words_by_clip if cid not in keep]
    cut = {cid: {i for i, w in enumerate(words) if i not in keep[cid] and tok(w.text)} if cid in keep else set()
           for cid, words in words_by_clip.items()}
    return Selection(order, set(words_by_clip) - set(keep), cut)


def write_selection(title: str, sel: Selection, clips: dict[str, tuple[str, list[Word]]],
                    provenance: dict[str, str] | None = None, note: str | None = None) -> str:
    """clips: clip id -> (speaker, words). Cuts come out struck (~~), so they stay visible and reversible."""
    return write(title, [(cid, *clips[cid], sel.cut.get(cid, set())) for cid in sel.order], sel.dropped,
                 provenance, note)


def read(text: str, words_by_clip: dict[str, list[Word]]) -> tuple[list[ClipEdit], list[str]]:
    """Sections in document order, each with the word indices the user kept, plus document-wide notes."""
    edits, notes = [], []
    m = STAMPS_RE.search(text)  # absent in edit.md files written before stamps existed
    stamps = dict(kv.split("=", 1) for kv in m[1].split()) if m else None
    for cid in words_by_clip:
        if stamps is not None and cid not in stamps:
            notes.append(f"clip {cid} is not in edit.md (added after it was written); add a '## {cid}' "
                         "section by hand or regenerate with `prepare --reset-edit`")
    heads = list(SECTION_RE.finditer(text))
    for n, h in enumerate(heads):
        cid = h[1]
        if cid not in words_by_clip:
            raise ValueError(f"edit.md: section '## {cid}' does not match any clip")
        body = text[h.end(): heads[n + 1].start() if n + 1 < len(heads) else len(text)]
        body = re.sub(r"<!--.*?-->", "", body, flags=re.S)
        body = STAMP_RE.sub("", STRIKE_RE.sub(" ", body))
        body = body.split("\n", 1)[1] if "\n" in body else ""   # drop rest of header line
        edited = [t for t in (tok(x) for x in body.split()) if t]
        orig_words = words_by_clip[cid]
        if stamps and cid in stamps and stamps[cid] != fingerprint(orig_words):
            notes.append(f"{cid}: transcript changed since edit.md was written; check that section's cuts")
        orig = [tok(w.text) for w in orig_words]
        keep, cnotes, respelled = [], [], False
        sm = difflib.SequenceMatcher(None, orig, edited, autojunk=False)
        for op, a0, a1, b0, b1 in sm.get_opcodes():
            if op == "equal":
                keep += range(a0, a1)
            elif op == "replace" and a1 - a0 == b1 - b0:
                keep += range(a0, a1); respelled = True       # same-length replace = typo fix
            elif op == "replace":
                kept, extra = _fuzzy(orig[a0:a1], edited[b0:b1])
                keep += [a0 + k for k in kept]; respelled = respelled or bool(kept)
                if extra:
                    cnotes.append(f"{cid}: text with no audio ignored: {' '.join(extra)!r}")
            elif op == "insert":
                cnotes.append(f"{cid}: text with no audio ignored: {' '.join(edited[b0:b1])!r}")
        edits.append(ClipEdit(cid, [i for i in keep if orig[i]], cnotes, respelled))
    return edits, notes
