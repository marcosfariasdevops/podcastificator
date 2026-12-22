"""Guess a play order and a speaker for raw files that arrive without NNN_Speaker names.

Fallback chain, pure and offline (the only I/O is the injected `probe`):
  0. Files already matching the format's clip_pattern keep their number and speaker.
  1. Clues: a WhatsApp counter in the name (date, then counter), else the container creation_time tag.
     Used when every unnumbered file has a clue. File mtime is never a clue. When the clues hardly alternate
     between two speakers, each recorded in a session of their own: the clues then order each speaker's files,
     the speakers are interleaved, and the order is uncertain (prepare matches answers to questions by content).
  2. Alternation: clue-less files are slotted between the clued ones (the anchors) by alternating speakers.
  3. Otherwise anchors first, then the clue-less files in name order, flagged uncertain.
Every guess becomes a warning. The result is an `AutoOrder` that round-trips through episode.yaml; later steps
(rename in `new`, content ordering in `prepare`, the web editor) build on it.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import timezone
from itertools import zip_longest
from pathlib import Path

from . import audio, i18n
from .clips import AUDIO_EXT, clip_key
from .config import Format

UNKNOWN = "Unknown"
WHATSAPP_RE = re.compile(r"(?:PTT|AUD)-(\d{8})-WA(\d+)", re.I)
# provenance: how a clip got its place. Guesses are shown in a warning colour.
NUMBERED, TIMESTAMP, ALTERNATION, RECEIVED, CONTENT = "numbered", "timestamp", "alternation", "received", "content"
SPLIT = "split"  # a piece cut from a long clip by `podcastificator split`
# order methods: keys of AutoOrder.orders, in the order the UI lists them
ORDER_METHODS = ("received", "timestamp", "alternation", "heuristic", "llm")
METHOD_LABELS = {"received": "Off (as received)", "timestamp": "Timestamps", "alternation": "Alternation",
                 "heuristic": "Content (heuristic)", "llm": "Content (local model)"}
_GUESS_METHODS = {ALTERNATION, RECEIVED, CONTENT}


@dataclass
class Placement:
    original: str        # source file name as received, e.g. "PTT-20261106-WA0012.opus"
    clip_id: str         # "005"
    speaker: str         # "Guest" or UNKNOWN
    method: str          # NUMBERED | TIMESTAMP | ALTERNATION | RECEIVED | CONTENT
    guess: bool          # True for ALTERNATION / RECEIVED / CONTENT and for any guessed speaker
    clue: str | None = None   # "WhatsApp 2026-11-06 #12", "creation_time 2026-11-06 09:12:03", None

    @property
    def label(self) -> str:
        return f"{self.clip_id}_{self.speaker}"

    def target_name(self) -> str:
        return self.label + Path(self.original).suffix

    def describe(self) -> str:
        tag = f"{self.method} (guess)" if self.guess else self.method
        clue = f" ({self.clue})" if self.clue else ""
        return f"{tag}: {self.original}{clue}"


@dataclass
class AutoOrder:
    placements: list[Placement] = field(default_factory=list)   # in final play order (= clip id order)
    orders: dict[str, list[str]] = field(default_factory=dict)  # method -> every clip id, in that method's order
    unavailable: dict[str, str] = field(default_factory=dict)   # method -> why it has no order
    uncertain: bool = False                                     # True -> prepare runs content ordering
    warnings: list[str] = field(default_factory=list)

    def by_id(self) -> dict[str, Placement]:
        return {p.clip_id: p for p in self.placements}

    def sequenced(self) -> set[str]:
        """Clips from separate recording sessions: their place is a guess, their order within their speaker is not."""
        return {p.clip_id for p in self.placements if p.clue and p.method in (ALTERNATION, CONTENT)}

    def comments(self) -> dict[str, str]:
        return {p.clip_id: p.describe() for p in self.placements}

    def to_yaml(self) -> dict:
        return {
            "uncertain": self.uncertain,
            "clips": {p.clip_id: {"original": p.original, "speaker": p.speaker, "method": p.method,
                                  "guess": p.guess, "clue": p.clue} for p in self.placements},
            "orders": {m: list(ids) for m, ids in self.orders.items()},
            "unavailable": {m: str(r) for m, r in self.unavailable.items()},   # plain strings: YAML cannot hold a Note
            "warnings": [str(w) for w in self.warnings],
        }

    @classmethod
    def from_yaml(cls, d: dict) -> "AutoOrder":
        clips = d.get("clips") or {}
        placements = [
            Placement(c["original"], str(cid), c["speaker"], c["method"], bool(c["guess"]), c.get("clue"))
            for cid, c in sorted(clips.items(), key=lambda kv: clip_key(str(kv[0])))
        ]
        return cls(placements, {m: [str(i) for i in ids] for m, ids in (d.get("orders") or {}).items()},
                   dict(d.get("unavailable") or {}), bool(d.get("uncertain", False)), list(d.get("warnings") or []))


@dataclass
class _Item:
    file: Path
    speaker: str
    clue_key: tuple | None
    clue: str | None
    method: str = TIMESTAMP


def _clue(f: Path, p) -> tuple[tuple | None, str | None]:
    m = WHATSAPP_RE.search(f.name)
    if m:
        d = m[1]
        return (d, 0, int(m[2])), f"WhatsApp {d[:4]}-{d[4:6]}-{d[6:]} #{int(m[2])}"
    ct = p.creation_time
    if ct is not None:
        u = ct.astimezone(timezone.utc)
        return (u.strftime("%Y%m%d"), 1, u.timestamp()), f"creation_time {u:%Y-%m-%d %H:%M:%S}"
    return None, None


def _alternate(anchors: list[_Item], clueless: list[_Item]) -> tuple[list[_Item] | None, str, bool]:
    """Returns (order or None, reason when None, uncertain)."""
    everyone = anchors + clueless
    counts: dict[str, int] = {}
    for it in sorted(everyone, key=lambda i: i.file.name):
        counts[it.speaker] = counts.get(it.speaker, 0) + 1
    if len(counts) != 2:
        return None, i18n.Note("sort.two_speakers", n=len(counts)), False
    (a, na), (b, nb) = counts.items()
    if UNKNOWN in counts:
        return None, i18n.Note("sort.speaker_unknown"), False
    reason = i18n.Note("sort.cannot_alternate", a=a, na=na, b=b, nb=nb)
    if abs(na - nb) > 1:
        return None, reason, False
    uncertain = False
    if na != nb:
        first = a if na > nb else b
    elif anchors:
        first = anchors[0].speaker
    else:
        first, uncertain = a, True
    pattern = [first if i % 2 == 0 else (b if first == a else a) for i in range(na + nb)]
    queues = {s: [i for i in sorted(clueless, key=lambda i: i.file.name) if i.speaker == s] for s in counts}
    if any(len(q) >= 2 for q in queues.values()):
        uncertain = True
    todo, out = list(anchors), []
    for s in pattern:
        if todo and todo[0].speaker == s:
            out.append(todo.pop(0))
        elif queues[s]:
            it = queues[s].pop(0)
            it.method = ALTERNATION
            out.append(it)
        else:
            return None, reason, False
    return out, "", uncertain


def _separate_sessions(ordered: list[_Item]) -> bool:
    """True when files sorted by clue hardly alternate between two known speakers, so that each one recorded in a
    session of their own (every question, then every answer) and the clues say nothing about who follows whom."""
    counts = Counter(i.speaker for i in ordered)
    if len(counts) != 2 or UNKNOWN in counts or min(counts.values()) < 2:
        return False
    switches = sum(a.speaker != b.speaker for a, b in zip(ordered, ordered[1:]))
    return switches <= min(counts.values()) / 2   # a clip recorded again later adds switches, so a few are allowed


def _interleave(ordered: list[_Item], fmt: Format) -> list[_Item]:
    """Alternate the two speakers, each in clue order. The one with more files starts, else the format's first."""
    counts = Counter(i.speaker for i in ordered)
    known = list(fmt.speakers)
    first, second = sorted(counts, key=lambda s: (-counts[s], known.index(s) if s in known else len(known)))
    pairs = zip_longest(*([i for i in ordered if i.speaker == s] for s in (first, second)))
    return [i for pair in pairs for i in pair if i]


