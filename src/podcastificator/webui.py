"""`podcastificator edit`: pick cuts in a web page instead of a text editor. `podcastificator web`: every project in
the episodes folder on one page (projects.html), where a project is created, given its audio, prepared and exported,
and opened in this editor.

The page shows edit.md as a document: strike words by clicking or dragging across them, drop whole
clips, drag clips into a new order, listen to any clip as edited. Saving writes edit.md (struck words
come out as ~~text~~, dropped clips lose their section), keeping the previous file as edit.md.bak.
A drawer lists every render in out/ to play, each with the cut list it was made from, which the page can
load back in as unsaved changes. A long clip can be split from the page (see split.py): the pieces are prepared
and take the clip's place in edit.md, keeping every other clip's cuts. Render, check and prepare run from the page
too, one at a time, as a background Job the page polls.

    Editor   the episode's edit.md as a Selection: preview it, save it (refuses if edit.md changed meanwhile)
    Job      a render, check or prepare running in a thread: its log so far, then its result or error
    Workspace the episodes folder: list, create, upload audio, prepare and export per project, an Editor per project
    server() a local HTTP server for webui.html, the JSON API and the clips' enhanced audio (and with a Workspace,
             projects.html and the projects API at /, each project's editor under /p/<name>/)
"""

from __future__ import annotations

import json
import os
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote

import yaml

from . import (aiprovider, config, i18n, jobs, localai, notices, portal, projects,
               prompts, settings, split, tinymodels, whispermodels)
from .clipops import PrepareFailed
from .config import Format, load_format
from .editor import (Busy, Conflict, Editor, FeatureOff, NotAList, _dump, _version, prepare_episode,
                     load_selection as _load, load_text as _load_text, output_file)
from .episode import Episode
from .jobs import Job
from .prepared import StaleClip

PAGE = Path(__file__).with_name("webui.html")
HOME = Path(__file__).with_name("projects.html")
THEME_COLORS = {"light": "#eef1ea", "dark": "#151a1b"}   # the pages' --paper in each scheme
# The app icon, served under /app/ as the pages' favicon; the Flatpak installs the same file.
APP = Path(__file__).with_name("app")
APP_TYPES = {".svg": "image/svg+xml"}
APP_FILES = {f.name: f for f in APP.iterdir() if f.suffix in APP_TYPES}
# Replaces the installable web app's service worker (gone in 0.3.0): it unregisters itself, drops its cache and reloads
# the open pages, so a browser that installed the app stops showing the old offline page.
SW_GONE = b"""self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(caches.keys()
  .then((keys) => Promise.all(keys.map((k) => caches.delete(k))))
  .then(() => self.registration.unregister())
  .then(() => self.clients.matchAll({ type: "window" }))
  .then((pages) => pages.forEach((p) => p.navigate(p.url)))));
"""

# Format settings the home page's New project form sets, as "section.key": type. The rest come from the base format.
FORMAT_FIELDS = {"language": str, "vocabulary": str, "max_duration": float, "transcription.model": str, "edit.gap": float, "edit.max_pause": float,
                 "edit.pad": float, "edit.max_speedup": float, "output.format": str, "output.bitrate": str,
                 "output.loudness": float}
