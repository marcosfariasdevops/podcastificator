"""The editable transcript (edit.md): write it from transcripts, read the user's edits back.

Editing rules, also printed at the top of the file:
  * delete words or lines        -> that audio is cut
  * ~~text~~                     -> cut (auto-suggestions come pre-struck; remove the ~~ to keep them)
  * fix a misheard word          -> fine, a same-length substitution keeps the audio
  * move a whole "## " section   -> clips play in the order of the sections
  * delete a whole "## " section -> clip dropped
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass

from .autocut import norm
from .transcribe import Word

HEADER = """<!--
EDIT THIS FILE, then run `podcastifiator render`.
  - delete words/lines to cut them           - ~~text~~ is cut (remove the ~~ to keep it)
  - fixing a misheard word keeps its audio   - move or delete whole "## " sections to reorder/drop clips
  - [m:ss] at line starts are just timestamps; leave or delete them, they are ignored
-->
"""
SECTION_RE = re.compile(r"^##\s+(\S+)", re.M)
STAMP_RE = re.compile(r"^\s*\[\d+:\d\d\]\s*", re.M)
STRIKE_RE = re.compile(r"~~.*?~~", re.S)


def tok(s: str) -> str:
    return norm(s).replace("?", "")


def _stamp(t: float) -> str:
    return f"[{int(t // 60)}:{int(t % 60):02d}]"


def write(title: str, clips: list[tuple[str, str, list[Word], set[int]]]) -> str:
    """clips: (clip_id, speaker, words, indices_to_strike)."""
    out = [f"# {title}\n", HEADER]
    for cid, speaker, words, strike in clips:
        dur = words[-1].end if words else 0
        out.append(f"\n## {cid} · {speaker} · {int(dur // 60)}:{int(dur % 60):02d}\n")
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
            out.append(f"{_stamp(words[idxs[0]].start)} {' '.join(parts)}\n")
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


def read(text: str, words_by_clip: dict[str, list[Word]]) -> list[ClipEdit]:
    """Sections in document order; each lists the word indices the user kept."""
    edits = []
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
        orig = [tok(w.text) for w in orig_words]
        keep, notes = [], []
        sm = difflib.SequenceMatcher(None, orig, edited, autojunk=False)
        for op, a0, a1, b0, b1 in sm.get_opcodes():
            if op == "equal" or (op == "replace" and a1 - a0 == b1 - b0):
                keep += range(a0, a1)          # same-length replace = typo fix
            elif op == "replace":
                kept, extra = _fuzzy(orig[a0:a1], edited[b0:b1])
                keep += [a0 + k for k in kept]
                if extra:
                    notes.append(f"{cid}: text with no audio ignored: {' '.join(extra)!r}")
            elif op == "insert":
                notes.append(f"{cid}: text with no audio ignored: {' '.join(edited[b0:b1])!r}")
        edits.append(ClipEdit(cid, [i for i in keep if orig[i]], notes))
    return edits
