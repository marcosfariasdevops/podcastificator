# Changelog

What changed in each release. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)
and the versions follow [Semantic Versioning](https://semver.org/); before 1.0 a minor version can break
formats, commands and files.

## [Unreleased]

## [0.9.0rc1] - 2027-01-02

Release candidate for 0.9.0. Native KDE and WinUI frontends are experimental; interactive acceptance, full localization, production Windows signing and macOS notarization remain outstanding. Automated package and protocol tests are not a substitute for real desktop testing. Keep backups of existing episodes.

### Added

- Release builds include a native KDE Flatpak and an unsigned portable WinUI preview ZIP, smoke-tested from their packaged artifacts; the GTK and browser packages remain available. The unsigned MSIX remains CI-only.

- Native KDE and WinUI inspection of a published export: waveform, playback of that export, and jumps to timed quality findings when the stored score is current.

- Inspect a published export from the CLI with `project inspect-render`: bounded waveform peaks, cache freshness, and timed quality findings when the stored score still matches the file.

- Create or edit show-format YAML and per-feature AI instructions in native KDE/WinUI settings, with built-in defaults, model choice and revision-aware CLI validation. Existing configuration formats are unchanged.

- WinUI uses an adaptive library/editor layout and a native overflow command bar so actions remain reachable in compact windows.

- Native KDE and WinUI undo and redo of pending transcript cuts, corrections, drops and clip order before save.

- Native KDE and WinUI word selection, manual text correction and restoration independent of cuts, clip word search and keyboard actions.

- Bilingual project website under `site/`, with release and documentation links and GitHub Pages deployment from `main`.

- Native split operations pre-prepare the proposed pieces and recheck the edit revision before publishing new raw files, leaving the original untouched when piece transcription fails.

- Native KDE and WinUI split dialogs can suggest topic boundaries with explicit AI consent, show topic labels and revalidate the exact cut times before applying them.

- The CLI can suggest topic-based clip split boundaries and preview pieces without modifying recordings or transcript edits.

- Native KDE and WinUI clip split previews (pause-based or manual), with confirmation, revision checks and preservation of pending edits to other clips. Manual edits on the target are carried over only after unambiguous matching; failed matching leaves the source intact.

- Experimental Windows x64 WinUI 3 native frontend, with transcript cuts, preview, export, settings and AI through the CLI, plus an unsigned MSIX CI candidate. AI proposals show the quoted transcript, replacement or reason, and partial-failure notes before acceptance.

- Browse episode projects with the KDE frontend built on Kirigami. KDE Union is supported when the style plugin is installed.
- Edit cuts, preview synchronized audio, prepare and export episodes in the KDE frontend. The KDE Flatpak bundles the CLI and its audio dependencies.
- Manage episodes, clips and transcript edits in the terminal.
- Manage transcription models, AI providers and application settings from the CLI. Run `doctor` to check the local installation.
- Stream preparation and rendering progress with `--events` or read the result with `--json`. Clients can cancel at safe boundaries on Linux and Windows.

- Python clients can preview, save, undo and restore transcript edits without starting a web server. Python and HTTP clients can track and cancel background work.

- List the same episode library as the web UI with `podcastificator project list`. Use `--json` for scripts and `--root PATH` to choose a folder.

### Fixed

- WinUI disables episode, clip and export actions when unavailable; Refresh reloads clean episodes after external changes without discarding pending edits.
- Native and browser AI instruction edits share per-feature revision checks; stale saves cannot erase another client’s changes. New TinyASR formats require a supported backend.

- Invalid optional WinUI startup trace paths no longer interrupt app launch.

- An interrupted upload can no longer leave a partial clip for the next audio import. The web editor refuses uploads while the episode is busy.

## [0.8.0] - 2026-12-30

### Added

- Experimental Windows x64 and macOS arm64 ZIPs open the local editor in the default browser.
- Extract the whole ZIP and launch Podcastificator.exe or Podcastificator.app. These preview packages have no publisher signature or Apple notarization. Your system may block them. Use Quit in the editor to stop the server.
- Windows and macOS include FFmpeg and the Whisper runtime. Whisper downloads its model on first use. TinyASR remains available on Linux x86-64.

## [0.7.0] - 2026-12-30

### Added

- New projects can use experimental TinyASR on Linux x86-64. Language packs download on first use. Whisper remains the default.
- Choose TinyASR in New project to edit audio through a timed transcript. Auto detects Portuguese or English. Other languages can be selected explicitly. Check the transcript before cutting, as short utterances can be missed. Custom vocabulary requires Whisper.

## [0.6.0] - 2026-12-22

### Added

- **Find** (Ctrl+F) looks for a word or a phrase in every clip, ignoring case, accents and punctuation, with a count and next and previous. **Redo** (Ctrl+Shift+Z or Ctrl+Y) repeats an undone change.
- **Listen to episode** plays the whole episode as edited without a render: cuts and dropped clips are skipped, clips are apart by the format's gap, and the transcript follows. Space plays and pauses.
- The transcript can be edited with the keyboard: arrow keys move by word and by line, Shift selects, Delete or Enter cuts or restores, F2 corrects the word. It is one tab stop, and a screen reader hears each word and whether it is cut. **Keyboard shortcuts** above the transcript lists the keys.
- **Review transcript**: the AI lists words the transcription misheard, to accept one by one or all together. It knows the vocabulary of the show and the episode.
- **By topic (AI)** in the split dialog places the cuts where the subject changes, with a label per piece.
- **Find filler words**: the AI proposes words such as "tipo" or "like" where they only fill time. The fixed list, its count and the score do not change.
- **Settings → AI → Find retakes after Prepare** (off by default) searches for retakes and production talk at the end of Prepare; the proposals wait in the Assistant.
- The editor has an **Assistant** tab with every AI feature, its results and a link to its instruction. They were spread over four places, each with its own "AI not set up" note.
- A word's text can be corrected in the editor: **Correct words** above the transcript, or a double click on the word. Its audio, its times and the cuts do not change, Ctrl+Z undoes it, and the AI features read the corrected text. `edit.md` keeps it as `Cuité<!--was quiter-->`.
- **Settings → AI → Instructions**: what each AI feature is asked can be rewritten, with **Restore default**. A show can have its own under `ai.prompts` in its format.

### Changed

- An `edit.md` with corrected words, or a show format with `ai.prompts`, needs this version or a newer one: 0.5.0 can cut a word corrected to several, and it refuses the format.
- Clips without numbers are ordered by what they say: each answer goes after the question it shares the most telling words with, and Portuguese and English greetings and goodbyes mark the start and the end.
- A warning says when every file was taken for the same speaker in a format with two or more.

### Fixed

- Saving from the page keeps the words corrected by hand in `edit.md`; it wrote the transcript's spelling back.
- The AI order check asks again after the provider or the model changes; it kept returning the previous model's order.
- Host and guest files recorded in separate sessions were placed as every question, then every answer (or the reverse), and the order was called certain. The speakers are now interleaved, each in recording order, then matched by content in `prepare`, with a warning to check the order.
- **Find retakes** and **Suggest cuts to fit** propose whole sentences. They took each Whisper segment for a sentence, and an accepted cut could leave half of one.
- The local model gets a context that holds the whole transcript: Ollama's default of 4096 tokens cut longer episodes short without a word. Cuts to fit and the episode text of a longer episode are asked for in parts, and what still does not fit is reported instead of answered from half the text.
- **Suggest cuts to fit** says which parts of a long transcript got no answer, and why. When the model's server is gone or too slow, the AI jobs stop instead of waiting once per part or clip.
- The notes of the AI order check are translated.
- Clipping, dropouts and other findings of one kind about the recordings show as one item that opens to list each clip, and what the edit can fix comes first; one clipping note per clip hid the rest.
- In Portuguese, the score's grade and breakdown, the "+N more" of a list of times and the reason an old render can no longer be checked are no longer in English.

## [0.5.0] - 2026-12-21

### Added

- The AI features can use the OpenCode API: **Settings → AI → AI provider → OpenCode API** takes its key (or `OPENCODE_API_KEY`) and offers the paid chat models the account has enabled in a list.

## [0.4.0] - 2026-12-15

### Changed

- Settings is a sidebar of three pages, **General**, **Transcription** and **AI** (tabs on a narrow window), with each setting in a row (title left, control right) in boxed groups: switches instead of checkboxes, a segmented control for Appearance, and expanders for what is rarely needed (pulling a model, the setup log, the OpenAI base URL). Local AI shows only when the provider is the local one. In the app window the projects page no longer repeats the header bar menu's Settings and Quit.
- The README is a public landing page, in English and Brazilian Portuguese, with Mermaid diagrams of the main flows.

### Fixed

- Dropdown lists and other native controls were light, with light text, in dark mode: both pages now declare `color-scheme`, following the Appearance setting.
- An episodes folder given on the command line was shown as "the command line" in English in Settings and in its error, whatever the language; it is worded from the catalogue now.

## [0.3.0] - 2026-12-15

### Added

- The AI features (clip order, order check, retakes, cuts to fit, episode text, names) can use the Claude (Anthropic) or OpenAI API instead of the local Ollama model: **Settings → AI provider** picks the provider, the model (listed from the API) and the key, kept in `~/.config/podcastificator/ai.yaml` (mode 600), or `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` from the environment. Ollama stays the default.
- App-wide settings are kept in one file, `~/.config/podcastificator/settings.json`, read and written by the Settings page (`GET`/`PUT /api/settings`), which is now split into sections. The local AI answer moves there from the old `local-ai` file.
- **Settings → Local AI** chooses the Ollama instance (the app's own, the system's at `127.0.0.1:11434`, or another URL, with a Save and test button that reports the version) and the model: the instance's models are listed with their size, another can be pulled by name with progress in the log, and one the app pulled can be removed. A note says when the model is small or large for the AI features. A change applies to the next AI job with no restart, so Flatpak users no longer need environment variables; `PODCASTIFICATOR_OLLAMA` and `PODCASTIFICATOR_LLM` still override the settings.
- **Settings → Appearance** chooses System (the default), Light or Dark. It applies without a restart: the app window switches its libadwaita style (header bar and page together), and a browser gets `data-theme` and the matching `theme-color` in the page before its first paint, so there is no flash. System follows the desktop's switch while the app is open.
- **Settings → Library** chooses the episodes folder: through the desktop's folder chooser (the portal, which in the Flatpak keeps the app's access to that folder across restarts), or a typed path in a browser. `PODCASTIFICATOR_EPISODES` sets it from the environment.
- **Settings → Transcription** sets the default Whisper model (tiny, base, small, medium, large-v3, with size and CPU speed) and the default language, including **Detect automatically** (`auto`, Whisper detects it per clip). The New project form starts from the defaults (a format you start from that names its own language or model keeps it); formats already made are not changed, so no episode turns outdated. The section lists the models already downloaded with their size on disk and a **Remove** button: the next prepare downloads a removed model again.
- **Settings → Local AI** has a switch per AI feature (order check, retakes, cuts to fit, episode text, proper names), all on by default, and one for the whole AI. A feature that is off has no button in the episode page, its endpoint refuses it (403 with the reason) and prepare skips the order check without a "not available" note; the switches hold whichever provider is chosen. Off for the whole AI also stops the app's own `ollama serve` (another Ollama is left alone) and keeps it from starting; turning it off is refused while a job runs, and the Local AI setup and model pull are refused while it is off. Turning it on again starts Ollama with the next AI job.
- The app window shows a desktop notification when a prepare, export or AI job ends while the window is in the background, with its result (done and score, or the error); clicking it opens the episode. **Settings → Notifications** turns it off; in a browser the same page can use the Notification API after you allow it.
- Starter formats with neutral names, **Interview** (host and guests) and **Solo**, with the audio chain of `bom-dia-cuite`, which stays as the example. Fillers and production-talk phrases now follow the format's language (pt and en to start) when the format does not set them, so an English project counts English fillers and auto-cuts "ready?" right after another question and "are we recording?" or "can you hear me?" when they open a clip; the built-in phrase lists are deliberately small, and a format adds its own phrases for more. For `auto` (the starters use it until you pick a language) or a language without a list, only the fillers every list shares count and no phrases are cut. The dead Portuguese phrase `pronto?` now matches in the built-in list and in a new formats folder; a `bom-dia-cuite.yaml` already in your folder keeps the old pattern. A format that sets its own lists keeps them; one in Portuguese that set no `edit.autocut_phrases` now gets the Portuguese questions ("pronto?" right after another question, "tá gravando?", "tá me ouvindo?"). Only a new formats folder gets the starters; yours is not touched.
- The interface is in English and Brazilian Portuguese (pt-BR): every string of the projects page, the Settings page and the episode editor comes from one JSON catalogue per language (`src/podcastificator/i18n/`), filled into the page by the server before its first paint with `lang` and the dates in the language in use. The server's errors reach the page translated, with a stable `code` in the API answer. **Settings → Language** chooses System (the default), English or Português (Brasil); System follows `LANGUAGE`/`LANG` in the app window and the browser's language in a plain browser. The app window's own strings (menu, About, toasts, quit question) go through gettext (`po/pt_BR.po`, read at run time), and the desktop file and the metainfo are translated. A test fails when a string is missing from a catalogue, a placeholder differs, or English text is left in a page. The engine's check notes, warnings, prepare and render log lines and sorting reasons are catalogue keys too (`i18n.Note`: its text is the English, so the CLI, `edit.md` and the score files do not change) and the pages word them in the language in use; the API sends a `notesCodes` list beside `notes` (likewise `warnings`, `log`) and the editor filters the over-length note by code. Numbers follow the language too: the pages format them with `Intl`, and the pt-BR notes use the decimal comma ("31,0 min"). The menu and tooltips of the app window change language the next time it opens.