OUT_TYPES = {".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".wav": "audio/wav", ".md": "text/plain; charset=utf-8"}


class Workspace:
    """The episodes folder behind `podcastificator web`: every project, creating one, adding its audio, and prepare
    and export as a background Job per project. Each project's Editor opens on first use, at /p/<name>/, and
    shares the project's lock, so a job started from either page waits for the other."""

    def __init__(self, root: Path, transcriber=None, fixed: str | None = None):
        """fixed: what set root when Settings may not change it: settings.COMMAND_LINE or an environment variable."""
        self.root, self.transcriber, self.fixed = root, transcriber, fixed
        self._editors: dict[str, Editor] = {}
        self._jobs: dict[str, Job] = {}
        self._locks: dict[str, threading.Lock] = {}

    def move(self, root: Path) -> None:
        """Show the projects in another folder (created if missing); the old folder is left as it is.
        Raises ValueError when root is fixed or cannot be used, Busy while a job runs."""
        if self.fixed == settings.COMMAND_LINE:
            raise i18n.Invalid("err.folder_fixed_cli")
        if self.fixed:
            raise i18n.Invalid("err.folder_fixed", fixed=self.fixed)
        if busy := [n for n, lock in self._locks.items() if lock.locked()]:
            raise Busy("err.wait_for", names=", ".join(busy))
        root = Path(root).expanduser()
        if os.environ.get("FLATPAK_ID") and not (_under(root, settings.default_episodes()) or portal.is_document(str(root))):
            raise i18n.Invalid("err.folder_unreachable", root=str(root))
        try:
            root.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            raise i18n.Invalid("err.folder_cannot_use", root=str(root), detail=str(e.strerror)) from None
        if not os.access(root, os.W_OK | os.X_OK):
            raise i18n.Invalid("err.folder_not_writable", root=str(root))
        self.root = root
        self._editors.clear()
        self._jobs.clear()
        self._locks.clear()

    def episode(self, name: str) -> Episode:
        if not projects.NAME.fullmatch(name):
            raise i18n.Missing("err.no_project", value=repr(name))
        return projects.open_project(self.root, name)

    def _ended(self, name: str, job: Job, editor: bool = False) -> None:
        """Tell the app window a job ended (see notices); never lets that fail the job."""
        try:
            notices.BUS.publish(job.kind, name, job.result, job.error, editor)
        except Exception:   # a notice is a courtesy
            pass

    def _lock(self, name: str) -> threading.Lock:
        if not projects.NAME.fullmatch(name):
            raise i18n.Missing("err.no_project", value=repr(name))
        return self._locks.setdefault(name, jobs.episode_lock(self.root / name))

    def editor(self, name: str) -> Editor:
        """The project's Editor. Raises StaleClip while it needs prepare."""
        if name not in self._editors:
            ed = Editor.open(self.episode(name), self.transcriber)
            self._lock(name)   # register the same episode lock for library operations
            ed.on_done = lambda job: self._ended(name, job, editor=True)
            self._editors.setdefault(name, ed)
        return self._editors[name]

    def projects(self) -> dict:
        fmts, app = [load_format(f) for f in sorted(config.formats_dir().glob("*.yaml"))], config.defaults()
        return {"tinyasr": tinymodels.catalog(), "formats": [{"name": f.path.stem, "label": f.name, "settings": _prefill(f, app)} for f in fmts],
                "defaults": _settings(config._build(config.formats_dir() / "defaults.yaml", app)),
                "projects": projects.list_projects(self.root, self.summary)}

    def summary(self, name: str) -> dict:
        if not projects.NAME.fullmatch(name):
            raise i18n.Missing("err.no_project", value=repr(name))
        job = self._jobs.get(name)
        # Snapshot before reading files. A prepare that ends during discovery still needs one more poll.
        snapshot = job.dump() if job else None
        active = bool(snapshot and not snapshot["done"])
        busy = active or self._lock(name).locked()
        result = projects.summary(self.root, name, self.transcriber, preparing=active and snapshot["kind"] == "prepare")
        if "error" not in result:
            result.update(busy=busy, job=snapshot)
        return result

    def create(self, title: str, fmt: str, day: str = "") -> dict:
        ep = projects.create(self.root, title, fmt, day)
        return self.summary(ep.root.name)

    def create_format(self, body: dict) -> dict:
        """A new show format (what the page calls a project) in formats/: `base`'s YAML (another format, or none for
        the defaults) with `name` and the FORMAT_FIELDS in body over it. An empty max_duration means no limit.
        Raises ValueError for a taken name or a value the format would not load with; then nothing is written."""
        label = str(body.get("name") or "").strip()
        stem, base = projects.slug(label), str(body.get("base") or "")
        if not stem:
            raise i18n.Invalid("err.project_name_required")
        with config.formats_write_lock():
            dst = config.formats_dir() / f"{stem}.yaml"
            if dst.exists() or label in (load_format(f).name for f in config.formats_dir().glob("*.yaml")):
                raise i18n.Invalid("err.project_exists", value=repr(label))
            d = yaml.safe_load(config.decode_yaml(projects.format_file(base).read_bytes())) if base else {}
            d["name"] = label
            model = str(body.get("transcription.model", (d.get("transcription") or {}).get("model"))).strip()
            if model == "tinyasr":
                tinymodels.require_available()
            for key, typ in FORMAT_FIELDS.items():
                if key not in body:
                    continue
                v = str(body[key]).strip()
                if not v and key not in ("vocabulary", "max_duration"):
                    raise i18n.Invalid("err.field_empty", setting=key)
                if key == "transcription.model" and v != "tinyasr":   # faster-whisper would load a folder or a hub repository by name
                    v = settings.CHECKS["whisper_model"](v)
                elif key == "language" and model != "tinyasr":
                    v = settings.CHECKS["language"](v)
                v = None if key == "max_duration" and not v else typ(v)   # a bad number raises ValueError
                v = int(v) if isinstance(v, float) and v.is_integer() else v
                *sect, k = key.split(".")
                (d.setdefault(sect[0], {}) if sect else d)[k] = v
            fmt = config._build(dst.resolve(), config._merge(config.DEFAULTS, d, ""))
            config.publish_format(dst, yaml.safe_dump(d, allow_unicode=True, sort_keys=False), replace=False)
            return {"name": stem, "label": fmt.name, "settings": _prefill(fmt, config.defaults())}

    def upload(self, name: str, filename: str, body, length: int) -> dict:
        """Keep one uploaded file in the project's .upload/ until add_uploads places the batch."""
        lock = self._lock(name)
        if not lock.acquire(blocking=False):
            raise Busy("err.busy_project")
        try:
            return {"file": projects.stage_audio(self.episode(name), filename, body, length)}
        finally:
            lock.release()

    def add_uploads(self, name: str) -> dict:
        """Place every uploaded file into raw/ (see Episode.add_audio), then clear .upload/. Busy while a job runs."""
        lock = self._lock(name)
        if not lock.acquire(blocking=False):
            raise Busy("err.busy_project")
        try:
            warnings = projects.import_staged(self.episode(name))
            self._editors.pop(name, None)
        finally:
            lock.release()
        return {"warnings": warnings, "project": self.summary(name)}

    def prepare(self, name: str) -> dict:
        def work(ep, log):
            return prepare_episode(ep, log, self.transcriber)
        return self._start(name, "prepare", work)

    def export(self, name: str, speed: bool = False, target: float | None = None) -> dict:
        """Render edit.md as saved into the next version in out/ (see Episode.render)."""
        def work(ep, log):
            path, dur, notes, sc = ep.render(log=log, transcriber=self.transcriber, speed=speed, target=target)
            return {"name": path.name, "duration": dur, "notes": notes, "score": sc}
        return self._start(name, "export", work)

    def _start(self, name: str, kind: str, work) -> dict:
        ep, lock = self.episode(name), self._lock(name)
        if not lock.acquire(blocking=False):
            raise Busy("err.busy_project")
        prev = self._jobs.get(name)
        job = self._jobs[name] = Job((prev.id + 1) if prev else 1, kind)

        return job.start(lambda log: work(ep, log), lock,
                         invalidate=lambda: self._editors.pop(name, None),
                         on_done=lambda finished: self._ended(name, finished))


def _prefill(f: Format, d: dict) -> dict:
    """_settings(f) for the New project form: a language the format's file does not name or leaves on auto, or a model it does not name,
    comes from Settings → Transcription (d, from config.defaults()) instead of the built-in default."""
    s, raw = _settings(f), yaml.safe_load(f.path.read_text()) or {}
    if raw.get("language", "auto") == "auto":   # on auto, the starters' language, the form offers the Settings one
        s["language"] = d["language"]
    if "model" not in (raw.get("transcription") or {}):
        s["transcription.model"] = d["transcription"]["model"]
    return s


def _settings(f: Format) -> dict:
    """The FORMAT_FIELDS of a format, to prefill the New project form."""
    return {"language": f.language, "transcription.model": f.transcription.model, "vocabulary": f.vocabulary, "max_duration": f.max_duration,
            "edit.gap": f.edit.gap, "edit.max_pause": f.edit.max_pause, "edit.pad": f.edit.pad,
            "edit.max_speedup": f.edit.max_speedup, "output.format": f.output.format,
            "output.bitrate": f.output.bitrate, "output.loudness": f.output.loudness}


def _cancel(job: Job | None, body: dict) -> dict:
    """A stale tab must never cancel a replacement job, even after reopening an editor."""
    return {"accepted": job is not None and isinstance(body, dict) and body.get("token") == job.token and job.cancel()}


def _target(body: dict) -> float | None:
    """The speed-to-fit target in seconds the page sent, if any."""
    t = body.get("target")
    return None if t in (None, "") else float(t)


def _split_args(body: dict) -> dict:
    at = body.get("at") or None
    pieces = body.get("pieces")
    return {"clip_id": str(body["clip"]), "pieces": int(pieces) if pieces not in (None, "") else None,
            "at": [split.seconds(str(t)) for t in at] if at else None,
            "fill": None if body.get("fill") is None else bool(body["fill"])}


def _handler(editor: Editor | None = None, ws: Workspace | None = None):
    """Serves `editor` at /, or with `ws` the projects home at / and each project's editor under /p/<name>/."""
    class H(BaseHTTPRequestHandler):
        _editor = editor

        def log_message(self, *a):
            pass

        def _send(self, code: int, body: bytes, ctype: str, headers=()):
            try:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                for h in headers:
                    self.send_header(*h)
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):   # the page went away (reload, closed tab) mid-answer
                self.close_connection = True

        def _json(self, obj, code=200):
            self._send(code, json.dumps(i18n.localize(obj), ensure_ascii=False).encode(), "application/json")

        def _foreign(self) -> bool:
            """A request naming another host: a web page that DNS-rebound its own name to 127.0.0.1."""
            port = self.server.server_address[1]
            if self.headers.get("Host") in (f"localhost:{port}", f"127.0.0.1:{port}"):
                return False
            self._send(403, i18n.t("err.forbidden").encode(), "text/plain")
            return True

        def do_GET(self):
            if self._foreign():
                return
            i18n.use(self.headers.get("Accept-Language"))
            path, editor = self.path.split("?")[0], self._editor
            if path == "/sw.js":   # a browser that installed the old web app checks here for its service worker
                return self._send(200, SW_GONE, "text/javascript", [("Cache-Control", "no-cache")])
            if path.startswith("/app/"):
                f = APP_FILES.get(path[len("/app/"):])
                return self._send(200, f.read_bytes(), APP_TYPES[f.suffix]) if f else self._send(404, i18n.t("err.not_found").encode(), "text/plain")
            if ws is not None:
                try:
                    if path == "/":
                        return self._send(200, themed(HOME.read_bytes()), "text/html; charset=utf-8", [("Cache-Control", "no-store")])
                    if path == "/api/projects":
                        return self._json(ws.projects())
                    if path == "/api/local-ai":
                        return self._json(localai.status())
                    if path == "/api/local-ai/models":
                        try:
                            return self._json({"models": localai.models()})
                        except RuntimeError as e:
                            return self._json(i18n.error_body(e), 502)
                    if path == "/api/local-ai/test":
                        return self._json(localai.test())
                    if path == "/api/settings":
                        return self._json(settings_status(ws))
                    if path == "/api/whisper-models":
                        return self._json(whispermodels.status())
                    if path == "/api/ai-provider":
                        return self._json(aiprovider.status())
                    if path == "/api/ai-provider/models":
                        try:
                            return self._json(provider_models(parse_qs(self.path.partition("?")[2]).get("provider", [""])[0]))
                        except ValueError as e:
                            return self._json(i18n.error_body(e), 400)
                    if m := re.fullmatch(r"/api/projects/([^/]+)", path):
                        return self._json(ws.summary(unquote(m[1])))
                    m = re.fullmatch(r"/p/([^/]+)(/.*)?", path)
                    if not m:
                        return self._send(404, i18n.t("err.not_found").encode(), "text/plain")
                    if not m[2]:   # the page's URLs are relative to /p/<name>/
                        return self._send(301, b"", "text/plain", [("Location", f"/p/{m[1]}/")])
                    name, path = unquote(m[1]), m[2]
                    if path.startswith("/out/"):   # exports download even while the project needs prepare
                        f = output_file(ws.episode(name).out, unquote(path[len("/out/"):]))
                        return self._file(f, OUT_TYPES.get(f.suffix, "application/octet-stream")) if f else \
                            self._send(404, i18n.t("err.not_found").encode(), "text/plain")
                    editor = ws.editor(name)
                except LookupError as e:
                    return self._send(404, i18n.message(e).encode(), "text/plain")
                except StaleClip:
                    return self._send(303, b"", "text/plain", [("Location", f"/#{quote(name)}")])
            if path == "/":
                return self._send(200, themed(PAGE.read_bytes()), "text/html; charset=utf-8", [("Cache-Control", "no-store")])
            if path == "/api/state":
                return self._json(editor.state())
            if path == "/api/renders":
                return self._json(editor.renders())
            if path == "/api/job":
                return self._json(editor.job.dump() if editor.job else None)
            if path.startswith("/audio/") and (src := editor.sources.get(path[len("/audio/"):])):
                return self._file(src.path, "audio/wav")
            if m := re.fullmatch(r"/api/(cuts|timeline|waveform)/(.+)", path):
                try:
                    name = unquote(m[2])
                    return self._json({"cuts": editor.cuts_of, "timeline": editor.timeline, "waveform": editor.waveform}[m[1]](name))
                except LookupError as e:
                    return self._json(i18n.error_body(e), 404)
                except ValueError as e:
                    return self._json(i18n.error_body(e), 400)
            if path.startswith("/out/") and (f := editor.output_file(unquote(path[len("/out/"):]))):
                return self._file(f, OUT_TYPES.get(f.suffix, "application/octet-stream"))
            self._send(404, i18n.t("err.not_found").encode(), "text/plain")

        def _file(self, path: Path, ctype: str):
            size = path.stat().st_size
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
            a, b, code = 0, size - 1, 200
            if m and (m[1] or m[2]):
                a, b, code = (int(m[1]), min(int(m[2] or size - 1), size - 1), 206) if m[1] else (max(0, size - int(m[2])), size - 1, 206)
                if a >= size or a > b:
                    return self._send(416, b"", ctype, [("Content-Range", f"bytes */{size}")])
            with path.open("rb") as f:   # the browser asks for ranges while seeking; never read the whole file
                f.seek(a)
                data = f.read(b - a + 1)
            hdrs = [("Accept-Ranges", "bytes")] + ([("Content-Range", f"bytes {a}-{b}/{size}")] if code == 206 else [])
            self._send(code, data, ctype, hdrs)

        def do_POST(self):
            if self._foreign():
                return
            i18n.use(self.headers.get("Accept-Language"))
            port = self.server.server_address[1]
            if self.headers.get("Origin") not in (None, f"http://localhost:{port}", f"http://127.0.0.1:{port}"):
                return self._send(403, i18n.t("err.forbidden").encode(), "text/plain")   # a form or fetch from another site
            path, editor = self.path.split("?")[0], self._editor
            try:
                length = int(self.headers.get("Content-Length", 0))
                if ws is not None and (m := re.fullmatch(r"/api/projects/([^/]+)/upload", path)):
                    return self._json(ws.upload(unquote(m[1]), unquote(self.headers.get("X-Filename", "")), self.rfile, length))
                body = json.loads(self.rfile.read(length) or "{}")
                if self.command == "PUT" and not (ws is not None and path == "/api/settings"):
                    return self._json(i18n.error_body(i18n.Invalid("err.method_not_allowed")), 405)
                if path == "/api/quit":   # stops Ollama and the server; asks first (409) while jobs run
                    if (busy := running(self._editor, ws)) and not body.get("force"):
                        return self._json({**i18n.error_body(Busy("err.still_running", names=", ".join(busy))), "running": busy}, 409)
                    localai.stop()
                    self._json({"stopped": True})
                    return threading.Thread(target=self.server.shutdown, daemon=True).start()
                if ws is not None:
                    if path == "/api/local-ai":
                        return self._json(localai.start())
                    if path == "/api/local-ai/pull":
                        return self._json(localai.start_pull(str(body.get("model") or "")))
                    if path == "/api/local-ai/delete":
                        try:
                            localai.remove_model(str(body.get("model") or ""))
                            return self._json({"models": localai.models()})
                        except (RuntimeError, OSError) as e:
                            return self._json(i18n.error_body(e), 502)
                    if path == "/api/settings":
                        if self.command != "PUT":
                            return self._json(i18n.error_body(i18n.Invalid("err.method_not_allowed")), 405)
                        return self._json(save_settings(ws, body))
                    if m := re.fullmatch(r"/api/settings/instruction/([^/]+)", path):
                        return self._json(settings.save_instruction(unquote(m[1]), body))
                    if path == "/api/settings/folder":
                        return self._json(pick_folder())
                    if path == "/api/whisper-models/remove":
                        return self._json(remove_model(ws, body))
                    if path == "/api/ai-provider":
                        return self._json(save_provider(body))
                    if path == "/api/formats":
                        return self._json(ws.create_format(body))
                    if path == "/api/projects":
                        return self._json(ws.create(str(body.get("title") or ""), str(body.get("format") or ""), str(body.get("date") or "")))
                    if m := re.fullmatch(r"/api/projects/([^/]+)/cancel", path):
                        return self._json(_cancel(ws._jobs.get(unquote(m[1])), body))
                    if m := re.fullmatch(r"/api/projects/([^/]+)/(audio|prepare|export)", path):
                        name = unquote(m[1])
                        return self._json(ws.add_uploads(name) if m[2] == "audio" else ws.prepare(name)
                                          if m[2] == "prepare" else ws.export(name, bool(body.get("speed")), _target(body)))
                    m = re.fullmatch(r"/p/([^/]+)(/.*)", path)
                    if not m:
                        return self._json(i18n.error_body(i18n.Missing("err.not_found")), 404)
                    editor, path = ws.editor(unquote(m[1])), m[2]
                self.path = path
                if self.path == "/api/job/cancel":
                    return self._json(_cancel(editor.job, body))
                if self.path == "/api/split/preview":
                    return self._json(editor.split_preview(**_split_args(body)))
                if self.path == "/api/split":
                    return self._json(editor.split(version=body.get("version", ""), **_split_args(body)))
                if self.path == "/api/render":
                    return self._json(editor.render(str(body.get("version", "")), bool(body.get("speed")), _target(body)))
                if self.path == "/api/fix":
                    return self._json(editor.fix(str(body.get("name", ""))))
                if self.path == "/api/check":
                    return self._json(editor.check(body.get("name") or None))
                if self.path == "/api/order":
                    return self._json(editor.check_order(text=_load_text(body, editor.sources) if "text" in body else None))
                if self.path == "/api/prepare":
                    vocab = body.get("vocabulary")
                    return self._json(editor.prepare(str(body.get("version", "")), bool(body.get("rebuild")),
                                                     bool(body.get("resetEdit")), None if vocab is None else str(vocab)))
                if self.path == "/api/names":
                    return self._json(editor.suggest_names(text=_load_text(body, editor.sources) if "text" in body else None))
                if self.path == "/api/topics":
                    n = body.get("pieces")
                    return self._json(editor.topics(str(body.get("clip", "")), None if n is None else int(n), _load_text(body, editor.sources)))
                if self.path == "/api/proposals/forget":
                    editor.episode.forget_retakes() if editor.episode else None
                    return self._json({"ok": True})
                if self.path == "/api/vocabulary":
                    return self._json(editor.add_vocabulary(body.get("names")))
                sel = _load(body, editor.sources)
                if self.path == "/api/fit-cuts":
                    return self._json(editor.fit_cuts(sel))
                if self.path == "/api/episode-text":
                    return self._json(editor.episode_text(sel))
                if self.path == "/api/retakes":
                    return self._json(editor.retakes(sel))
                if self.path == "/api/fillers":
                    return self._json(editor.find_fillers(sel))
                if self.path == "/api/review":
                    return self._json(editor.review(sel))
                if self.path == "/api/preview":
                    return self._json(editor.preview(sel, bool(body.get("speed")), _target(body)))
                if self.path == "/api/save":
                    return self._json({"version": editor.save(sel, body.get("version", "")), "savedAt": editor.saved_at()})
                self._json(i18n.error_body(i18n.Missing("err.not_found")), 404)
            except (Conflict, Busy, StaleClip) as e:
                self._json(i18n.error_body(e), 409)
            except FeatureOff as e:
                self._json(i18n.error_body(e), 403)
            except (PrepareFailed, FileExistsError) as e:
                self._json(i18n.error_body(e), 500 if isinstance(e, PrepareFailed) else 409)
            except (ValueError, KeyError, TypeError) as e:   # a Coded one answers its own message, any other is wrapped
                self._json(i18n.error_body(e) if isinstance(e, i18n.Coded) else {"error": i18n.t("err.bad_request", detail=str(e))}, 400)
            except LookupError as e:   # after KeyError: an unknown clip, not a malformed body
                self._json(i18n.error_body(e), 404)
            except i18n.Failed as e:   # a coded failure no case above names (an unreachable Ollama...)
                self._json(i18n.error_body(e), 500)

        do_PUT = do_POST   # PUT /api/settings; do_POST refuses PUT on any other path

    return H


