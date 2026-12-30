---
name: project-goals
description: Use to prioritize Podcastificator work, define acceptance checks, or measure whether a change improves the whole editing workflow or a specific subsystem.
---

# Project goals

The [product promise](../../../README.md) is to turn raw recordings into an edited, mastered podcast locally by editing text. **[repo]** identifies existing behavior or checks. **[proposed]** identifies candidate targets without an agreed baseline.

## Whole episode

**[proposed]** Count successful exports over attempted episodes. On disposable copies with local dependencies installed and optional AI off, import clips, prepare, correct a word, strike a phrase, save, reopen, preview and render. Count success only if the file plays, the correction survives, the intended phrase alone is absent and the original inputs are unchanged. Aim for every fixture to pass. Include solo and interview formats and English and Brazilian Portuguese across the set.

Record date, commit, machine, format, language, model, input minutes, attempts, failures and median elapsed time. Separate hands-on editing time from processing time. Compare the same inputs on the base and candidate. Mark missing data **not measured**. A passing test suite alone gives no editing-time or listening-quality figure.

## Subsystems

Run focused checks from the repository root using `uv run pytest tests/test_NAME.py`, replacing NAME with each listed test stem. Use [testing guidance](../../../docs/testing.md) and [AGENTS.md](../../../AGENTS.md) for CI.

| Area | Measure and desired result | Evidence |
|---|---|---|
| Import and ordering | [repo] Numbered clips retain order. [proposed] Improve pairwise agreement with reviewed section order without regressing known speakers. | autoorder, contentorder, prepare_order and the benchmark below |
| Preparation and transcription | [proposed] Compare word errors per reference word and seconds per input minute by language and backend. Aim for fewer errors at comparable runtime. | Hand-checked transcript, transcription_defaults, tinyasr |
| Editing and playback | [proposed] Zero unintended cuts or lost corrections after save and reopen. Compare the same passage in preview and export. | editing, corrections, editor_keyboard, webui |
| Audio and rendering | [repo] Check format loudness tolerance and true peak at or below −1 dBTP. [proposed] Zero newly audible clipped syllables. | check, safe_join, renders, versioned edits and [quality reports](../../../docs/quality.md) |
| Optional AI | [proposed] Zero provider requests while disabled or to an unselected instance. Count correct suggestions over reviewed suggestions by type. | ai_switches, ollama_instance, ai_features and observed request logs on synthetic inputs |
| Formats, language and distribution | [proposed] All sampled projects reopen with settings and accents intact on each tested package. | format, i18n, desktop, flatpak and actual package smoke tests |

For ordering, use `uv run python scripts/eval_order.py /path/to/reviewed/episodes/* --runs 3` (4e50d77). Use only approved data because the script can invoke Ollama. Count eligible episodes with at least three matched clips. Separate recording clues, inferred speakers and shuffled runs. Report unavailable models and skipped episodes separately.

## Choosing work

Start with a reproducible failure of the whole workflow or risk to speech and privacy. Otherwise rank by affected episodes and measured time or quality benefit. If evidence is missing, run [empirical research](../empirical-research/SKILL.md) and use [design principles](../design-principles/SKILL.md) to resolve tradeoffs. Keep proposed targets distinct from measured results.