### Fixed

- Review follow-ups: a hand-edited appearance of the wrong type falls back to System; closing the window also asks about an open split dialog; a project name with `!'()*` is matched in the window's URLs; the New project form lists a base format's Whisper model outside the usual five; two callers no longer start two `ollama serve`; removing a model reports a disk or socket error instead of failing; the first-run question is not asked while the AI is off; Remove is greyed while the AI is off; "ready?" or "pronto?" echoing a question that ended in the same word is no longer cut.
- A clip that holds the same recording as another is reported even when the two files differ in a few bytes (a voice message sent twice comes back re-muxed): duplicates are found by their decoded audio, not only their bytes. The project page lists what is wrong in `raw/` (a clip there twice, missing numbers) before Prepare, not only after.

### Changed

- The app window is GTK 4 and libadwaita with WebKitGTK 6.0 instead of pywebview on GTK 3: it follows the desktop's light or dark style and accent colour while open, has a header bar with Back and a main menu (Settings, About, Quit), opens outside links in the browser, asks where to save an exported episode, and keeps its size.
- podcastificator is Linux only and ships only as the Flatpak. Python 3.14 is the minimum.
- Episodes go to `~/Music/Podcastificator` by default instead of `~/Podcasts`, and the Flatpak can reach only that folder of your home (`--filesystem=xdg-music/Podcastificator:create`); any other folder comes in through the portal. Episodes already in `~/Podcasts`: move them, or pick that folder in **Settings → Library**.
- The Flatpak is less than half the size (821 MB → 298 MB installed): it uses the GNOME runtime's ffmpeg instead of a prebuilt one, and leaves out PyAV, which faster-whisper imports but podcastificator never calls.