def save_provider(body: dict) -> dict:
    """Save the Settings page's AI provider form (see aiprovider.save): a key left empty keeps the saved one."""
    p = str(body.get("provider") or "")
    models = {p: body["model"]} if body.get("model") is not None else None
    keys = {p: body["key"]} if body.get("key") else None
    aiprovider.save(p, models, keys, body.get("baseUrl"))
    return aiprovider.status()


def provider_models(p: str) -> dict:
    """The models a cloud provider's API lists for its key; ValueError (a 400) with the reason when it cannot."""
    if p not in aiprovider.CLOUD:
        raise i18n.Invalid("err.not_cloud", value=repr(p))
    try:
        return {"models": aiprovider.models(p)}
    except aiprovider.Unavailable as e:
        raise i18n.Invalid("err.detail", detail=aiprovider.reason_text(str(e).removeprefix("llm: "))) from e


def running(editor: Editor | None, ws: Workspace | None) -> list[str]:
    """What a quit would cut short: each project with a job (render, AI, prepare...) and the local AI setup."""
    busy = [n for n, lock in ws._locks.items() if lock.locked()] if ws else []
    if editor is not None and editor._busy.locked():
        busy.append(editor.title)
    return busy + ([i18n.t("running.local_ai")] if localai.JOB["running"] else [])


