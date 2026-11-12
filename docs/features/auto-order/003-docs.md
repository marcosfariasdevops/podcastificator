---
id: 003.3
title: README and GLOSSARY for auto-order
wave: 003
depends_on: [001.1, 002.1, 002.2]
---

## Goal

Document the auto-order chain for users in `README.md` and add its terms to `GLOSSARY.md`.

## Scope

In scope:
- Prose only, in `README.md` and `GLOSSARY.md`, including the README code map rows for `autoorder.py` and
  `contentorder.py`.

Not in scope:
- Any code change.

## Files

- `README.md`
- `GLOSSARY.md`

## Steps

1. Update `README.md`:
   - In **Setup**, add `uv sync --extra llm   # optional: lets prepare ask Claude (claude-haiku-5-5) to order clips; needs ANTHROPIC_API_KEY`.
   - In **Making an episode**, add a subsection **Files without numbers**. It covers:
     - `new` orders and renames the copies in `raw/` to `NNN_Speaker.ext` through this chain:
       1. Numbered files keep their number.
       2. Clues: a WhatsApp counter in the name (`PTT-20261106-WA0012`), then the `creation_time` tag. The file's
          modified time is never used.
       3. Alternation of Host and Guest around the clued files.
       4. In `prepare`, content ordering. It always runs a heuristic (greeting first, goodbye last, an answer after a
          question). Claude is used when installed and the key is set, and only for a fresh `edit.md` when the order
          was uncertain.
     - Every guess prints a warning, for example `005_Guest.mp3 ← guest-a.mp3 (placed by alternation, check it)`.
     - `new --dry-run` previews and writes nothing.
     - The result is recorded under `auto_order:` in `episode.yaml`.
     - The speaker comes from the format's `speaker_rules`. A file that no rule matches is named `NNN_Unknown`, and
       `prepare` refuses until it is renamed.
     - Each `## ` heading in `edit.md` carries an `<!-- order: ... -->` comment.
   - In **Editing in the browser**, add a sentence on the **Sorting** selector:
     - "Off (as received)" plus one entry per method;
     - methods that could not run are greyed with the reason;
     - choosing one reorders the page only, Save writes it, Ctrl+Z undoes;
     - badges per clip, in the warning colour for guesses.
   - In **Show formats**, mention `speaker_rules` with the `bom-dia-cuite` example
     (`{codec: aac, handler: Core Media, speaker: Host}`, `{default: Guest}`). Replace the sentence "Clips are
     ordered by the number in the file name…" with one that also points to "Files without numbers".
   - In the **Code map**, add rows for `autoorder.py` ("order and name raw files with no number: clues,
     speaker_rules, alternation; the auto_order record") and `contentorder.py` ("propose a play order from
     transcripts: heuristic, optional Claude").
2. Update `GLOSSARY.md`. Add entries, one or two sentences each, in the existing style:
   - **Auto order**: the record of how `new` ordered unnumbered files.
   - **Clue**
   - **Speaker rule**
   - **Alternation**
   - **Content order**
   - **Provenance**: how a clip got its place, shown as a badge and as a heading comment.
   - **Uncertain order**
   Also update **Clip** to say that unnumbered files get their number from `new`.

## Acceptance

```sh
grep -q "speaker_rules" README.md
grep -q "dry-run" README.md
grep -q "Sorting" README.md
grep -q "autoorder.py" README.md
grep -q "Provenance" GLOSSARY.md
grep -q "Speaker rule" GLOSSARY.md
uv run pytest -q
```

## Risks

- This is written in parallel with 003.1 and 003.2. Describe the behaviour as their plans specify it, and check the
  wording against the merged code when this feature is merged.
