"""Suggest cuts for spoken production talk ("vou começar o primeiro áudio agora")."""

from __future__ import annotations

import re
import unicodedata

from .transcribe import Word


def norm(s: str) -> str:
    """Lowercase, strip punctuation; keep accents so regexes can match either form."""
    s = unicodedata.normalize("NFC", s.lower())
    return re.sub(r"[^\w\s?]", "", s).strip()


def suggest(words: list[Word], phrases: list[str], edge_window: float) -> set[int]:
    """Indices of words inside a matching phrase that sits near the clip's start or end."""
    if not words or not phrases:
        return set()
    # Build the clip text and remember which char belongs to which word.
    text, owner = "", []
    for i, w in enumerate(words):
        t = norm(w.text)
        if not t:
            continue
        if text:
            text += " "; owner.append(-1)
        text += t; owner += [i] * len(t)
    clip_end = words[-1].end
    cut: set[int] = set()
    for pat in phrases:
        for m in re.finditer(rf"\b(?:{pat})(?:\s+agora)?\b\??", text):
            idx = {owner[k] for k in range(m.start(), m.end()) if owner[k] >= 0}
            if not idx:
                continue
            a, b = min(idx), max(idx)
            if words[a].start <= edge_window or clip_end - words[b].end <= edge_window:
                cut |= set(range(a, b + 1))
    return cut