def _under(path: Path, root: Path) -> bool:
    return path == root or root in path.parents


def themed(page: bytes, appearance: str | None = None, lang: str | None = None) -> bytes:
    """page with the chosen colour scheme and language in it before the first paint: data-theme on <html> for light or
    dark, and the theme-color meta of the scheme in use (both, by media query, for System, which the CSS follows
    itself); then the catalogue of the language in use (i18n.inject), and a data-shell="window" marker when the app
    window has attached to the notices bus."""
    appearance = appearance or settings.appearance()
    if appearance in THEME_COLORS:
        attr, metas = f' data-theme="{appearance}"', f'<meta name="theme-color" content="{THEME_COLORS[appearance]}">'
    else:
        attr = ""
        metas = "".join(f'<meta name="theme-color" content="{c}" media="(prefers-color-scheme: {n})">'
                        for n, c in THEME_COLORS.items())
    if notices.BUS.attached:
        attr += ' data-shell="window"'
    page = (page.replace(b'<html lang="pt-BR">', f'<html lang="pt-BR"{attr}>'.encode(), 1)
            .replace(b'<meta charset="utf-8">', b'<meta charset="utf-8">\n' + metas.encode(), 1))
    return i18n.inject(page, lang)


def settings_status(ws: Workspace) -> dict:
    """The Settings page's app-wide settings: the saved ones, and the episodes folder in use."""
    saved = settings.load()
    return {"saved": saved, "episodes": str(ws.root), "episodesShown": portal.host_path(str(ws.root)),
            "episodesDefault": str(settings.default_episodes()), "episodesFixed": ws.fixed,
            "episodesFixedText": None if not ws.fixed else i18n.t("settings.set_by_cli") if ws.fixed == settings.COMMAND_LINE
            else i18n.t("settings.set_by", name=ws.fixed),
            "aiFeatures": {k: i18n.t(f"ai_feature.{k}") for k in settings.AI_FEATURES},
            "aiPrompts": {k: {"text": r["instruction"], "default": r["default"], "revision": r["revision"],
                              "answer": prompts.ANSWER[k]}
                          for k in settings.AI_FEATURES if (r := settings.instruction_record(k, saved))},
            "transcription": {"model": (d := config.defaults())["transcription"]["model"], "language": d["language"]},
            "window": notices.BUS.attached, "picker": portal.available(), "flatpak": bool(os.environ.get("FLATPAK_ID"))}


