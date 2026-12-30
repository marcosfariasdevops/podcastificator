---
name: design-principles
description: Use when choosing between Podcastificator features, defaults, editor behaviors, audio processing or AI integrations, especially when automation could change speech or expose recordings.
---

# Design principles

State the decision and the listener or editor affected. Compare the options against the rules below. Cite the deciding rule, the cost of the choice and a check from [project goals](../project-goals/SKILL.md). Use [empirical research](../empirical-research/SKILL.md) when the tradeoff depends on an untested claim.

**[repo]** marks documented behavior. **[inferred]** marks a lesson drawn from a change, open to correction. Use `git show <hash>` to inspect the evidence. Reserve **[owner]** for an explicit decision with a source.

## Product and editing

- **Protect speech first [repo].** A missed filler costs a manual edit. A false cut can change the speaker's meaning. When language or intent is uncertain, leave speech in and offer review. Test a real use of the word alongside a filler, such as Portuguese “um” meaning “a”. See [language defaults](../../../docs/formats.md).
- **Keep text and playback in agreement [inferred].** A spelling correction must preserve the intended occurrence and timing. After a selection change, undo or seek, play the edited passage and check the exact words affected. Include repeated names and a switch from clip to episode playback (174e4f7, 425b9f3, 2e0a426).
- **Respect explicit order [repo].** Preserve numbered clips. Surface uncertainty when inferring order, especially for separately recorded speakers. Keep manual correction possible. See [ordering](../../../docs/ordering.md) and b56272e.
- **Make results inspectable [repo].** Keep the edit that produced each render and trace warnings to the affected audio. Listen at flagged joins before accepting a better score. See [quality checks](../../../docs/quality.md).

## Engineering and control

- **Keep the core local [repo].** Preserve the [local workflow](../../../README.md) with optional AI disabled. Honor the saved instance and off switch. If a model is missing, explain what is unavailable and keep manual editing usable (0839313, 2e719c2, 0fa5d53).
- **Put show conventions in formats [repo].** Use the [show configuration](../../../docs/formats.md) for speaker rules, phrases and mastering targets. Preserve user formats and check neutral starters as well as the motivating show.
- **Verify the delivered experience [inferred].** Exercise the packaged editor with accented text and check bundled files on the affected platform (4ea2ecf, c7ecd66).

## Resolving conflicts

Prefer a reversible suggestion when automation risks losing speech. For example, show uncertain retakes for review even if automatic removal would save a click (eb885d2). If a choice changes who receives transcript data or discards previous edits, describe the consequences and get an explicit decision before crossing that boundary. Follow [repository workflow](../../../AGENTS.md) for delivery.
