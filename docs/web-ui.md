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
loudness), and the transcription model; the form starts from the defaults of **Settings → Transcription**, except for a model, or a language other than `auto`, that the format you start from names itself (`bom-dia-cuite` names its language; the starters Interview and Solo are on `auto` and take the Settings language), and what it writes into the new format is kept there: changing the default later does not reach that format. Anything else is edited in the YAML file. Each project shows four steps. **Add audio**: drop files or
pick them, and they are numbered in play order the way `new` does it; files added later go after the clips already
there, and a file already in `raw/` is skipped. **Prepare** runs `prepare`. **Open editor** opens the editor below at
`/p/<project>/`. **Export** renders the saved `edit.md` and lists every render to download, with its score.

The server stages each audio file only after receiving the full upload. Wait for any running job on that
episode to finish before adding files. After importing a batch, the server reloads the editor on its next use.

**TinyASR (experimental)** is available on Linux x86-64. Set the model in New project or use `model: tinyasr` in the transcription section of the format. Auto considers Portuguese and English. Choose a language explicitly for any other recording. The language list shows the pack and its download size. Prepare also downloads a shared 1.9 MB voice detector once. Verified files stay in `$XDG_CACHE_HOME/podcastificator/tinyasr` (normally under `~/.cache`). Vocabulary prompts and the Whisper model manager apply only to Whisper.

## Transcription settings

**Settings** has three pages in a sidebar (tabs on a narrow window): **General** (`#settings`: language, appearance, notifications, library), **Transcription** (`#settings/transcription`) and **AI** (`#settings/ai`: the feature switches, the provider and, for the local provider only, Local AI). Each setting is a row, its title on the left and its control on the right, in boxed groups like libadwaita's preferences; both pages declare `color-scheme`, so native controls and dropdown lists follow the light or dark style.

**Settings → Transcription** (kept in `settings.json` as `whisper_model` and `language`) sets the Whisper model (tiny, base, small, medium or large-v3, each with its download size and speed on a CPU) and the spoken language, or **Detect automatically**, that the New project form starts from. It does not touch a format already made, so no existing episode turns outdated or is transcribed again; edit `language` or `transcription.model` in the format's YAML to change one. Below them the section lists the models already downloaded with their size on disk; **Remove** deletes one from the Hugging Face cache (not while a job runs), and the next **Prepare** downloads it again.

## Editing in the browser

```bash
uv run podcastificator edit episodes/bdc-2026-11-06       # opens http://localhost:8765/
```

**Settings → AI → Local AI** chooses the Ollama instance (the app's own, started on a free port; the system's, `127.0.0.1:11434`; or another URL, with a **Save and test** button that saves the choice and shows the version) and the model: the instance's models are listed with their size, any model can be pulled by name (progress in the log) and a model the app pulled can be removed (the **Remove** button is greyed while the AI is off in **Use the AI features**, since removing starts Ollama). A note says when the model is small or large for the features. The choice applies to the next AI job with no restart; `PODCASTIFICATOR_OLLAMA` and `PODCASTIFICATOR_LLM` still override it and are shown as such. The AI buttons ask the provider chosen under **Settings → AI → AI provider**: the local Ollama model, or the Claude,
OpenAI or OpenCode API (see the README). With OpenCode, the model is picked from a list of the paid chat models the account has enabled, which the page asks OpenCode for whenever **Settings → AI** opens with that provider and a key.

**Settings → AI** has a switch per AI feature (order check, retakes, cuts to fit, episode text, proper names, transcript corrections, split by topic, filler words by context), all on by default, and a **Use the AI features** switch for the whole AI. The switches are about the feature, so they hold for every provider (local, Claude, OpenAI, OpenCode). A feature that is off has no button in the episode page and its endpoint (`/api/order`, `/api/retakes`, `/api/fit-cuts`, `/api/episode-text`, `/api/names`, `/api/review`, `/api/topics`, `/api/fillers`) answers 403 with the reason; `prepare` skips the order check, with no "AI not available" note, and still orders by the heuristic. Turning the whole AI off also stops the app's own `ollama serve` and keeps it from starting (the system's Ollama or a URL is left alone, as are the cloud providers' keys); it is refused while a job runs. While the AI is off the Local AI setup and the model pull are refused (their buttons are greyed) rather than starting Ollama, and Sorting offers no "Content (local model)" order. They are the `ai_on` and `ai_features` keys of `settings.json`; `ai_after_prepare` is the search for retakes after Prepare.

**Settings → AI → Instructions** shows what each feature is asked and lets you rewrite it (up to 2,000 characters), with
**Restore default**. Only the instruction is yours: the app always adds what it needs around it, so there are no
placeholders to keep. That is the transcript, the episode's title or the seconds to cut, and the answer format, which is
shown read-only. An instruction equal to the default is not stored (`ai_prompts` in `settings.json`), and a show can set
its own in its [format](formats.md), which wins. After a change to the order check's instruction, **Check order with
AI** (and **Prepare**, for files that came numbered) asks again.

