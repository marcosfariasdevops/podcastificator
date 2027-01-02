# Command line clients

## Protocol version 1

Use `--json` on a supported command to read one JSON object from stdout. Every document and event has
`"version": 1`. Ignore unknown fields. A different version requires a compatible client. Read stdout
as UTF-8 and reserve stderr for diagnostics. Machine commands skip first-run setup. Help is human-readable.

```sh
podcastificator project list --json
podcastificator prepare ./episodes/demo --events
podcastificator render ./episodes/demo --events --cancel-file ./stop-render
podcastificator check ./episodes/demo --json
```

Use either `--events` or `--json` for prepare and render. The event stream is NDJSON, flushed after
every record. Each event includes `task` and `event`. A started task emits zero or more progress
updates and one terminal event. An argument error can fail before the start event.

```json
{"version":1,"task":"prepare","event":"started"}
{"version":1,"task":"prepare","event":"progress","stage":"log.transcribe","message":"Transcribing 001_Host"}
{"version":1,"task":"prepare","event":"completed","result":{"edit":"episodes/demo/edit.md","warnings":[]}}
```

Treat stage and error codes as identifiers. Display messages can be translated. Completed results match
the fields in the single-document response. A render reports path, duration in seconds, warnings and
score. A dry run reports duration and warnings. Unknown numeric measurements are null.

| Exit | Meaning | Terminal event |
| --- | --- | --- |
| 0 | Success | completed |
| 1 | Operation failed | failed |
| 2 | Invalid arguments | failed |
| 130 | Cancelled | cancelled |

Failures include `error.code` and `error.message`. Codes include `usage`, `not_found`, `already_exists`,
`permission_denied`, `invalid_input`, domain codes starting with `err.` and the fallback `failed`.

Use a unique, initially absent path with `--cancel-file` and create the file to request cancellation.
The caller owns the file. SIGINT, SIGTERM on Unix and console Ctrl+Break on Windows also request a stop.
Wait for the exit code. Active subprocesses finish and a clip rebuild completes before cancellation.
Once final output publication begins, the operation finishes normally. Forcefully terminating a Windows
process bypasses cleanup.

## Render inspection

`project inspect-render EPISODE RENDER_NAME --max-points 1024 --json` reads an existing export by its exact name from the episode's render history. No prepared transcripts or audio analysis inside a GUI is needed. Use `--events` with `--cancel-file` for cancellable decoding.

The reply contains `name`, `kind: "render"`, a file URI in `url`, and `waveform` with `step` and `duration` in seconds, equally sized `min` and `max` arrays, and `silences` as pairs of seconds. The point limit (64–4096) bounds the number of pairs; coarser blocks retain their extrema. The last block may be partial. A cache is rebuilt if the source size or modification time changes or if cache data are malformed.

`scoreStatus` is `current`, `stale`, or `missing`. Only a current score includes `score` and timed `findings` (each with `kind` and `start`; dead air also has `end`, filler also has `text`). Otherwise the score is null and findings are empty: recheck the render before offering jumps to findings. Older scores without a source stamp are stale. All finding times are render time, not source-clip time.

## Projects and transcript edits

Use `project create TITLE -f FORMAT`, `project import EPISODE AUDIO...` and `project info EPISODE`
to manage episodes. `clip list` shows IDs. `clip reorder` takes every ID and an edit revision.
`clip split --dry-run` previews a split. Apply it with the current revision to preserve other clips' edits.
Native clients can pass `--selection -` with an edit snapshot on stdin to save pending edits to other clips together with the split. The full `edit show` snapshot (including `clips`) must match the current transcript, and its revision must match `--revision`. Manual cuts and corrections on the target are retained only if the new words match unambiguously in text and timing; ambiguous or boundary-crossing edits stop the split before publication. Use `--no-fill` to keep the existing clip order; apply the exact previewed boundaries with `--at` instead of recalculating pauses. Pass the same snapshot to preview to validate it without writing. Preview and cancel do not write edits. On confirmation, pending edits are saved before structural changes. New pieces are prepared in a temporary directory and the revision is rechecked before publishing them; a piece transcription failure or a stale edit leaves the original recording and raw IDs unchanged. Content-addressed work caches may be retained. If preparation or edit publication fails after replacing raw IDs, the process attempts to restore the original IDs and metadata without overwriting concurrent changes. A crash or externally modified files can still require manual recovery. The split is structural: `edit undo` does not restore the original audio IDs; the original recording and previous edit backup must be restored together for a structural undo.

```sh
podcastificator edit show ./episodes/demo --json > selection.json
podcastificator edit preview ./episodes/demo selection.json --json
podcastificator edit apply ./episodes/demo selection.json --json
```

