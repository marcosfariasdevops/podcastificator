---
id: 003.1
title: prepare reorders a fresh edit.md by content when the order is uncertain, and records it
wave: 003
depends_on: [001.1, 001.2, 002.1, 002.2]
---

## Goal

This is step 4 of the chain. When `prepare` writes a *fresh* `edit.md`, meaning the file is missing or
`--reset-edit` was passed, and `episode.yaml`'s `auto_order.uncertain` is true, `prepare` runs
`contentorder.propose` on the transcripts. It writes the sections in the content order, adds a note that the order
was guessed, and stores the content orders and their availability reasons back in `episode.yaml`. Every fresh
`edit.md` of an episode that has `auto_order` also carries a provenance comment on each `## ` heading. An edit.md
the user already has is never reordered.

## Scope

In scope:
- `Episode.prepare` and its helpers in `episode.py`.
- Tests.

Not in scope:
- Renaming files in `raw/`. Files keep their numbers; only the order of the sections in `edit.md` changes.
- The UI (003.2).
- Docs (003.3).

## Files

- `src/podcastifiator/episode.py`
- `tests/test_prepare_order.py`

## Steps

1. Change the signature of `Episode.prepare(..., ask=None)`. `ask` is the seam passed through to
   `contentorder.propose`. Tests pass a fake; the CLI passes nothing.
2. The Unknown guard from 002.1 stays first. In the branch that writes a fresh edit.md, build
   `rows = [(p.clip.id, p.clip.speaker, p.words, autocut.suggest(...)) for p in ready]`, as now. Then:
   ```python
   auto = self.auto_order                    # AutoOrder | None (property from 002.1)
   note = None
   if auto and auto.uncertain:
       place = auto.by_id()
       movable = {cid for cid, p in place.items() if p.method in (autoorder.ALTERNATION, autoorder.RECEIVED, autoorder.CONTENT)}
       items = [contentorder.Item(cid, spk, " ".join(w.text.strip() for w in words)) for cid, spk, words, _ in rows]
       prop = contentorder.propose(items, movable, ask=ask)
       method = "claude" if "claude" in prop.orders else "heuristic"
       auto.orders.pop("heuristic", None); auto.orders.pop("claude", None)
       auto.orders.update(prop.orders)
       for m in ("heuristic", "claude"):
           auto.unavailable.pop(m, None)
       auto.unavailable.update(prop.unavailable)
       for cid in movable: place[cid].method = autoorder.CONTENT   # guess stays True
       order = prop.orders[method]
       rows.sort(key=lambda r: order.index(r[0]))
       note = (f"Section order guessed from content ({autoorder.METHOD_LABELS[method]}); "
               "check it, or pick another order under Sorting in `podcastifiator edit`.")
       self.meta["auto_order"] = auto.to_yaml(); self.save_meta()
       warnings.append(f"edit.md sections ordered by {autoorder.METHOD_LABELS[method]}, check the order")
       if "claude" in prop.unavailable: warnings.append(f"content (Claude) not used: {prop.unavailable['claude']}")
   provenance = auto.comments() if auto else None
   self.edit_md.write_text(editdoc.write(self.title, rows, provenance=provenance, note=note))
   ```
   Clips whose ids are in `rows` but not in `auto` (added by hand after `new`) get no comment and count as fixed.
   Filter `movable` to ids that are actually in `rows`.
3. When edit.md already exists and `reset_edit` is false, nothing changes: no content ordering runs and
   `episode.yaml` is not written. When `auto` exists but is not uncertain, write the provenance comments only, and
   leave `episode.yaml` alone.
4. Tests in `tests/test_prepare_order.py`.
   - Make an episode folder by hand: `raw/` holds 1-second ffmpeg sine tones named `001_Host.wav`,
     `002_Guest.wav`, `003_Host.wav`, `004_Guest.wav` (see `tone()` in `tests/test_prepared.py`).
   - `episode.yaml` uses the format `bom-dia-cuite` and an `auto_order` dict. Write that dict through
     `autoorder.AutoOrder(...).to_yaml()`: 001 and 003 are `timestamp`, 002 and 004 are `alternation` with
     `guess: true`, and `uncertain: true`.
   - A `FakeTranscriber`, whose `key="fake"`, maps the wav name (`work/<label>.wav`) to fixed text. Give 004 the
     greeting ("bom dia gente, tudo bem?") and 002 the goodbye ("obrigada, tchau"), so the heuristic swaps them.
   - Always call `monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)`.

   Write these tests:
   - `test_uncertain_episode_gets_a_content_order_in_a_fresh_edit_md`: the section ids in edit.md come out as
     001, 004, 003, 002. Use `editdoc.SECTION_RE.findall`. `editdoc.selection` still parses it, and the note text
     `Section order guessed from content` is present.
   - `test_content_orders_and_reasons_are_stored_in_episode_yaml`: `orders["heuristic"]` is present,
     `unavailable["claude"] == "no API key"`, and clips 002 and 004 have method `content`.
   - `test_claude_order_wins_when_it_answers`: pass `ask=lambda prompt: '["001","002","003","004"]'`.
     `orders["claude"]` is stored, and edit.md follows it.
   - `test_existing_edit_md_is_never_reordered`: write edit.md, then run prepare again. The file is byte-identical
     and `episode.yaml` is unchanged.
   - `test_certain_episode_keeps_file_order_and_gets_provenance_comments`: with `uncertain: false`, the sections
     come in id order, every heading has `<!-- order:`, and `episode.yaml` is unchanged.
   - `test_episode_without_auto_order_writes_edit_md_as_before`: there are no `<!-- order:` comments.

## Acceptance

```sh
uv run pytest -q tests/test_prepare_order.py
uv run pytest -q tests/test_prepare_order.py::test_existing_edit_md_is_never_reordered tests/test_prepare_order.py::test_uncertain_episode_gets_a_content_order_in_a_fresh_edit_md
uv run pytest -q
```

## Risks

- `--reset-edit` on an uncertain episode runs content ordering again. Calling Claude again is acceptable, and
  the result replaces the stored content orders.
- `uncertain` stays true after content ordering, because content is still a guess. That keeps the badges in the
  warning colour.
- The format's real filter chains (`afftdn`, `loudnorm`) run on the test tones. That costs about one second per
  clip, the same as `tests/test_prepared.py`.
