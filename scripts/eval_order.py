"""Score the clip orderers on edited episodes, against the order of the sections in edit.md (clips left out of it, and
episodes without one, are skipped).

Two situations, the clip numbers hidden in both:
  recording clues   the files keep their creation_time tags: autoorder.plan places them, then the heuristic runs as in
                    prepare. Once with the speakers known, once with the format's speaker_rules guessing them.
  no clues          the clips are shuffled, and the heuristic and the local model order them from what they say.
Usage: uv run python scripts/eval_order.py ~/Projects/podcastificator/episodes/* [--runs 3]
"""

import argparse
import random
import time
from dataclasses import replace
from itertools import combinations
from pathlib import Path

from podcastificator import audio, autoorder, contentorder, editdoc
from podcastificator.config import SpeakerRule
from podcastificator.episode import Episode


def pairwise(got: list[str], truth: list[str]) -> float:
    """Fraction of clip pairs in the right relative order: 1.0 perfect, ~0.5 random."""
    pos = {c: n for n, c in enumerate(got)}
    pairs = list(combinations(truth, 2))
    return sum(pos[a] < pos[b] for a, b in pairs) / len(pairs)


assert pairwise(["1", "2", "3"], ["1", "2", "3"]) == 1.0 and pairwise(["3", "2", "1"], ["1", "2", "3"]) == 0.0


def from_clues(ep: Episode, truth: list[contentorder.Item], known: bool) -> tuple[list[str], list[str]]:
    """(the order `new` gives the files, the order prepare gives edit.md), as the episode's own clip ids."""
    text = {i.clip_id: i for i in truth}
    src = {c.id: c.src for c in ep.clips()[0] if c.id in text}
    names = {f"file{n:03}{src[cid].suffix}": cid for n, cid in enumerate(random.Random(0).sample(sorted(src), len(src)))}
    probes = {name: audio.probe(src[cid]) for name, cid in names.items()}
    fmt = ep.fmt
    if known:   # the speaker stands in for the codec, which one rule per speaker then matches
        probes = {name: replace(p, codec=text[names[name]].speaker) for name, p in probes.items()}
        fmt = replace(fmt, speaker_rules=tuple(SpeakerRule(codec=s, speaker=s) for s in {i.speaker for i in truth}))
    auto = autoorder.plan([Path(n) for n in names], fmt, lambda f: probes[f.name])
    real = {p.clip_id: names[p.original] for p in auto.placements}
    planned = [real[p.clip_id] for p in auto.placements]
    if not auto.uncertain:
        return planned, planned
    items = [contentorder.Item(p.clip_id, p.speaker, text[real[p.clip_id]].text) for p in auto.placements]
    movable = {p.clip_id for p in auto.placements if p.method != autoorder.TIMESTAMP}
    return planned, [real[c] for c in contentorder.heuristic(items, movable, auto.sequenced(), next(iter(ep.fmt.speakers), None))]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("episodes", nargs="+", type=Path)
    ap.add_argument("--runs", type=int, default=3)
    a = ap.parse_args()
    why = contentorder.llm_unavailable()
    print(f"model {contentorder.model()}: {why or 'ready'}")
    totals: dict[str, list[float]] = {}

    def report(root: Path, run: str, name: str, got: list[str], want: list[str], took: float = 0.0, note: str = "") -> None:
        score = pairwise(got, want) if got else 0.0
        totals.setdefault(name, []).append(score)
        print(f"{root.name[:32]:32} {run:6} {name:24} pairs {score:4.0%}  {took:5.1f}s  {note or ' '.join(got)}")

    for root in a.episodes:
        if not (root / "episode.yaml").is_file() or not (root / "edit.md").is_file():
            continue
        ep = Episode.open(root)
        clips = ep.sources()[0]
        want = [c for c in editdoc.SECTION_RE.findall(ep.edit_md.read_text()) if c in clips]
        if len(want) < 3:
            continue
        truth = [contentorder.Item(c, clips[c][0], " ".join(w.text.strip() for w in clips[c][1].words)) for c in want]
        for known, label in ((True, "speakers known"), (False, "speaker_rules")):
            planned, prepared = from_clues(ep, truth, known)
            report(root, "clues", f"new, {label}", planned, want)
            report(root, "clues", f"prepare, {label}", prepared, want)
        host = next(iter(ep.fmt.speakers), None)
        for run in range(a.runs):
            shuffled = random.Random(run).sample(truth, len(truth))
            alias = {f"{n + 1:03}": i.clip_id for n, i in enumerate(shuffled)}
            items = [contentorder.Item(new, i.speaker, i.text) for new, i in zip(alias, shuffled)]
            orderers = {"shuffled": lambda: list(alias), "heuristic": lambda: contentorder.heuristic(items, set(alias), host=host)}
            if not why:
                orderers["llm"] = lambda: contentorder.llm(items, set(alias), contentorder._ollama_ask)
            for name, f in orderers.items():
                t, note = time.monotonic(), ""
                try:
                    got = [alias[c] for c in f()]
                except contentorder.Unavailable as e:
                    got, note = [], str(e)
                report(root, f"run {run}", name, got, want, time.monotonic() - t, note)
    print("\nmean pairwise order:", "  ".join(f"{n}: {sum(v) / len(v):.0%}" for n, v in totals.items()))


if __name__ == "__main__":
    main()
