---
name: empirical-research
description: Use before recommending a Podcastificator feature, bug fix, model, dependency or performance change. Check the idea against project skills, history and a reproducible experiment.
---

# Empirical research

Produce a decision someone else can verify. Keep exploratory changes in temporary fixtures or a disposable worktree. If implementation was also requested, carry the findings into that work.

1. **Define the question.** Identify the editor's task, one measure from [project goals](../project-goals/SKILL.md), the expected improvement and a result that would reverse your recommendation. State any missing goal.
2. **Trace prior decisions.** Read [AGENTS.md](../../../AGENTS.md), the [code map](../../../docs/code-map.md), relevant docs, tests and other applicable skills. Search with `git log -S 'symbol' -- src tests`, inspect relevant diffs and check open and closed issues and PRs. Explain what changed since any earlier rejection or fix.
3. **Compare approaches.** Include the current workflow and the smallest plausible alternative. For a new interaction or tool, check primary documentation for comparable editors or libraries, including options the requester named. Link sources and note inaccessible evidence. Treat vendor claims as hypotheses.
4. **Apply [design principles](../design-principles/SKILL.md).** Name conflicts and affected defaults. Check what happens without AI, with an unsupported language or when a user needs to undo the result. Use synthetic or authorized copies. Check where data goes before invoking any model.
5. **Run the smallest discriminating check.** Reproduce the baseline, then change one variable. Use the same fixtures, versions, settings and hardware. Include a case likely to break the idea and an unaffected control. Record commands, commits, sample counts, failures and raw results. Repeat variable runs and report spread. For audio changes, listen to matched passages and inspect timestamps alongside scores.
6. **Decide.** Recommend building, revising or dropping the idea. If blocked, report what ran, what remains unmeasured and the smallest check that would settle it. Never turn a predicted improvement into a finding.

## Example experiment

For [#118](https://github.com/marcosfariasdevops/podcastificator/issues/118), test whether ordering improves when the host skips greetings and goodbyes. Inspect b56272e and 8d1e470 first. Use reviewed interviews with and without those cues. Run the [ordering benchmark](../project-goals/SKILL.md#subsystems) on both revisions. Compare per-episode pairwise agreement for the same shuffles, then inspect the first misplaced answer. Reject a change that wins only by overriding explicit numbering. Report an empty dataset as unmeasured.

## Recommendation

Lead with the decision and goal. Separate **measured** results with reproduction steps, **documented** behavior with links, and **inferences** with uncertainties. Include the strongest contrary result, principle conflicts, implementation cost, reversibility and any unresolved owner decision.