Which model an AI button asks, and when it answers no:

```mermaid
flowchart TD
    btn["an AI button, prepare's order check<br/>or its search for retakes"] --> on{"Use the AI features on,<br/>and this feature's switch?"}
    on -- no --> off["403 with the reason,<br/>no button in the page"]
    on -- yes --> prov{"provider:<br/>PODCASTIFICATOR_AI, else ai.yaml,<br/>else ollama"}
    prov -- ollama --> inst["Ollama instance from Settings → AI → Local AI<br/>PODCASTIFICATOR_OLLAMA wins"]
    inst --> up{"server answers and<br/>has the model?"}
    up -- no --> grey["button greyed with the reason"]
    up -- yes --> local["local model answers,<br/>nothing leaves the computer"]
    prov -- "anthropic, openai or opencode" --> key{"API key and model?<br/>environment key wins"}
    key -- no --> grey
    key -- yes --> cloud["cloud API answers,<br/>the transcripts are sent to it"]
```

**Find retakes** and **Suggest cuts to fit** propose whole sentences: they end at punctuation or a pause of 1.5 s, not where
a line of the transcript does.

The app asks Ollama for a context of 4k, 8k or 16k tokens, the smallest that holds the transcript and the answer. A longer
episode is sent in parts for **Suggest cuts to fit** and **Generate episode text**; the order check needs all clips at
once and says when they are too long. These sizes replace the default of the Ollama instance, also a larger one, and a
larger context takes more memory. A cloud provider gets everything in one request. A part of the transcript that gets no
usable answer from **Suggest cuts to fit** is named in a note with the reason, and the others still count; when the server
is gone or takes too long, the remaining parts (or clips) are not asked.

The **Assistant** tab, beside **Steps** and **Issues**, holds every AI feature that is on: what it does, its button, its
results and a link to its instruction in Settings. With no AI set up it says so once, with the link to set it up. The
number on the tab counts the proposals waiting for you. Over the limit, the Edit step links to it. In the page of
`podcastificator edit`, which has no Settings, the instruction links are left out.

**Find retakes** asks the AI for false starts and production talk inside clips, shown underlined
and listed with **Cut** / **Cut all**; nothing is cut until you accept, and the button is greyed with the reason when
the AI is not set up. **Settings → AI → Find retakes after Prepare** (off by default) runs the same search, over what
`edit.md` keeps, at the end of **Prepare** and of `podcastificator prepare`; the proposals wait in the Assistant. They are kept in `work/retakes.json`, a
clip is asked about again only when its transcript, the instruction, the provider or the model changes, and **Dismiss**
drops them. When the AI fails, Prepare still finishes and says so.

**Find filler words** proposes words such as "tipo", "né" or "like" where they only fill time, each in its sentence. The
fixed list of the format (`check.fillers`), its count and the score do not change.

**Review transcript** lists words the transcription misheard as heard → suggested, to **Correct**, leave or hear. The AI gets the
vocabulary of the show and the episode. Accepting uses the word corrections below, so the audio does not change. A
suggestion that does not match the words at its place is not shown, and neither is one that would turn two words into one.

**Split by topic** is in the **Split…** dialog of a clip: see [Ordering and splitting clips](ordering.md).

**Suggest names** lists proper names the local model finds in the transcripts with checkboxes; checked
ones are appended to `vocabulary` in episode.yaml, and Whisper uses them from the next **Prepare…**, which is not
started for you.

**Generate episode text** asks the local model for a title, a short description and topic bullets from the
text you kept, writes them to `out/<name>-notes.md` and shows them in an editable box with **Copy**; generating again
keeps the previous file as `.bak`.

The same `edit.md`, as a page: click a word or drag across words to cut them (click again to restore), **Cut line**
on hover, **Drop clip** per clip, drag ⠿ to reorder, and **Listen as edited** or click a timestamp to hear a clip
with its cuts skipped. The header shows the episode length against the format's max as you go. **Save** (Ctrl+S)
writes `edit.md` with cuts as `~~text~~` and the old file kept as `edit.md.bak`; Ctrl+Z undoes. Saving refuses if
`edit.md` changed on disk since the page loaded. **Renders** opens a drawer listing every file
in `out/`, newest first, to play in the page, each with the cut list it was made from. **Load these cuts** brings
a render's cuts back into the page as unsaved changes (Ctrl+Z undoes); Save writes them to `edit.md`.

The transcript works without a mouse. It is one tab stop: Tab reaches the current word (underlined, also the last one
clicked), and a screen reader hears each word you move to and whether it is cut. **Keyboard shortcuts** above the
transcript lists the same keys:

