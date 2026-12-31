"""Conservative word remapping for staged split transcripts.

No episode I/O. Validate the complete mapping before publishing any audio or transcript.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from typing import Protocol
from unicodedata import normalize


class Word(Protocol):
    start: float
    end: float
    text: str


@dataclass(frozen=True)
class PieceTranscript:
    clip_id: str
    start: float
    end: float
    words: list[Word]


class UnmappedEdit(ValueError):
    """The edit cannot be mapped uniquely without risking its meaning."""


def _key(word: Word) -> str:
    # Conservative: keep punctuation and accents; only normalize Unicode/case/spacing.
    return normalize("NFC", word.text.strip()).casefold()


def _span(word: Word) -> tuple[float, float]:
    a, b = word.start, word.end
    if not (isfinite(a) and isfinite(b) and 0 <= a < b):
        raise UnmappedEdit("Invalid word timing")
    return a, b


def _matches(old: Word, new: Word, offset: float, tolerance: float) -> bool:
    if not _key(old) or _key(old) != _key(new):
        return False
    a, b = _span(old)
    c, d = _span(new)
    c, d = c + offset, d + offset
    return min(b, d) > max(a, c) and abs((a + b - c - d) / 2) <= tolerance


def validate_boundaries(old_words: list[Word], required: set[int],
                        boundaries: list[tuple[float, float]]) -> None:
    for i in required:
        if not 0 <= i < len(old_words):
            raise UnmappedEdit("Invalid edited word index")
        a, b = _span(old_words[i])
        if sum(start <= a and b <= end for start, end in boundaries) != 1:
            raise UnmappedEdit(f"Edited word {i} crosses a split boundary")


def remap_edits(old_words: list[Word], pieces: list[PieceTranscript],
                old_cut: set[int], old_default: set[int], corrections: dict[int, str],
                new_defaults: dict[str, set[int]], *, tolerance: float = .35
                ) -> tuple[dict[str, set[int]], dict[str, dict[int, str]]]:
    """Transfer each manual cut/keep override and correction, or reject the whole mapping.

    A matching old word must lie entirely inside one piece; a new word must match
    its original token and time, and there must be no alternative old/new match.
    Auto-cut defaults for the new pieces are retained except for manual overrides.
    """
    if not isfinite(tolerance) or tolerance <= 0:
        raise ValueError("Invalid alignment tolerance")
    if len({p.clip_id for p in pieces}) != len(pieces):
        raise ValueError("Duplicate piece IDs")
    required = (old_cut ^ old_default) | set(corrections)
    validate_boundaries(old_words, required, [(p.start, p.end) for p in pieces])
    cut = {p.clip_id: set(new_defaults[p.clip_id]) for p in pieces}
    text: dict[str, dict[int, str]] = {}
    # Index old words by original token to avoid comparing every word of long recordings.
    old_by_key: dict[str, list[int]] = {}
    for i, word in enumerate(old_words):
        old_by_key.setdefault(_key(word), []).append(i)
    maps = {}
    used = set()
    last_index: dict[str, int] = {}
    for i in sorted(required):
        old = old_words[i]
        a, b = _span(old)
        containing = [p for p in pieces if p.start <= a and b <= p.end]
        if len(containing) != 1:
            raise UnmappedEdit(f"Edited word {i} crosses a split boundary")
        p = containing[0]
        match = [j for j, word in enumerate(p.words)
                 if p.start + word.end <= p.end and _matches(old, word, p.start, tolerance)]
        if len(match) != 1:
            raise UnmappedEdit(f"Edited word {i} has no unique new match")
        j = match[0]
        rivals = [k for k in old_by_key[_key(old)] if _matches(old_words[k], p.words[j], p.start, tolerance)]
        if rivals != [i] or (p.clip_id, j) in used:
            raise UnmappedEdit(f"Edited word {i} has an ambiguous old match")
        if j <= last_index.get(p.clip_id, -1):
            raise UnmappedEdit(f"Edited word {i} would reverse transcript order")
        last_index[p.clip_id] = j
        maps[i] = (p.clip_id, j)
        used.add((p.clip_id, j))
    for i, (cid, j) in maps.items():
        if i in old_cut ^ old_default:
            if i in old_cut:
                cut[cid].add(j)
            else:
                cut[cid].discard(j)
        if i in corrections:
            text.setdefault(cid, {})[j] = corrections[i]
    return cut, text
