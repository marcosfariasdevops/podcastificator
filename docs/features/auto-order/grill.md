# Grill: auto-order raw clips

Goal: when raw files arrive without `NNN_Speaker` names, guess their play order (and speaker) through a fallback
chain, and let the user compare/switch orders in the web editor.

Evidence (samples/bom-dia-cuite/2026-11-06/raw): Host clips are iPhone m4a (`handler_name=Core Media Audio`) with
`creation_time` tags seconds apart, in the correct order (export/send time, not record time). Guest clips are mp3
with no tags at all. File mtimes are reset by download/copy and carry no information.

## Decisions

**Q1 When ordering runs.** Steps 1–3 run in `podcastifiator new`, which renames the copies in `raw/` to
`NNN_Speaker.ext`. Step 4 (content) needs transcripts, so it runs in `prepare`, only reorders a *fresh* `edit.md`
(never a user-edited one), and only when `new` flagged the order as uncertain.

**Q2 Numbered files win.** A source file already matching `clip_pattern` keeps its number. Only non-matching files
are auto-ordered. If all files are unnumbered, the whole set is.

**Q3 Chain and fallthrough.**
1. *Clues*: WhatsApp counter in the name (`PTT-YYYYMMDD-WANNNN`, `AUD-YYYYMMDD-WANNNN`, date then counter), then
   the container `creation_time` tag. mtime is NOT a clue. Step 1 fails when any unnumbered file has no clue.
2. *Alternation*: place clue-less files by alternating Host/Guest, using clued files as anchors. Fails when the
   speaker counts cannot alternate (differ by more than one) or the clue-less files share a speaker and need an
   order among themselves. Then the episode is flagged "uncertain" for step 4.
3. Every guess prints a warning, e.g. `005_Guest ← guest-a.mp3 (placed by alternation, check it)`.

**Q4 Speaker guess.** A format key `speaker_rules`, e.g.
`[{codec: aac, handler: Core Media, speaker: Host}, {default: Guest}]`. With no matching rule the speaker is
`Unknown` with a warning and `prepare` refuses until the user renames. `formats/bom-dia-cuite.yaml` gets
Host = aac/Core Media, default Guest.

**Q5 Content ordering (step 4).** Both: a heuristic always runs (opening greeting first, goodbye last, a weak
question→answer adjacency score); Claude via the Anthropic SDK is used when `ANTHROPIC_API_KEY` is set. The result
always adds a note in `edit.md` that the order was guessed.

**Q6 Confirmation.** `new` prints the proposed order and proceeds without prompting. `new --dry-run` previews only.

**Q7 UI toggle.** The web editor header gets a **Sorting** selector showing the active method. Options:
**Off (as received)** = original source file name order, plus one entry per method that produced an order for this
episode. Methods that could not run are greyed with the reason (e.g. "content: no API key"). Choosing one reorders
the clip list in the page only; Save writes it; Ctrl+Z undoes. One click off, one click back on.

**Q8 Storage.** `new` writes `auto_order:` to `episode.yaml`: original name → clip id, the method that placed each
clip, and each method's proposed order. `prepare` adds the content order there.

**Q9 Provenance display.** Each clip card shows a badge (`numbered`, `timestamp`, `alternation`, `content`), warning
colour for guesses. `edit.md` gets a comment on each `## ` heading with the same info.

## Assumptions (planner applies)

- Claude model for content ordering: `claude-haiku-5-5` (cheap, 10-ish short transcripts). `anthropic` is an
  optional dependency (extra `[llm]`); absence behaves like no API key.
- Tests must not hit the network: the LLM call sits behind a seam that tests replace.
- ffprobe is reachable via the bundled `static_ffmpeg` (see `src/podcastifiator/audio.py`).
- Choosing an order in the UI changes only `edit.md` section order; files in `raw/` are never renamed again.
- Episodes created before this feature have no `auto_order:`; the UI selector then shows only the current order
  and stays hidden or disabled.
