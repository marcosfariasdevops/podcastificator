"""Score the content orderers on episodes whose clips are already in their true (numbered) order.

Each run shuffles the clips, renumbers them in the shuffled order (so ids give nothing away), asks the
heuristic and the local model for an order, and compares with the truth.
Usage: uv run python scripts/eval_order.py ~/Projects/podcastificator/episodes/* [--runs 3]
"""

import argparse
import random
import time
from itertools import combinations
from pathlib import Path

from podcastificator import contentorder
from podcastificator.episode import Episode


def pairwise(got: list[str], truth: list[str]) -> float:
    """Fraction of clip pairs in the right relative order: 1.0 perfect, ~0.5 random."""
    pos = {c: n for n, c in enumerate(got)}
    pairs = list(combinations(truth, 2))
    return sum(pos[a] < pos[b] for a, b in pairs) / len(pairs)


assert pairwise(["1", "2", "3"], ["1", "2", "3"]) == 1.0 and pairwise(["3", "2", "1"], ["1", "2", "3"]) == 0.0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("episodes", nargs="+", type=Path)
    ap.add_argument("--runs", type=int, default=3)
    a = ap.parse_args()
    why = contentorder.llm_unavailable()
    print(f"model {contentorder.model()}: {why or 'ready'}")
    totals: dict[str, list[float]] = {}
    for root in a.episodes:
        clips = Episode.open(root).sources()[0]
        truth = [contentorder.Item(cid, spk, " ".join(w.text.strip() for w in s.words)) for cid, (spk, s) in clips.items()]
        for run in range(a.runs):
            shuffled = random.Random(run).sample(truth, len(truth))
            alias = {f"{n + 1:03}": i.clip_id for n, i in enumerate(shuffled)}
            items = [contentorder.Item(new, i.speaker, i.text) for new, i in zip(alias, shuffled)]
            want = [i.clip_id for i in truth]
            orderers = {"shuffled": lambda: list(alias), "heuristic": lambda: contentorder.heuristic(items, set(alias))}
            if not why:
                orderers["llm"] = lambda: contentorder.llm(items, set(alias), contentorder._ollama_ask)
            for name, f in orderers.items():
                t = time.monotonic()
                try:
                    got = [alias[c] for c in f()]
                    score, note = pairwise(got, want), " ".join(got)
                except contentorder.Unavailable as e:
                    score, note = 0.0, str(e)
                totals.setdefault(name, []).append(score)
                print(f"{root.name[:40]:40} run {run} {name:9} pairs {score:4.0%}  {time.monotonic() - t:5.1f}s  {note}")
    print("\nmean pairwise order:", "  ".join(f"{n} {sum(v) / len(v):.0%}" for n, v in totals.items()))


if __name__ == "__main__":
    main()