Change `order`, `dropped`, `cut` or `text` in the snapshot. Clip IDs are strings and word indices start at zero.
Use `-` to read the snapshot from stdin. Save operations return a new `revision`. Pass it to
`edit undo EPISODE --revision` or `edit restore EPISODE RENDER --revision`. Reload after a conflict.
`edit EPISODE` still opens the browser editor.

On Linux, with two prepared clips and five repetitions, median latency was 1.08 s for a fresh
`edit show` process, 1.6 ms to open and read within an existing process, and 0.14 ms to read an
open editor. Frontends can keep a snapshot for interactive changes and call the CLI for preview
and save. Measure longer episodes before committing to a persistent session.

## Local setup

- `doctor --json` checks FFmpeg, ffprobe, episode storage and installed transcription backends.
  It does not download models or start an AI service.
- `model list`, `model install NAME` and `model remove NAME` operate on Whisper by default.
  Select `--backend tinyasr` and a language code for TinyASR, or `--backend ollama` for an Ollama model.
  Whisper and TinyASR support `model install --offline` to verify existing files.
  TinyASR removes the shared language pack and keeps the voice detector.
- `ai provider` reports the active provider, its effective model and whether credentials are configured. Select one with
  `ai provider NAME --model MODEL`. Set API keys through the provider's environment variable.
  Selecting a cloud provider allows AI suggestion commands to send transcript text to that provider.
- `ai suggest EPISODE FEATURE` supports `retakes`, `fillers`, `corrections`, `fit-cuts`, `names`
  and `summary`. Summary writes the episode notes file.
- `ai topics EPISODE CLIP --revision REV [--pieces N] --json` suggests topic boundaries without writing. Pass `--selection -` with the current edit snapshot to include pending corrections. The response includes the revision, suggested cuts in seconds, topic labels, and a validated no-fill split preview. A stale revision fails before or after inference. This explicit AI command may send the selected clip text to the configured cloud provider; confirmation is required in native clients before invoking it. Applying the split remains a separate revision-checked operation.
- `config get KEY` reports the effective setting. `config set KEY VALUE` accepts a plain string or
  a JSON value. Use `null` to reset a setting. Environment overrides remain effective.

### Show formats and AI instructions

- `formats --json` lists format IDs. `format show ID --json` returns the original UTF-8 YAML and a revision;
  `format template --json` returns starter YAML based on the app-wide language/model defaults.
- `format save ID - --json` reads a JSON object on stdin, `{"yaml":"...", "revision":null}` for a new
  format or with the revision from `format show` to replace an existing one. You can also pass a JSON
  file instead of `-`. Validation precedes publication, stale revisions are rejected, and a successful
  save returns the YAML and updated revision. Native and web clients share a writer lock; external text editors
  do not participate in that lock. New files are UTF-8; older locale-encoded YAML is decoded when readable.
  The editor keeps custom vocabulary, audio chains,
  transcription options and any show-specific instructions under `ai.prompts`; comments are not rewritten.
  New Whisper model choices use the app catalogue. An existing custom Whisper model can be retained
  unchanged; the selected runtime must support its compute type.
- `ai instruction FEATURE --json` reports the effective instruction, built-in default, custom status and revision.
  `ai save-instruction FEATURE - --json` accepts `{"instruction":"...", "revision":"..."}` on stdin.
  Use null for instruction to restore the default; one feature changes at a time, with a shared settings
  transaction lock preventing other app settings writes from losing this update. Features: `order`,
  `retakes`, `fitcuts`, `eptext`, `names`, `review`, `topics`, `fillers`.
  Show-specific `ai.prompts` overrides app-wide instructions as before.
  Neither operation contacts the AI provider or exposes its credential fields.

The KDE and WinUI Settings editors use these commands; their new configuration controls are available
in English and Brazilian Portuguese. The show format remains YAML (including advanced fields), and
per-episode transcription overrides and further collapsing of transcription settings remain separate
work in #159/#162.

### Local playback previews

Project summaries include the absolute `path` used by commands that open an episode.
Run `edit listen EPISODE SNAPSHOT --out PREVIEW.wav --json` with a version 1 edit snapshot
from `edit show`. Pass `-` to read it from stdin. The command writes an unmastered WAV
using the pending cuts and returns its file URL, duration, and `words`. Each word entry
contains its start and end in preview seconds, clip ID, and zero-based source word index.
The edit revision must still match. Previewing leaves `edit.md` and export history intact.

The browser instruction editor uses the same per-feature revision contract as native clients. A stale edit is rejected; the browser offers Discard draft and reload to read the latest instruction before retrying. New or changed TinyASR formats require the backend to be available; unchanged imported formats can still be edited.
