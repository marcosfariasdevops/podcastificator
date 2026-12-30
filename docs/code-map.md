# Code map

How the modules depend on each other, from the entry points down to ffmpeg and Whisper (the helpers most modules use, `config`, `i18n` and `settings`, are left out):

```mermaid
flowchart TD
    cli["cli.py<br/>the commands"] --> episode
    cli --> desktop["desktop.py<br/>the app window"]
    desktop --> webui["webui.py<br/>local server and pages"]
    cli --> projects["projects.py<br/>library and audio imports"]
    webui --> projects
    projects --> episode
    webui --> editor["editor.py<br/>editing and history"]
    webui --> jobs["jobs.py<br/>progress and cancellation"]
    editor --> jobs
    editor --> episode
    editor --> clipops["clipops.py<br/>order and split edits"]
    clipops --> episode
    cli --> webui
    webui --> episode["episode.py<br/>folder layout, wiring"]
    editor --> aiassist["aiassist.py<br/>retakes, fit cuts, text, names"]
    webui --> localai["localai.py<br/>own Ollama"]
    episode --> clips["clips.py, autoorder.py<br/>which clips, in what order"]
    episode --> prepared["prepared.py<br/>work/ cache"]
    episode --> contentorder["contentorder.py<br/>order from transcripts"]
    episode --> editdoc["editdoc.py, autocut.py<br/>edit.md"]
    episode --> cutlist["cutlist.py<br/>plan, fit"]
    episode --> fix["fix.py<br/>auto fix"]
    episode --> render["render.py<br/>play a cut list"]
    episode --> check["check.py, score.py<br/>notes, score"]
    prepared --> transcribe["transcribe.py<br/>faster-whisper"]
    prepared --> audio["audio.py<br/>every ffmpeg call"]
    render --> audio
    contentorder --> aiprovider["aiprovider.py<br/>Ollama, Claude, OpenAI, OpenCode"]
    aiassist --> contentorder
```

| module | job |
|---|---|
| `cli.py` | the `podcastificator` command and its subcommands (`project list`, `formats`, `new`, `prepare`, `render`, `check`, `split`, `edit`, `web`, `app`) |
| `settings.py` | the app-wide `settings.json`: defaults, environment overrides, checked saves |
| `config.py` | load and validate a format YAML over defaults, as typed settings |
| `clips.py` | find raw files, parse `NNN[.n]_Speaker`, order, flag gaps and identical copies |
| `autoorder.py` | order and name raw files with no number: clues, speaker_rules, alternation; the auto_order record |
| `contentorder.py` | propose a play order from transcripts: heuristic, optional AI model; `default_ask` asks the chosen provider |
| `aiprovider.py` | the AI provider (Ollama, Anthropic, OpenAI, OpenCode): `ai.yaml` settings, keys, cloud asks |
| `localai.py` | the local AI setup: the first-run question, the app's own Ollama (download, `ollama serve`, pulls, removals) |
| `prompts.py` | what each AI feature is asked: the default instructions, the fixed answer formats, and the check of an edited one |
| `aiassist.py` | the local model's suggestions on an edit: retakes to cut, cuts to fit max_duration, episode text, vocabulary names, misheard words, filler words, topics to split at |
| `audio.py` | all ffmpeg calls: enhance chain, decode, loudness measurement, two-pass master |
| `transcribe.py` | the transcriber interface and its faster-whisper and TinyASR adapters |
| `tinymodels.py` | TinyASR language packs, download checks and offline cache |
| `whispermodels.py` | the Whisper models Settings offers, which are downloaded (Hugging Face cache) and their removal |
| `prepared.py` | the `work/` cache: enhanced WAV, transcript and per-clip check results, rebuilt when its inputs change |
| `autocut.py` | regex suggestions for production talk at clip edges |
| `editdoc.py` | write `edit.md`, diff your edits back to word indices |
| `projects.py` | discover and create episodes, summarize progress, stage complete uploads and import batches through `Episode.add_audio` |
| `clipops.py` | validate the play order, plan and apply a split, carry edits over to the new selection |
| `editor.py` | open a prepared episode, validate corrections, preview and save a selection, undo, restore a render and start jobs |
| `jobs.py` | run background tasks, retain the request language, report progress and coordinate cancellation and writer locks |
| `webui.py` | `podcastificator edit`: `edit.md` as a web page (`webui.html`), saved back as a selection; `podcastificator web`: every project (`projects.html`), created, given audio, prepared and exported |
| `i18n.py` | the interface language: JSON catalogues (`i18n/`), the language in use, page injection, coded errors, `Note` (the engine's messages with keys) |
| `po.py` | gettext for the app window's strings (`po/pt_BR.po`, read at run time) |
| `desktop.py` | `podcastificator app`: the web UI in a GTK 4 + libadwaita window (WebKitGTK 6.0) on a free port; links out, downloads, the saved window size and the notification a finished job shows in the background |
| `portal.py` | pick a folder through the FileChooser portal, kept across restarts through the document portal |
| `notices.py` | what a job that ended tells the app window (a queue the window drains), worded as its result or error |
| `cutlist.py` | `plan()`: `edit.md` + transcripts → the episode's pieces in seconds (pure, the main test surface) |
| `render.py` | play a cut list: decode, splice, master |
| `fix.py` | auto fix: cut edges moved to quiet moments, hidden pauses shortened, before render and check |
| `check.py` | quality checks on raw files, prepared clips and the rendered episode, as notes with timestamps |
| `waveform.py` | a render's waveform and long silences for the page, kept beside it as `.peaks.json` |
| `score.py` | the checks' measurements rated 0–100: audio, edit, overall |
| `split.py` | `split`: cut one long clip into pieces, name them to fill the gaps (pure planning, pauses, ffmpeg writes) |
| `episode.py` | the folder layout, wiring prepare/plan/render |


The tests are in `tests/` (`uv run pytest`); `cutlist.plan()` is pure and the main test surface.

## Editing from Python

```python
from pathlib import Path
from podcastificator.editor import Editor
from podcastificator.episode import Episode

editor = Editor.open(Episode.open(Path("episodes/demo")))
state = editor.state()
selection = editor.selection(state)
preview = editor.preview(selection)
print(preview["duration"])
```

Call `editor.save(selection, state["version"])` to persist changes. Use the returned version for
`editor.undo(version)` to swap the current edit with the last backup, or for
`editor.restore(render_name, version)` to save a previous render's selection. Restoration leaves the
render and its cut list unchanged. Reload state after a `Conflict`. Editors share a writer lock per
episode within a Python process. Separate processes do not share that lock.

For an unprepared episode, import the helper with
`from podcastificator.editor import start_prepare` and call `job = start_prepare(episode)`.
For an open editor, call `editor.render(version)`, `editor.prepare(version)` or an AI operation
and keep a reference to `editor.job`. Poll `job.dump()` for the latest 200 messages, result and
completion state. Call `job.cancel()` to request a cooperative stop.
