# Windows native frontend (preview)

The WinUI 3 app targets Windows 10 2004 or later on x64. It uses .NET and the Windows
App SDK and starts a bundled console CLI for each operation. It reads the same version 1
[JSON and NDJSON protocol](cli.md) as the KDE frontend: no HTTP server is needed.
The old browser-based ZIP remains separate. When the native portable preview is attached to a release, download `Podcastificator-Windows-native-x64.zip`, extract the entire archive and open `Podcastificator.exe`. The preview is unsigned and Windows may block it. Keep the `cli` directory beside the executable. The unsigned MSIX remains a CI-only candidate pending production signing.

## Build from a checkout

On a Windows x64 machine, install .NET 8 SDK, Windows SDK with MakeAppx, Visual Studio
2022 Build Tools with Windows app development support, and uv. From the repository root:

```powershell
uv sync --locked --no-dev --no-editable
uv pip install pyinstaller==6.22.3
uv run --no-sync python packaging/desktop/build.py --cli-only
packaging/windows/build-native.ps1 -Output native
New-Item -ItemType Directory native/cli -Force
Copy-Item dist/podcastificator-cli/* native/cli -Recurse
./native/Podcastificator.exe
```

The MSIX registers `podcastificator-native.exe` and the console `podcastificator-cli.exe` as app execution aliases; Windows Settings can disable them. The CLI may also be selected with the `PODCASTIFICATOR_CLI` environment variable.
No API keys are passed as process arguments. Use provider-specific environment variables
for cloud credentials. The app uses the existing library and settings directory and
does not store projects in the read-only application installation folder.

## Workflow

Create an episode from a show format, import recordings and prepare them. Select a clip
and select a word to cut/restore it (scissors icon) or correct its text (pencil icon). Restore the original word separately from its cut state. Use the standard GridView keyboard selection, Delete to cut/restore, F2 to correct, Ctrl+F to find in the clip, F3 to find next and Ctrl+S to save. Move or drop clips, save, or undo and redo pending edits. Preview renders the current cuts without publishing an export and displays the
word currently playing. Export saves pending cuts and produces a scored version. Inspect a selected export to see its waveform, play the published file and jump to timed findings when the score is current. Check or
restore a selected export; existing versions are retained. Prepare and render report progress
and support cooperative cancellation. Model and AI commands use an indeterminate busy state; the CLI does not currently stream their progress or cancellation. Refresh reloads the selected episode when there are no unsaved edits, including external imports and preparation.
While editing, save or undo pending edits before importing, preparing, changing settings or requesting AI suggestions.
Other actions enable only when their required episode, clip, or export is available; during a job,
wait or use Cancel when supported. After a conflict or external change, discard pending
changes and reopen the episode before retrying.

Settings exposes library, language, Whisper, model management, AI providers and diagnostics.
The AI feature operates on saved edits; review the quoted transcript and proposed changes before accepting a suggestion. Partial-failure notes stay visible alongside valid suggestions. Accepting a cut or correction changes the pending selection.
Split clip offers pause-based, manual, and AI topic previews. Topic suggestions require explicit consent before inference; review piece labels and precise boundaries, then confirm separately. Manual edits on the selected clip are carried over only when the new transcription matches unambiguously. Use Settings to edit show-format YAML and per-feature AI instructions. The CLI and browser editor remain alternatives for advanced tasks. Configuring an app-wide transcription default
does not rewrite an existing show format. TinyASR remains Linux-only.

## MSIX preview

```powershell
packaging/windows/build-native.ps1 -Output native-msix -ForMsix
packaging/windows/package.ps1 -App native-msix -Cli dist/podcastificator-cli -Output "$PWD/Podcastificator-Windows-x64.msix" -Version 0.8.0.0
```

The MSIX build uses a package-identity resource index (`resources.pri`), distinct from the loose app's `Podcastificator.pri`. The package script verifies the index name before packing. Do not reuse the unpackaged build directory for MSIX.

The preview CI artifact is **unsigned** and must be signed with a trusted code-signing
certificate matching the manifest publisher before installation. The installation smoke test
signs two copies with an ephemeral certificate in the isolated runner, tests upgrade, and
removes the certificate. Never install the CI certificate on your own machine.
Production signing and Microsoft Store publishing are separate release work. For local
development, the unpackaged self-contained app above needs no MSIX signing.

The Windows workflow builds the CLI and app, checks project discovery, malformed protocol
responses, cancellation, Unicode, real Whisper preparation and FFmpeg import/render, checks
an export, and tests installation and upgrade with existing projects. It also launches the installed WinUI executable before and after an upgrade and verifies the project title through UI Automation. It does not automate every editing control; a Windows desktop manual smoke is still recommended.
