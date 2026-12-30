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
    webui --> clipops["clipops.py<br/>order and split edits"]
    clipops --> episode
    cli --> webui
    webui --> episode["episode.py<br/>folder layout, wiring"]
    webui --> aiassist["aiassist.py<br/>retakes, fit cuts, text, names"]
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
