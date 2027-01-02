# Native release acceptance

This is the manual test protocol for issues #184 and #182. The automated CLI, Flatpak build, and WinUI UI Automation smoke are useful prerequisites; they do **not** establish that keyboard navigation, playback, localization, layout, or screen-reader behavior works in real use. Do not check off the stable release gate from those jobs alone. An explicitly marked release candidate may be distributed for testing with interactive acceptance recorded as **not run**, but it must not replace the latest stable release.

## Environment and evidence

Use the candidate packages from the same commit that will be released. Record the commit, OS and desktop version, package name and hash, theme, scaling, locale, screen reader, and pass/fail result. Test with an isolated copy of an existing episode and a disposable new one. Keep the original recording and edit file backed up. Never attach private episode contents or AI credentials to an issue.

| Platform | Package and launch | Assistive technology |
|---|---|---|
| KDE Plasma | Candidate KDE Flatpak; open in a real Plasma session | Orca, keyboard |
| Windows 11 | Extract the entire native x64 ZIP and run Podcastificator.exe; also test installed MSIX in CI where runner signing is used | Narrator, keyboard |

Do not bypass SmartScreen or install an unsigned MSIX as a production package. The portable ZIP remains an explicitly unsigned preview unless distribution signing is available.

Test at minimum: wide (1280 x 800) and narrow (approximately 640 x 720) logical window sizes, light and dark themes, English and pt-BR, with a long localized episode title and 150% scaling. Repeat the crucial editing and save flows with keyboard alone, then with the OS screen reader. Record any cases that cannot be executed as **not run**.

## Test matrix

| Area | Procedure | Expected evidence |
|---|---|---|
| Library and first run | Launch with no projects, one existing project, then several. Refresh; create an episode; check a long title and invalid/missing project. Resize narrow/wide. | Empty, loading and error states distinguishable; navigation and primary actions reachable; no clipped action labels. |
| Configuration | Open settings, choose format and model, edit format YAML and per-feature instructions, reset one instruction, cancel and reopen. Test invalid YAML and stale revisions on a copy. | Defaults/custom values distinguished; errors are actionable; cancellation changes nothing; persistence demonstrated. |
| Preparation | Import recordings with non-ASCII paths. Prepare, cancel during progress, retry. | Busy state announced and conflicting actions blocked; cancel does not orphan a save; errors recoverable. |
| Editing | Select words, cut/restore, correct while preserving timing, find next/previous, undo/redo, accept repeated or overlapping suggestions. Resize while an edit is dirty. | Distinct cut/corrected states, focus/selection retained, no-op preserves redo, timeline and preview use current edits. |
| Saving and conflict | Save, reopen, inspect edit.md on the disposable copy. Change edit.md externally before saving, then retry with intentional recovery. Switch episode and close with pending edits. | Explicit dirty state; no silent loss, stale overwrite, or accidental discard. |
| Split | Preview pause-based, manual and AI-topic split; cancel, stale revision, invalid boundary, then successful split; reopen. | Preview matches applied boundaries; original preserved on failure; pending corrections/cuts remapped or explicit refusal, clip order retained. |
| Playback and quality | Preview unsaved edits, play/pause/seek, export, select different renders, inspect peaks and jump to timed findings. Recheck quality and cancel an in-flight waveform request. | Correct source/render labels, actual media seeks to selected time, stale results cleared, cancellation and missing media/errors handled. |
| Export and upgrade | Export to a new version. Open exports; verify output and score. Upgrade using a copy of a 0.8.0 episode. | Audio playable; metadata, existing edits, history and exports preserved. |
| Accessibility | Tab and Shift+Tab, arrows in list/transcript, keyboard shortcuts, focus after dialogs. Read library, word selection, controls, progress/error and waveform seek with screen reader. | Visible focus, logical order, meaningful names and state announcements; no color-only status. |
| Localization | Repeat error/progress, settings, library and editing in English and Brazilian Portuguese. | Labels/messages understandable and translated; long labels wrap, overflow is reachable. |

## Record

For each platform provide a table with case, theme/locale/size, result (pass/fail/not run), observed behavior, screenshot or log where useful, and linked follow-up issue. Capture before/after screenshots for visual changes. A failure in editing, save/recovery, package operation, or accessibility that prevents a normal workflow is a release blocker; decide and document intentional differences from the browser client separately.

## Current static audit

The Windows frontend's previously fixed-width library and horizontal action groups are addressed by an adaptive compact layout in this change, with a dynamic overflow CommandBar. The responsive design and its focus behavior must still be verified on a real Windows desktop. The KDE frontend already has a scrollable Kirigami layout; check it at narrow sizes. Full localization and action availability remain open for the native interface review, and this protocol is not a claim that the acceptance tests were run.
