---
id: 002.1
title: "`new` orders and renames raw clips, writes auto_order, --dry-run; prepare refuses Unknown speakers"
wave: 002
depends_on: [001.1]
---

## Goal

`podcastifiator new` runs `autoorder.plan` (from 001.1) on the source files. It copies each file into `raw/` under its
`NNN_Speaker.ext` name, prints the proposed order with a warning for every guess, and writes `auto_order:` to
`episode.yaml`. `new --dry-run` prints the same thing and writes nothing. `prepare` refuses to run while any clip's
speaker is `Unknown`.

## Scope

In scope:
- `Episode.create`: run the auto-order step and rename the copies.
- A helper that expands source paths.
- A way to save episode metadata.
- The `new` CLI command, including `--dry-run`.
- The `Unknown` guard in `Episode.prepare`.
- Tests.

Not in scope:
- Content ordering and changes to edit.md (003.1).
- The UI (003.2).
- Docs (003.3).
- Renaming files in `raw/` again after `new`. The user's own renames are never undone.

## Files

- `src/podcastifiator/episode.py`
- `src/podcastifiator/cli.py`
- `tests/test_new.py`

## Steps

1. In `episode.py`, add a module-level `def expand_sources(sources: list[Path]) -> list[Path]`. It does what
   `Episode.create` does inline today: a directory gives its files in sorted order, and a file gives itself. It
   returns regular files only.
2. Add a method `Episode.save_meta(self)`. It writes `self.meta` to `episode.yaml` with
   `yaml.safe_dump(..., allow_unicode=True, sort_keys=False)`, the same call `create` makes today.
3. Change `Episode.create(cls, root, fmt_name, sources, title, probe=audio.probe)` so it:
   - expands the sources;
   - runs `auto = autoorder.plan(files, fmt, probe)`;
   - copies every file with `shutil.copy2`. An audio file that has a placement goes to
     `raw/<placement.target_name()>`. Any other file (non-audio, ignored) keeps its own name.
   - Before copying anything, raise `FileExistsError` if two placements would share a target name, or if a target
     already exists in `raw/` and is a different file.
   - If `any(p.method != autoorder.NUMBERED for p in auto.placements)`, sets `meta["auto_order"] = auto.to_yaml()`.
     Leave the key out entirely otherwise, so an episode with only numbered files looks exactly as before.
   - Stores the plan on the instance (`ep.auto = auto`), so the CLI can print it without parsing YAML again.
   The `Episode` dataclass gets `auto: autoorder.AutoOrder | None = None`. Add a property
   `Episode.auto_order` that returns `AutoOrder.from_yaml(self.meta["auto_order"])` if the key is present and
   `None` otherwise. Later waves read it through this property.
4. `Episode.prepare`: at the start, right after `self.clips()`, collect the clips with
   `c.speaker == autoorder.UNKNOWN`. If there are any, raise `ValueError` with this message:
   `"speaker unknown for {names}: rename each to NNN_Host / NNN_Guest (or add a speaker_rules entry to the format), then prepare again"`.
   It runs before any audio work.
5. In `cli.py`, `new` gets `dry_run: bool = typer.Option(False, "--dry-run", help="Only show the order and names new would use")`.
   - With `--dry-run`: run `autoorder.plan(expand_sources(sources), load_format(format))`, print the table, print the
     warnings and return. Do not create the episode folder.
   - Without it: call `Episode.create` as now.
   - In both cases, print one row per placement in play order, in this shape:
     `f"  {p.clip_id:>6}  {p.speaker:<8} {p.target_name():<16} ← {p.original}  [{p.method}]"`.
     When the episode has no auto order, keep the existing `ep.clips()` print. Pass `auto.warnings` and the
     `discover` warnings to `_warn`.
   - `prepare` catches the `ValueError` from step 4. It prints the message in red and exits with
     `raise typer.Exit(1)`.
6. Tests in `tests/test_new.py`. Make tiny real files with ffmpeg: an aac `.m4a` with `creation_time` and
   `handler_name=Core Media Audio` metadata, and an `.mp3` with no tags (`-map_metadata -1`; use `-c:a libmp3lame`).
   If libmp3lame is missing, use `.wav` files and a stub `probe` passed to `Episode.create`. Use the shipped
   `bom-dia-cuite` format. Use `typer.testing.CliRunner` with `cli.app` for the CLI tests. Write these tests:
   - `test_new_renames_copies_by_creation_time_and_alternation`: three hosts (times t1 < t2 < t3, with names chosen
     so that name order differs from time order) and two tagless guests. Expect `raw/` to hold `001_Host.m4a`,
     `002_Guest.mp3`, `003_Host.m4a`, `004_Guest.mp3` and `005_Host.m4a`, with hosts in time order.
     `episode.yaml` has `auto_order.uncertain: true`, and `auto_order.clips["002"].original` is the guest's original
     name.
   - `test_new_dry_run_prints_the_order_and_creates_nothing`: run the CLI with `--dry-run`. The output contains
     `placed by alternation, check it`, and the episode folder does not exist.
   - `test_numbered_sources_are_copied_unchanged_without_auto_order`: given `001_Host.wav` and `002_Guest.wav`, the
     names are kept and `episode.yaml` has no `auto_order` key.
   - `test_numbered_files_win_over_clues`: `003_Host.m4a` plus one clued unnumbered m4a. The numbered file stays 003
     and the other becomes 001.
   - `test_prepare_refuses_unknown_speakers`: create an episode whose format has `speaker_rules: []` (write a format
     yaml in tmp_path and pass its path as `fmt_name`; `load_format` accepts paths). `Episode.open(...).prepare()`
     raises `ValueError` matching `speaker unknown`. Give it a transcriber that fails if called, to prove no audio
     work ran.
   - `test_auto_order_property_reads_episode_yaml`

## Acceptance

```sh
uv run pytest -q tests/test_new.py
uv run pytest -q tests/test_new.py::test_new_dry_run_prints_the_order_and_creates_nothing tests/test_new.py::test_prepare_refuses_unknown_speakers
uv run pytest -q
```

## Risks

- `Episode.open` builds `Episode(root, meta, fmt)` positionally. Give the new `auto` field a default so existing
  tests (for example `tests/test_renders.py`) still construct it.
- Some sources may already be named like `001_Host.m4a` while others are unnumbered, and a free number could collide
  with a non-audio file of the same stem. The pre-copy collision check in step 3 is what stops that.
- `prepare` refusing on `Unknown` can also hit a user's own file named `NNN_Unknown`. That is the intended behaviour.
