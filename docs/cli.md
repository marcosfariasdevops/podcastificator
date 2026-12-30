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