def save_settings(ws: Workspace, body: dict) -> dict:
    """PUT /api/settings: check the change, move the workspace when the episodes folder changes, then save it."""
    if private := [k for k in settings.PRIVATE if isinstance(body, dict) and k in body]:
        raise i18n.Invalid("err.private_setting", setting=private[0])
    change = settings.check(body)
    turning_off = change.get("ai_on") is False and settings.ai_enabled()
    if turning_off and running(None, ws):
        raise i18n.Invalid("err.job_turn_off")
    if "episodes" in change:
        ws.move(Path(change["episodes"]) if change["episodes"] else settings.default_episodes())
    settings.save(change)
    if turning_off:
        localai.stop()   # this save turned the AI off: the app's own ollama serve stops (another Ollama is left alone)
    return settings_status(ws)


def remove_model(ws: Workspace, body: dict) -> dict:
    """POST /api/whisper-models/remove: delete a downloaded Whisper model. ValueError (a 400) for an unknown name or
    while a job runs, which might be using it."""
    if running(None, ws):
        raise i18n.Invalid("err.job_remove_model")
    try:
        freed = whispermodels.remove(str(body.get("name") or ""))
    except OSError as e:
        raise i18n.Invalid("err.cannot_remove_model", detail=str(e)) from None
    return {"freed": freed, **whispermodels.status()}


def pick_folder() -> dict:
    """POST /api/settings/folder: the folder the user picks in the portal's chooser; path null when cancelled."""
    try:
        return {"path": portal.pick_folder()}
    except portal.Unavailable as e:
        raise i18n.Invalid("err.no_folder_chooser", detail=i18n.message(e)) from None


def server(editor: Editor | None = None, port: int = 8765, ws: Workspace | None = None) -> ThreadingHTTPServer:
    """Bound to localhost only: the page can rewrite edit.md. port=0 picks a free one."""
    return ThreadingHTTPServer(("127.0.0.1", port), _handler(editor, ws))
