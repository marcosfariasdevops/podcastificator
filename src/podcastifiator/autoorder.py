"""Guess a play order and a speaker for raw files that arrive without NNN_Speaker names.

Fallback chain, pure and offline (the only I/O is the injected `probe`):
  0. Files already matching the format's clip_pattern keep their number and speaker.
  1. Clues: a WhatsApp counter in the name (date, then counter), else the container creation_time tag.
     Used when every unnumbered file has a clue. File mtime is never a clue.
  2. Alternation: clue-less files are slotted between the clued ones (the anchors) by alternating speakers.
  3. Otherwise anchors first, then the clue-less files in name order, flagged uncertain.
Every guess becomes a warning. The result is an `AutoOrder` that round-trips through episode.yaml; later steps
(rename in `new`, content ordering in `prepare`, the web editor) build on it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import timezone
from pathlib import Path

from . import audio
from .clips import AUDIO_EXT
from .config import Format

UNKNOWN = "Unknown"
WHATSAPP_RE = re.compile(r"(?:PTT|AUD)-(\d{8})-WA(\d+)", re.I)
# provenance: how a clip got its place. Guesses are shown in a warning colour.
NUMBERED, TIMESTAMP, ALTERNATION, RECEIVED, CONTENT = "numbered", "timestamp", "alternation", "received", "content"
# order methods: keys of AutoOrder.orders, in the order the UI lists them
ORDER_METHODS = ("received", "timestamp", "alternation", "heuristic", "claude")
METHOD_LABELS = {"received": "Off (as received)", "timestamp": "Timestamps", "alternation": "Alternation",
                 "heuristic": "Content (heuristic)", "claude": "Content (Claude)"}
_GUESS_METHODS = {ALTERNATION, RECEIVED, CONTENT}


def _key(clip_id: str) -> tuple[int, ...]:
    return tuple(int(p) for p in clip_id.split("."))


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

    def comments(self) -> dict[str, str]:
        return {p.clip_id: p.describe() for p in self.placements}

    def to_yaml(self) -> dict:
        return {
            "uncertain": self.uncertain,
            "clips": {p.clip_id: {"original": p.original, "speaker": p.speaker, "method": p.method,
                                  "guess": p.guess, "clue": p.clue} for p in self.placements},
            "orders": {m: list(ids) for m, ids in self.orders.items()},
            "unavailable": dict(self.unavailable),
            "warnings": list(self.warnings),
        }

    @classmethod
    def from_yaml(cls, d: dict) -> "AutoOrder":
        clips = d.get("clips") or {}
        placements = [
            Placement(c["original"], str(cid), c["speaker"], c["method"], bool(c["guess"]), c.get("clue"))
            for cid, c in sorted(clips.items(), key=lambda kv: _key(str(kv[0])))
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
        return None, f"need exactly two speakers, found {len(counts)}", False
    (a, na), (b, nb) = counts.items()
    if UNKNOWN in counts:
        return None, "a speaker is Unknown", False
    reason = f"speakers cannot alternate ({a} {na}, {b} {nb})"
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
    if items:
        by_date: dict[str, set[int]] = {}
        for it in items:
            if it.clue_key:
                by_date.setdefault(it.clue_key[0], set()).add(it.clue_key[1])
        for d, kinds in sorted(by_date.items()):
            if len(kinds) > 1:
                warnings.append(f"mixed WhatsApp and creation_time clues on {d[:4]}-{d[4:6]}-{d[6:]}: "
                                "WhatsApp files placed first")
                uncertain = True
        anchors = sorted((i for i in items if i.clue_key), key=lambda i: i.clue_key)
        clueless = [i for i in items if not i.clue_key]
        if not clueless:
            ordered, method_order = anchors, "timestamp"
            unavailable["alternation"] = "not needed: every file had a clue"
        else:
            unavailable["timestamp"] = f"{len(clueless)} file(s) have no clue: " + ", ".join(i.file.name for i in clueless)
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
    used = {_key(cid)[0] for _, cid, _ in numbered}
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
    placements.sort(key=lambda p: _key(p.clip_id))

    by_name = {p.original: p for p in placements}
    for f, p in unknown_names:
        warnings.append(f"{f.name}: no speaker_rules entry matches (codec {p.codec}, handler {p.handler}); "
                        f"named {by_name[f.name].clip_id}_Unknown, rename it before prepare")
    for p in placements:
        if p.guess:
            warnings.append(f"{p.target_name()} ← {p.original} (placed by {p.method}, check it)")
    if uncertain and any(p.method in (ALTERNATION, RECEIVED) for p in placements):
        warnings.append("order is uncertain: prepare will try to order clips by content")

    orders = {"received": [by_name[f.name].clip_id for f in files]}
    if method_order:
        orders[method_order] = [p.clip_id for p in placements]
    if items:
        why = "runs in prepare" if uncertain else "not needed: the order was certain"
        unavailable["heuristic"] = unavailable["claude"] = why
    return AutoOrder(placements, orders, unavailable, uncertain, warnings)