### Removed

- PyPI releases (`uv tool install`), `podcastificator[app]`, `podcastificator app --install`/`--uninstall` and the installable web app (PWA); a browser that installed it drops its service worker on the next visit.

## [0.2.0] - 2026-12-09

### Added

- Releases go to PyPI: `uv tool install podcastificator`.
- `podcastificator app` opens the web UI in its own window (pywebview, from `podcastificator[app]`) and stops the server when it closes; `podcastificator app --install` adds it to the app launcher.
- A Flatpak (`podcastificator.flatpak` on each release, built in CI): the app window with Python, ffmpeg and its dependencies on the GNOME 51 runtime; it downloads Ollama into its own data folder when the local AI is turned on.
- The web UI installs as an app (PWA) from Chrome, Chromium or Edge, with its own icon and window, and a page that says how to start the server when it is not running.

### Changed

- Renamed from `podcastifiator` to `podcastificator`, the project's name: the package (`uv tool install podcastificator`), the `podcastificator` command, `~/.config/podcastificator/` and the `PODCASTIFICATOR_*` environment variables.
- Show formats live in `~/.config/podcastificator/formats` (or `$PODCASTIFICATOR_FORMATS`), seeded from the bundled ones; the web UI writes new formats there instead of the checkout's `formats/`.
- `podcastificator web` keeps episodes in `./episodes` when it exists, else in `~/Podcasts`.
- static-ffmpeg is only imported when there is no ffmpeg and ffprobe on PATH.
- Python 3.12 to 3.14: faster-whisper's onnxruntime has no 3.15 wheels yet.