| Key | What it does |
| --- | --- |
| ← → | previous or next word, on into the next line or clip |
| ↑ ↓ | the line above or below |
| Home, End | start or end of the line |
| Shift + a key above | select words, within the clip |
| Delete, Enter | cut the word or the selection, or restore it when all of it is cut; one Ctrl+Z undoes it |
| F2 | correct the word's text; Enter or Esc goes back to the word |
| Space | play the episode as edited, or pause |
| Esc | clear the selection, or stop playing |
| Ctrl+F | find words in every clip |
| Ctrl+Z | undo |
| Ctrl+Shift+Z, Ctrl+Y | redo |
| Ctrl+S | save |

**▶ Listen to episode** above the transcript, or Space, plays the episode in its order as edited: it skips the cuts and
the dropped clips, waits the format's gap between clips, lights up the word playing and scrolls along until you scroll
away. It starts from the current word when that is in view, else from the clip at the top, and a pause leaves the current
word where the sound stopped, ready to cut. An edit made while it plays counts from the next word. It is a preview:
loudness, auto fix, speed to fit, shortened pauses, intro and outro need a render. Space keeps its usual meaning in a text
field or on a button.

**⌕ Find**, or Ctrl+F, looks for words in the text as shown, corrections included. Case and accents do not matter, nor does
punctuation unless you type some, and a phrase is found across lines but not across clips. Matches are marked, also in
struck text, with a count such as "3 of 12"; a dropped clip shows no text, so it is not searched. Enter goes to the next
match and Shift+Enter to the previous one. Esc closes the bar and leaves you on the word found, ready to cut.

**Undo** has a **Redo** beside it: it repeats what was undone, until you make another change.

To correct a misheard word, double-click it, or turn on **✎ Correct words** above the transcript, where a click corrects
instead of cutting (Esc turns it off). Enter applies the text, Esc leaves it; empty text, or **Use the transcript's**,
goes back to the original. It can be several words, needs a letter or digit, and cannot hold `~ { } < >`. A corrected
word has a dotted line under it and shows the transcript's on hover. Only the text changes: the audio, the times and the
cuts stay. The AI features read the corrected text, saved or not; the checks of a render count fillers in the
transcript as it was. Words corrected by hand in `edit.md` show up the same way, and Save keeps them (see
[Making an episode](episodes.md)). **Load these cuts** keeps your corrections and adds the render's for other words.

The page runs the other steps too, one at a time, with progress and results in a strip under the length:
**Render** (in the header and the Renders drawer) writes the saved `edit.md` as the next version in `out/` and
lists what its checks found, with its score; **Check** on a render re-runs every quality check against it and scores it again; **Prepare…** sets
the episode's vocabulary (saved to `episode.yaml`) and redoes out-of-date clips, optionally every clip or a fresh
`edit.md` (the old one kept as `edit.md.bak`). Each asks you to save first. `edit` still needs a `prepare` first
when a clip is out of date; `podcastificator web` creates episodes and prepares them from the browser.

How a step started from the page runs: one job per project, which the page follows until it ends.

```mermaid
sequenceDiagram
    participant P as Page
    participant S as Local server, webui.py
    participant J as Job thread
    participant E as Episode, episode.py
    P->>S: POST /api/render, or prepare, check, fix, an AI step
    alt another job or a split holds the project
        S-->>P: error err.busy
    else the project is free
        S->>J: start the job, holding the project lock
        S-->>P: job started
        J->>E: render, prepare, check
        loop until the job is done
            P->>S: GET /api/job
            S-->>P: progress, log and logCodes
        end
        E-->>J: notes, score, file
        J-->>S: result, lock released
        P->>S: GET /api/job
        S-->>P: done, with notes and score
    end
```

The **Sorting** selector offers "Off (as received)" plus one entry per method; methods that could not run are greyed
with the reason. Choosing one reorders the page only: Save writes it, Ctrl+Z undoes. Each clip has a badge for how it
got its place, in the warning colour for guesses.

## The app window

`podcastificator app`, what the Flatpak runs, opens the web UI in a GTK 4 + libadwaita window with WebKitGTK
6.0. It serves the same pages on a free port of 127.0.0.1, only while the window is open: closing it, or **Quit**
on the page, stops the server and the `ollama serve` it started. The code is in `desktop.py`.

What the window starts and stops:

```mermaid
sequenceDiagram
    participant U as You
    participant W as Window, desktop.py
    participant S as Local server, webui.py
    participant O as ollama serve
    U->>W: open Podcastificator
    W->>S: start on a free port of 127.0.0.1
    W->>S: load the projects page in WebKitGTK
    S->>O: start the app's own, when an AI job, the setup or a pull needs it
    U->>W: close, Ctrl+Q, or Quit on the page
    W->>W: the page asks first about unsaved edits or a running job
    W->>S: POST /api/quit, 409 while a job runs unless forced
    S->>O: stop the ollama serve it started
    S-->>W: server stopped, the window closes and saves its size
```

