# KDE frontend

The KDE frontend opens the episode library in Kirigami. It runs
`podcastificator project list --json` in the background and reads version 1 of the
[CLI protocol](cli.md). Install the Podcastificator CLI separately and make it available on
the desktop session's `PATH`. Set `PODCASTIFICATOR_CLI` to the path of an installed CLI to
override it. The frontend uses the same episode folder as the CLI, including
`PODCASTIFICATOR_EPISODES`.

Install a C++ toolchain, Rust, Qt 6 development files (Base and Declarative), and the
Kirigami, Qt Quick Controls and Qt Multimedia QML modules. On Fedora, use `gcc-c++`, `make`, `rust`,
`cargo`, `qt6-qtbase-devel`, `qt6-qtdeclarative-devel`, `kf6-kirigami-devel`
`kf6-qqc2-desktop-style` and `qt6-qtmultimedia`.

```sh
cd frontends/kde
make install PREFIX="$HOME/.local"
"$HOME/.local/bin/podcastificator-kde"
```

To try KDE Union, install the style plugin (`plasma-union` on Fedora) and select it
in Plasma's Application Style settings. You can also choose it for this launch.

```sh
QT_QUICK_CONTROLS_STYLE=org.kde.union "$HOME/.local/bin/podcastificator-kde"
```

When the selected KDE style is unavailable in the Qt import paths, the frontend uses
the KDE desktop style where installed and Qt Basic otherwise.

Create or open an episode and import recordings, then run Prepare to generate its transcript. Select a word, then cut/restore it or correct its text. Corrections leave the cut selection and timings unchanged. The original text can be restored separately. Use Left/Right to navigate words, Delete to cut/restore, F2 to correct, Ctrl+F to find in the clip, F3 to find next and Ctrl+S to save. Drop and reorder whole clips as before. Save to commit the selection. Undo and redo step through pending cuts, corrections, drops and order; Undo on a clean selection restores the previous saved revision. Play preview follows retained words in
the current selection, including unsaved cuts. Export writes a new version to the episode folder.
Export history shows saved scores and offers inspection, a quality check or restoration of a version's cuts. Inspect draws the published export waveform, plays that export rather than the edited preview, and jumps to timed findings when the stored score is current.

Preparation and export display CLI progress. Cancel requests a cooperative stop. The CLI may finish
its current clip or finish publishing output before returning. Settings exposes the main library
and transcription options, model management, installation diagnostics and AI provider selection.
AI suggestions use the saved edit. Accept individual corrections or cuts, then save the selection.

## KDE Flatpak

When `podcastificator-kde.flatpak` is attached to a release, install it with `flatpak install --user podcastificator-kde.flatpak` and run `flatpak run dev.marcosfarias.Podcastificator.Kde`. The GTK Flatpak remains separate.

CI builds and installs the x86-64 KDE Flatpak with its own CLI, Python and FFmpeg on the KDE 6.11
runtime. The app has access to the default Music/Podcastificator folder. Import uses the Qt file
dialog and the desktop file chooser portal where available. A custom library folder must be
accessible to the sandbox. Union depends on the runtime's QML imports, with the same style fallback
as the native install.

Use Split clip in the transcript controls to preview pause-based, manual, or AI topic boundaries. AI topics require explicit consent before sending the selected transcript to the configured provider; review the labels and exact boundaries before confirming. Manual edits on the selected clip are carried over only when the new transcription matches unambiguously. Use the CLI or web editor for editing show formats and prompts. The native
experience covers word cuts, corrections, playback, waveform inspection of published exports, preparation and export. Save drafts before leaving a page.