## [0.1.0] - 2026-12-09

The first release: what the project does before it had releases.

### Added

- `new`, `prepare`, `render` and `edit`: raw clips in, `edit.md` to cut by deleting text, a loudness-mastered MP3 out.
- Audio enhancement with the show's ffmpeg chain and Whisper transcription with word timestamps, cached per clip.
- Ordering of unnumbered WhatsApp audios, splitting one long answer into pieces, speed to fit a length.
- Quality checks (dead air, cuts on speech, fillers, loudness), auto fix and a 0–100 score per render, with its waveform.
- The web UI (`podcastifiator web`): projects by format, year and month, new projects and show formats, editing and export.
- Optional local AI with its own Ollama: retakes, cuts to fit, order check, proper names and episode text.
- `podcastifiator --version`.

[Unreleased]: https://github.com/marcosfariasdevops/podcastificator/compare/v0.9.0rc1...HEAD
[0.9.0rc1]: https://github.com/marcosfariasdevops/podcastificator/compare/v0.8.0...v0.9.0rc1
[0.8.0]: https://github.com/marcosfariasdevops/podcastificator/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/marcosfariasdevops/podcastificator/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/marcosfariasdevops/podcastificator/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/marcosfariasdevops/podcastificator/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/marcosfariasdevops/podcastificator/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/marcosfariasdevops/podcastificator/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/marcosfariasdevops/podcastificator/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/marcosfariasdevops/podcastificator/releases/tag/v0.1.0
