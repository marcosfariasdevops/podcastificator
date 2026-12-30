# KDE frontend

The KDE frontend opens the episode library in Kirigami. It runs
`podcastificator project list --json` in the background and reads version 1 of the
[CLI protocol](cli.md). Install the Podcastificator CLI separately and make it available on
the desktop session's `PATH`. Set `PODCASTIFICATOR_CLI` to the path of an installed CLI to
override it. The frontend uses the same episode folder as the CLI, including
`PODCASTIFICATOR_EPISODES`.

Install a C++ toolchain, Rust, Qt 6 development files (Base and Declarative), and the
Kirigami and Qt Quick Controls QML modules. On Fedora, use `gcc-c++`, `make`, `rust`,
`cargo`, `qt6-qtbase-devel`, `qt6-qtdeclarative-devel`, `kf6-kirigami-devel`
and `kf6-qqc2-desktop-style`.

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

The episode browser shows each project's stage and opens its details. Editing,
synchronized playback, export and desktop packaging are tracked in
[#171](https://github.com/marcosfariasdevops/podcastificator/issues/171).
