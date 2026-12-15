# Code map

| module | job |
|---|---|
| `config.py` | load and validate a format YAML over defaults, as typed settings |
| `clips.py` | find raw files, parse `NNN[.n]_Speaker`, order, flag gaps and identical copies |
| `autoorder.py` | order and name raw files with no number: clues, speaker_rules, alternation; the auto_order record |
| `contentorder.py` | propose a play order from transcripts: heuristic, optional AI model; `default_ask` asks the chosen provider |
| `aiprovider.py` | the AI provider (Ollama, Anthropic, OpenAI): `ai.yaml` settings, keys, cloud asks |
| `aiassist.py` | the local model's suggestions on an edit: retakes to cut, cuts to fit max_duration, episode text, vocabulary names (more in later features) |
| `audio.py` | all ffmpeg calls: enhance chain, decode, loudness measurement, two-pass master |
| `transcribe.py` | the transcriber interface and its faster-whisper adapter |
| `whispermodels.py` | the Whisper models Settings offers, which are downloaded (Hugging Face cache) and their removal |
| `prepared.py` | the `work/` cache: enhanced WAV, transcript and per-clip check results, rebuilt when its inputs change |
| `autocut.py` | regex suggestions for production talk at clip edges |
| `editdoc.py` | write `edit.md`, diff your edits back to word indices |
| `webui.py` | `podcastificator edit`: `edit.md` as a web page (`webui.html`), saved back as a selection; `podcastificator web`: every project (`projects.html`), created, given audio, prepared and exported |
| `i18n.py` | the interface language: JSON catalogues (`i18n/`), the language in use, page injection, coded errors, `Note` (the engine's messages with keys) |
| `po.py` | gettext for the app window's strings (`po/pt_BR.po`, read at run time) |
| `desktop.py` | `podcastificator app`: the web UI in a GTK 4 + libadwaita window (WebKitGTK 6.0) on a free port; links out, downloads, the saved window size and the notification a finished job shows in the background |
| `notices.py` | what a job that ended tells the app window (a queue the window drains), worded as its result or error |
| `cutlist.py` | `plan()`: `edit.md` + transcripts → the episode's pieces in seconds (pure, the main test surface) |
| `render.py` | play a cut list: decode, splice, master |
| `fix.py` | auto fix: cut edges moved to quiet moments, hidden pauses shortened, before render and check |
| `check.py` | quality checks on raw files, prepared clips and the rendered episode, as notes with timestamps |
| `score.py` | the checks' measurements rated 0–100: audio, edit, overall |
| `split.py` | `split`: cut one long clip into pieces, name them to fill the gaps (pure planning, pauses, ffmpeg writes) |
| `episode.py` | the folder layout, wiring prepare/plan/render |


The tests are in `tests/` (`uv run pytest`); `cutlist.plan()` is pure and the main test surface.
