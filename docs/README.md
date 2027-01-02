# Documentation

How podcastificator works, step by step, with diagrams of the main flows. The [README](../README.md) ([pt-BR](../README.pt-BR.md)) has what the app does, the setup and a quick start.

| page | covers |
|---|---|
| [Command line clients](cli.md) | JSON output, event streaming and cancellation |
| [Windows frontend](windows.md) | Native WinUI editor, CLI runtime and MSIX preview |
| [KDE frontend](kde.md) | Install the episode browser and choose a Qt Quick Controls style |
| [Making an episode](episodes.md) | the commands, the `prepare` cache, render versions, editing `edit.md` |
| [The web UI](web-ui.md) | the projects page (`podcastificator web`) and the editor (`podcastificator edit`), local AI buttons |
| [Ordering and splitting clips](ordering.md) | files without numbers, one long file cut into pieces |
| [Quality checks](quality.md) | the checks, auto fix, speed to fit, the score |
| [Show formats](formats.md) | the YAML in `~/.config/podcastificator/formats/` |
| [Code map](code-map.md) | which module does what |
| [Flatpak](flatpak.md) | the package, what is in it, its permissions and its CI build |
| [Releasing](releasing.md) | versions, the changelog and cutting a release |
| [Testing and the gate](testing.md) | what CI runs, review tiers and auto-merge |
| [Native release acceptance](native-acceptance.md) | real desktop, accessibility and parity verification |

[features/](features/) holds the plans of features built in batches.

## Diagrams

| diagram | in |
|---|---|
| the pipeline, clips to a scored render | [README](../README.md#how-it-works) |
| what each command writes in the episode folder, when a prepared clip is stale | [Making an episode](episodes.md#the-episode-folder) |
| how a file gets its place | [Ordering and splitting clips](ordering.md#files-without-numbers) |
| one render, `edit.md` to `score.json`, and what the score averages | [Quality checks](quality.md) |
| which model an AI button asks, a job run from the page, the app window's lifetime | [The web UI](web-ui.md) |
| how the modules depend on each other | [Code map](code-map.md) |
| the sandbox and its portals, the CI build | [Flatpak](flatpak.md) |
| a release | [Releasing](releasing.md) |
| issue to merge | [CONTRIBUTING](../CONTRIBUTING.md#commits-and-pull-requests) |

Flows are fenced `mermaid` blocks, which GitHub renders: nothing to build, no image files.

- Where: in the topic doc, under the section it explains; module-level ones in the [code map](code-map.md). No diagrams folder.
- Type: `flowchart` for data paths and decisions, `sequenceDiagram` for messages between parties (the page, the server, a job), `stateDiagram-v2` for lifecycles (a prepared clip).
- Size: one idea per diagram, at most about 15 nodes or 12 messages; split rather than grow.
- Names: the real module, file, setting and endpoint names. No colours, themes, `classDef` or `style`, so GitHub's dark mode stays readable.
- Text: a sentence before each diagram says what it shows. The prose stays the specification, and a change to a diagrammed flow updates its diagram in the same pull request.
- Syntax, since nothing renders it locally: put a label with punctuation, parentheses, slashes, colons, `@` or `#` in double quotes and break lines with `<br/>` inside them; keep semicolons and `#` out of `sequenceDiagram` messages; in `stateDiagram-v2` use ids without spaces.