- It follows the desktop's light or dark style and accent colour, and the page gets the style as
  `prefers-color-scheme`.
- **Settings → General → Language** picks System, English or Português (Brasil). Every string of the pages is a key in `src/podcastificator/i18n/en.json` and `pt-BR.json`: static text is written `{{key}}` in the HTML and filled in by the server (escaped) before the first paint, which also sets `lang` on `<html>` and injects the catalogue; scripts call `t(key, {vars})` and `tn(key, n, {vars})` (plurals are `key.one` / `key.other`) and format dates with `LANG` and numbers with `nf(x, digits)` (`Intl.NumberFormat`), so pt-BR shows a decimal comma; the pt-BR engine notes do too (the values named in `i18n.NUMBERS`; clip ids such as `004.1` and times such as `0:22.3` keep their dot). System means `LANGUAGE`/`LANG` of the process in the app window and the browser's `Accept-Language` in a plain browser. Errors the server shows are `i18n.Invalid`, `Failed` or `Missing` with a key: the API answers `{"error": <translated>, "code": <key>, "values": {...}}`. A job's log and errors are worded in the language of the request that started it. The engine's messages (check notes, plan notes, `edit.md` notes, clip warnings, prepare and render log lines, sorting reasons) are `i18n.Note`: a str whose text is the English and which also carries a catalogue key and values (`note.*`, `warn.*`, `log.*`, `sort.*`). What a cache, `score.json` or the auto-order record kept as plain English is found again by its text (`i18n.recognize`). The API answers each list `notes`, `warnings` and `log` worded in the language in use with a sibling `notesCodes`, `warningsCodes`, `logCodes` of keys (null for a text with none), which is what the editor filters on and groups by. A score's grade, metric labels and measured values are worded the same way (`score.*` keys), while `score.json` and the command line keep the English of `score.py`. The menu and tooltips of the app window are built once, so a language change reaches them the next time it opens; the page reloads at once. The window's own strings (menu, About, toasts, the quit question) are `_("...")` in `desktop.py`, translated by `po/pt_BR.po`, which `po.py` parses at run time, so the Flatpak needs no `msgfmt` step; the desktop file has `Comment[pt_BR]` and the metainfo `xml:lang="pt_BR"` text. To add a language: a catalogue, a `.po`, an entry in `i18n.LANGS`, and the desktop and metainfo text.
- **Settings → General → Appearance** picks System, Light or Dark. The server writes the choice into each page (`data-theme` on `<html>` and the `theme-color` meta) so a browser shows it from the first paint; System leaves it to `prefers-color-scheme`. The window follows the setting within a second through `Adw.StyleManager`.
- The header bar has Back (Alt+←) and the main menu: **Settings** (Ctrl+,), **About** and **Quit** (Ctrl+Q). The projects page hides its own Settings and Quit buttons there: the server marks a page it serves to the window with `data-shell="window"` on `<html>`.
  F5 reloads the page.
- A link that leaves the local server opens in the default browser.
- Exporting an episode asks where to save it (the file chooser portal in the Flatpak).
- A prepare, export or AI job that ends while the window is not the active one shows one desktop notification
  (the Notification portal in the Flatpak) with its result: done with the score and file, or the error. Clicking it
  raises the window on that episode. **Settings → General → Notifications** turns this off. In a browser, the same page can
  use the Notification API: tick **Show them in this browser** there and allow it; the page notifies while its tab
  is hidden, for a prepare or an export only (the AI jobs run in the editor, which does not notify).
- The window size is kept in `window.json` in the app's config folder
  (`~/.var/app/io.github.marcosfariasdevops.Podcastificator/config/podcastificator/` in the Flatpak).
- Closing the window (Ctrl+W), Quit in the menu (Ctrl+Q) and Quit on the page all ask first while a job is running, and the editor also asks about unsaved edits or a split dialog with work in it.

`podcastificator web` serves the same pages to a browser; it is how a checkout runs the UI during development.

## Cancelling background work over HTTP

Read the current job from `GET /api/job` in the editor or the `job` field of
`GET /api/projects/<name>` in the library. While `cancellable` is true, send the job's
`{"token": "..."}` to `POST /api/job/cancel` or `POST /api/projects/<name>/cancel` respectively.
In the library, editor routes have the prefix `/p/<name>`. A stale token or a job already
publishing its output returns `{"accepted": false}`.

An accepted request sets `cancelling` until the worker reaches a safe stopping point.
Preparation finishes the current clip so its transcript cache stays usable. An active FFmpeg or model call can finish first. Check `done` and `cancelled` before retrying.
Completed cache entries and saved settings can remain. Cancellation closes before mastering
a render, replacing the edit or publishing episode notes.
