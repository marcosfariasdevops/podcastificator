---
id: 001.2
title: edit.md provenance comments on "## " headings and an order-guessed note
wave: 001
depends_on: []
---

## Goal

`editdoc.write` can add a comment after each `## <id> · <speaker> · m:ss` heading that says how the clip got its
place, for example `<!-- order: alternation (guess): guest-a.mp3 -->`. It can also add a note near the top of the
file saying the section order was guessed. `editdoc.read` and `editdoc.selection` must parse files that contain
either addition, with exactly the same results as before.

## Scope

In scope:
- Optional `provenance` and `note` parameters on `editdoc.write` and `editdoc.write_selection`.
- Tests.

Not in scope:
- Deciding what the provenance text says. Callers pass plain strings, which come from
  `autoorder.Placement.describe()`, so `editdoc` does not import `autoorder`.
- Calling the new parameters from `episode.py` (003.1) or `webui.py` (003.2).

## Files

- `src/podcastifiator/editdoc.py`
- `tests/test_editing.py`

## Steps

1. Change the signature of `write(title, clips, dropped=frozenset(), provenance: dict[str, str] | None = None, note: str | None = None)`.
   - When `provenance` has an entry for a clip id, the heading line becomes
     `f"\n## {cid} · {speaker} · m:ss <!-- order: {text} -->\n"`.
   - Before inserting the text, replace any `--` in it with `-`, so the comment cannot end early.
   - When `note` is given, write `f"<!-- {note} -->\n"` right after the `<!-- transcripts: ... -->` line, with `--`
     sanitised the same way.
2. `write_selection(title, sel, clips, provenance=None, note=None)` passes both values through.
3. `read()` needs no logic change, because it already strips the rest of the heading line and every `<!-- -->` in a
   body. Check this, and that `STAMPS_RE` and `SECTION_RE` still match. Then add a sentence to the module docstring:
   headings may carry an `<!-- order: ... -->` comment, which is informational only.
4. Add these tests to `tests/test_editing.py`, using the existing `clip()` and `doc()` helpers and the `EDIT` settings:
   - `test_headings_carry_provenance_comments`: write with `{"001": "timestamp: a.m4a (creation_time ...)"}`. The heading line is `## 001 · Host · ` followed by the duration and ` <!-- order: timestamp: a.m4a (creation_time ...) -->`. Clip 002, which has no entry, has a plain heading.
   - `test_provenance_and_note_do_not_change_what_is_heard`: `plan()` and `editdoc.selection()` give the same results with and without `provenance` and `note`, including after reordering sections by hand.
   - `test_order_note_is_written_once_below_the_stamps`
   - `test_comment_text_cannot_close_the_comment_early`: provenance text containing `-->` stays one comment.

## Acceptance

```sh
uv run pytest -q tests/test_editing.py
uv run pytest -q tests/test_editing.py::test_headings_carry_provenance_comments tests/test_editing.py::test_provenance_and_note_do_not_change_what_is_heard
uv run pytest -q
```

## Risks

- `SECTION_RE` is `^##\s+(\S+)`, so the id is still the first token of the heading. Do not put the comment before
  the id.
- Old edit.md files without comments must parse exactly as before. The existing tests cover that.
