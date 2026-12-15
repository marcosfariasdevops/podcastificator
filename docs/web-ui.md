# The web UI

## Projects page

Run every step from the browser instead:

```bash
uv run podcastificator web                                # opens http://localhost:8765/ over episodes/
```

The page files every project in `episodes/` in folders by format, then year, then month, each episode with where it
stands. **New episode** asks for a title, a format and a date (kept as `date:` in `episode.yaml`; inside a folder it
starts in that folder's format and month) and makes an empty episode folder named after the title and date. Projects
made before the date field are filed by a dd/mm/yyyy in their title or folder name. **New project** makes a new show format in
the formats folder (`~/.config/podcastificator/formats/`): a name, the format to start from (its audio cleanup, speaker rules and cut phrases are copied) and the
main settings (vocabulary, max duration, language, editing gaps and pauses, speed-up, output type, bitrate and
loudness). Anything else is edited in the YAML file. Each project shows four steps. **Add audio**: drop files or
pick them, and they are numbered in play order the way `new` does it; files added later go after the clips already
there, and a file already in `raw/` is skipped. **Prepare** runs `prepare`. **Open editor** opens the editor below at
`/p/<project>/`. **Export** renders the saved `edit.md` and lists every render to download, with its score.

## Editing in the browser

```bash
uv run podcastificator edit episodes/bdc-2026-11-06       # opens http://localhost:8765/
```

The AI buttons ask the provider chosen under **Settings → AI provider**: the local Ollama model, or the Claude or
OpenAI API (see the README).

**Find retakes** (Edit step) asks the AI for false starts and production talk inside clips, shown underlined
and listed with **Cut** / **Cut all**; nothing is cut until you accept, and the button is greyed with the reason when
the AI is not set up.

**Suggest names** (Prepare step) lists proper names the local model finds in the transcripts with checkboxes; checked
ones are appended to `vocabulary` in episode.yaml, and Whisper uses them from the next **Prepare…**, which is not
started for you.

**Generate episode text** (Steps tab) asks the local model for a title, a short description and topic bullets from the
text you kept, writes them to `out/<name>-notes.md` and shows them in an editable box with **Copy**; generating again
keeps the previous file as `.bak`.

The same `edit.md`, as a page: click a word or drag across words to cut them (click again to restore), **Cut line**
on hover, **Drop clip** per clip, drag ⠿ to reorder, and **Listen as edited** or click a timestamp to hear a clip
with its cuts skipped. The header shows the episode length against the format's max as you go. **Save** (Ctrl+S)
writes `edit.md` with cuts as `~~text~~` and the old file kept as `edit.md.bak`; Ctrl+Z undoes. Saving refuses if
`edit.md` changed on disk since the page loaded. Words you corrected by hand in `edit.md` are flagged on load,
because saving from the page writes the transcript's spelling back. **Renders** opens a drawer listing every file
in `out/`, newest first, to play in the page, each with the cut list it was made from. **Load these cuts** brings
a render's cuts back into the page as unsaved changes (Ctrl+Z undoes); Save writes them to `edit.md`.

The page runs the other steps too, one at a time, with progress and results in a strip under the length:
**Render** (in the header and the Renders drawer) writes the saved `edit.md` as the next version in `out/` and
lists what its checks found, with its score; **Check** on a render re-runs every quality check against it and scores it again; **Prepare…** sets
the episode's vocabulary (saved to `episode.yaml`) and redoes out-of-date clips, optionally every clip or a fresh
`edit.md` (the old one kept as `edit.md.bak`). Each asks you to save first. `edit` still needs a `prepare` first
when a clip is out of date; `podcastificator web` creates episodes and prepares them from the browser.

The **Sorting** selector offers "Off (as received)" plus one entry per method; methods that could not run are greyed
with the reason. Choosing one reorders the page only: Save writes it, Ctrl+Z undoes. Each clip has a badge for how it
got its place, in the warning colour for guesses.

## Install as an app

`podcastificator app` opens the web UI in its own window, with no browser or terminal. It serves the same pages
on a free port, only while the window is open: closing it stops the server and the `ollama serve` it started.
The window comes from [pywebview](https://pywebview.flowrl.com/), an optional dependency:
`uv tool install 'podcastificator[app]'` (or `pipx install 'podcastificator[app]'`). That pulls Qt's web engine
from wheels; where PyGObject and WebKit2GTK 4.1 can be imported (a system Python, the Flatpak), pywebview uses GTK
instead. pywebview's GTK backend is GTK 3 with WebKit2GTK 4.1 (4.0 as a fallback); it does not use WebKitGTK 6.

`podcastificator app --install` adds it to the app launcher: `io.github.marcosfariasdevops.Podcastificator.desktop`
in `~/.local/share/applications` and the icon in `~/.local/share/icons` (`$XDG_DATA_HOME` when set). The entry
runs this install of podcastificator by its full path. `--uninstall` removes both. The code is in `desktop.py`.
The [Flatpak](flatpak.md) is this window with everything it needs in one install.

### From the browser

The web UI is a PWA: in Chrome, Chromium or Edge, open `http://localhost:8765/` and choose **Install** in the
address bar (or the menu). It opens in its own window with the podcastificator icon, from the app launcher.
Firefox on Linux does not install web apps.

The app is still the local server: start `podcastificator web` first. When it is not running, the window shows
how to start it and opens the app as soon as the server answers. The service worker (`/sw.js`) caches nothing
else; the manifest, icons and that page are in `src/podcastificator/app/`. The installed app is tied to its port,
so keep the default 8765.
