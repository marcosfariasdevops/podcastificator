# Ordering and splitting clips

## Files without numbers

`new` orders the copies in `raw/` and renames them to `NNN_Speaker.ext` through this chain:

1. Numbered files keep their number.
2. Clues: a WhatsApp counter in the name (`PTT-20261106-WA0012`), then the `creation_time` tag. The file's modified
   time is never used.
   When the clues hardly alternate between two speakers, each recorded in a session of their own (every question, then
   every answer). The clues then order each speaker's files, the speakers are interleaved, and the order is uncertain.
   Only files added together are compared: add both speakers' files at once, since clips already in the episode keep
   their numbers.
3. Alternation of Host and Guest around the clued files.
4. In `prepare`, content ordering. It always runs a heuristic: each answer goes after the question it shares the most
   telling words with, greetings first, goodbyes last. For separate sessions each speaker's files stay in recording
   order and only the interleaving changes (unless files without clues were added before the first `prepare`: then every guessed place is
   worked out from content alone); that order is used even when the AI model answers, and the model's stays
   under **Sorting**. Without recording clues it is a rough guess: check it. The AI model is used when it can answer, and only for a fresh `edit.md` when the order was
   uncertain: the local one (Ollama; **Settings → AI → Local AI** picks the instance and the model, default `llama3.2:3b`, and `PODCASTIFICATOR_LLM` overrides it) when its server runs, or the
   Claude, OpenAI or OpenCode API when chosen in **Settings → AI → AI provider**. **Check order with AI** in the editor runs the check.

How a file gets its place, from `new` to `prepare`:

```mermaid
flowchart TD
    f["a file added to the episode"] --> dup{"byte-identical to<br/>one already given?"}
    dup -- yes --> skip["skipped, with a warning"]
    dup -- no --> num{"NNN in its name?"}
    num -- yes --> keep["keeps its number"]
    num -- no --> clue{"WhatsApp counter or<br/>creation_time tag?"}
    clue -- yes --> sess{"two speakers whose<br/>clues hardly alternate?"}
    sess -- no --> clued["placed by the clue"]
    sess -- yes --> inter["speakers interleaved, each in<br/>clue order, a guess"]
    clue -- no --> alt["placed by Host and Guest<br/>alternation, a guess"]
    keep --> spk["speaker from the name,<br/>else speaker_rules"]
    clued --> spk
    alt --> spk
    inter --> spk
    spk --> unc{"prepare: was any place<br/>a guess?"}
    unc -- yes --> fresh{"edit.md written now?"}
    fresh -- yes --> content["content order:<br/>the AI's if it answers, else the heuristic's<br/>(always the heuristic's for separate sessions)"]
    fresh -- no --> left["edit.md left as it is"]
    unc -- no --> check["AI order check, when on:<br/>a warning if it disagrees"]
    content --> edit["sections of edit.md"]
    check --> edit
```

The answer of the AI order check is kept in `episode.yaml`, and the AI is asked again only when the clips, their
transcripts, the instruction, the AI provider (or its base URL) or the model change. **Check order with AI** follows the same rule.

Every guess prints a warning, for example `005_Guest.mp3 ← guest-a.mp3 (placed by alternation, check it)`.
`new --dry-run` previews and writes nothing. The result is recorded under `auto_order:` in `episode.yaml`.
The speaker comes from the format's `speaker_rules`; a file no rule matches is named `NNN_Unknown`, and `prepare`
refuses until it is renamed. When every file gets the same speaker in a format with two or more, a warning says so:
the order depends on who speaks. Each `## ` heading in `edit.md` carries an `<!-- order: ... -->` comment saying how the
clip got its place.

A file that is byte-identical to one already given (a WhatsApp audio downloaded twice, `guest (1).mp3`) is skipped
with a warning before the chain runs, and the copy marked `(1)` is the one dropped. Two identical files already in
`raw/` draw a warning from `prepare`, and the second is not removed.

## One long file

When one speaker sends every answer in one long file, cut it into pieces named to fill the gaps between the other
clips. Say the host sent `001`, `003`, `005` and `007`, and the guest's file is `002_Guest.mp3`:

```bash
uv run podcastificator split episodes/bdc-2026-11-06 002 --dry-run   # shows the pieces, writes nothing
uv run podcastificator split episodes/bdc-2026-11-06 002             # asks first, then writes 002, 004 and 006
```

The pieces take the numbers missing between the other clips, and the source's own number can be reused. `--pieces N` with more pieces than gaps continues past the last clip. The `--fill`
and `--no-fill` flags skip the question. `--no-fill` numbers the pieces `002.1`, `002.2`, and so on instead. Cuts
fall in the longest pauses with speech on both sides. `--at 1:23 --at 3:45` cuts where you say. The original
moves to `raw/original/`, and nothing is deleted. Then run `prepare`. If `edit.md` already exists, run
`prepare --reset-edit`, because it still lists the old clip.

The web editor (`podcastificator edit`) can split too: **Split…** under a clip opens a dialog with the clip's
transcript divided into the pieces. Click a word to cut just before it, click a ✂ to remove a cut, or set the number
of pieces to place the cuts at the longest pauses (marked ‖); each piece has a ▶ to hear it. **By topic (AI)** places the cuts
where the subject or question changes instead, before a sentence, and names each piece's topic; it keeps to the number of
pieces if you set one, and every cut can still be moved. Confirming writes the pieces, prepares them, and puts them in the clip's place in `edit.md`. Cuts in
the other clips are kept, and the split clip's struck words become auto-cut suggestions. Save your changes first.