def plan(files: list[Path], fmt: Format, probe=audio.probe) -> AutoOrder:
    files = sorted((f for f in files if f.suffix.lower() in AUDIO_EXT), key=lambda f: f.name)
    numbered: list[tuple[Path, str, str]] = []
    items: list[_Item] = []
    warnings: list[str] = []
    unknown_names: list[tuple[Path, object]] = []
    for f in files:
        m = fmt.clip_re.match(f.stem)
        if m:
            numbered.append((f, m["order"], m["speaker"]))
            continue
        p = probe(f)
        spk = fmt.guess_speaker(p)
        if spk is None:
            spk = UNKNOWN
            unknown_names.append((f, p))
        key, text = _clue(f, p)
        items.append(_Item(f, spk, key, text))

    uncertain = False
    unavailable: dict[str, str] = {}
    ordered: list[_Item] = []
    method_order: str | None = None   # key of AutoOrder.orders to fill with the final order
    by_clue: list[_Item] = []         # the plain clue order, when the final order is not it
    if items:
        by_date: dict[str, set[int]] = {}
        for it in items:
            if it.clue_key:
                by_date.setdefault(it.clue_key[0], set()).add(it.clue_key[1])
        for d, kinds in sorted(by_date.items()):
            if len(kinds) > 1:
                warnings.append(i18n.Note("warn.mixed_clues", date=f"{d[:4]}-{d[4:6]}-{d[6:]}"))
                uncertain = True
        anchors = sorted((i for i in items if i.clue_key), key=lambda i: i.clue_key)
        clueless = [i for i in items if not i.clue_key]
        if not clueless and _separate_sessions(anchors):
            by_clue, ordered, method_order = anchors, _interleave(anchors, fmt), "alternation"
            for i in ordered:
                i.method = ALTERNATION
            uncertain = True
            warnings = [i18n.Note("warn.separate_sessions")]   # no mixed-clues warning: nothing was placed first
        elif not clueless:
            ordered, method_order = anchors, "timestamp"
            unavailable["alternation"] = i18n.Note("sort.every_clue")
        else:
            unavailable["timestamp"] = i18n.Note("sort.no_clue", n=len(clueless), names=", ".join(i.file.name for i in clueless))
            alt, why, amb = _alternate(anchors, clueless)
            if alt is not None:
                ordered, method_order = alt, "alternation"
                uncertain = uncertain or amb
            else:
                unavailable["alternation"] = why
                for i in clueless:
                    i.method = RECEIVED
                ordered = anchors + clueless
                uncertain = True

    # numbering: numbered files keep theirs, the rest take the lowest free top-level numbers
    used = {clip_key(cid)[0] for _, cid, _ in numbered}
    n, assigned = 0, []
    for _ in ordered:
        n += 1
        while n in used:
            n += 1
        assigned.append(f"{n:03d}")
    placements = [Placement(f.name, cid, spk, NUMBERED, False) for f, cid, spk in numbered]
    for it, cid in zip(ordered, assigned):
        placements.append(Placement(it.file.name, cid, it.speaker, it.method,
                                    it.method in _GUESS_METHODS or it.speaker == UNKNOWN, it.clue))
    placements.sort(key=lambda p: clip_key(p.clip_id))

    by_name = {p.original: p for p in placements}
    for f, p in unknown_names:
        warnings.append(i18n.Note("warn.no_speaker_rule", name=f.name, codec=p.codec, handler=p.handler,
                                  clip=by_name[f.name].clip_id))
    speakers = {p.speaker for p in placements}
    if items and len(placements) > 1 and len(fmt.speakers) > 1 and len(speakers) == 1 and UNKNOWN not in speakers:
        warnings.append(i18n.Note("warn.one_speaker", speaker=placements[0].speaker))
    for p in placements:
        if p.guess and not (by_clue and p.method == ALTERNATION):   # separate sessions: one warning covers them all
            warnings.append(i18n.Note("warn.placed_by", target=p.target_name(), original=p.original,
                                  method=i18n.Note("sort.method." + p.method)))
    if uncertain and any(p.method in (ALTERNATION, RECEIVED) for p in placements):
        warnings.append(i18n.Note("warn.order_uncertain"))

    orders = {"received": [by_name[f.name].clip_id for f in files]}
    if method_order:
        orders[method_order] = [p.clip_id for p in placements]
    if by_clue:
        ids = iter([by_name[i.file.name].clip_id for i in by_clue])
        taken = {cid for _, cid, _ in numbered}
        orders["timestamp"] = [p.clip_id if p.clip_id in taken else next(ids) for p in placements]
    if items:
        why = i18n.Note("sort.runs_in_prepare" if uncertain else "sort.order_certain")
        unavailable["heuristic"] = unavailable["llm"] = why
    return AutoOrder(placements, orders, unavailable, uncertain, warnings)
