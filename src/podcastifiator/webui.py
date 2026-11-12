"""`podcastifiator edit`: pick cuts in a web page instead of a text editor.

The page shows edit.md as a document: strike words by clicking or dragging across them, drop whole
clips, drag clips into a new order, listen to any clip as edited. Saving writes edit.md (struck words
come out as ~~text~~, dropped clips lose their section), keeping the previous file as edit.md.bak.
A drawer lists every render in out/ to play, each with the cut list it was made from, which the page can
load back in as unsaved changes.

    Editor   the episode's edit.md as a Selection: preview it, save it (refuses if edit.md changed meanwhile)
    server() a local HTTP server for webui.html, the JSON API and the clips' enhanced audio
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

from . import audio, autoorder, editdoc
from .episode import cut_list, renders
from .config import EditSettings
from .cutlist import Source, plan
from .editdoc import Selection

PAGE = Path(__file__).with_name("webui.html")
OUT_TYPES = {".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".wav": "audio/wav", ".md": "text/plain; charset=utf-8"}


class Conflict(RuntimeError):
    pass


def _version(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


@dataclass
class Editor:
    edit_md: Path
    title: str
    speakers: dict[str, str]            # clip id -> speaker
    sources: dict[str, Source]          # clip id -> enhanced audio + transcript
    edit: EditSettings
    intro: Source | None = None
    outro: Source | None = None
    max_duration: float | None = None
    out_dir: Path | None = None         # where render writes; listed in the page
    auto: autoorder.AutoOrder | None = None   # how the clips were ordered; None -> no Sorting selector
    _lengths: dict = field(default_factory=dict, repr=False)   # (name, mtime) -> seconds, so ffprobe runs once per file

    @classmethod
    def open(cls, ep) -> "Editor":
        """Raises StaleClip if a clip needs `prepare` first."""
        clips, intro, outro = ep.sources()
        return cls(ep.edit_md, ep.title, {cid: spk for cid, (spk, _) in clips.items()},
                   {cid: s for cid, (_, s) in clips.items()}, ep.fmt.edit,
                   intro, outro, ep.fmt.max_duration, ep.out, ep.auto_order)

    def _text(self) -> str:
        return self.edit_md.read_text() if self.edit_md.exists() else ""

    def _words(self) -> dict:
        return {cid: s.words for cid, s in self.sources.items()}

    def sorting(self) -> dict | None:
        """The Sorting selector: one option per method, greyed (order None) with a reason when it has no usable order."""
        if self.auto is None:
            return None
        ids = sorted(self.sources)
        options = []
        for m in autoorder.ORDER_METHODS:
            order = self.auto.orders.get(m)
            reason = self.auto.unavailable.get(m)
            if order is not None and sorted(order) != ids:
                order, reason = None, "clips changed since this order was made"
            if order is None and reason is None:
                continue
            options.append({"method": m, "label": autoorder.METHOD_LABELS[m], "order": order,
                            "reason": None if order else reason})
        return {"options": options}

    def provenance(self) -> dict:
        """Clip id -> how it got its place, for the badges."""
        if self.auto is None:
            return {}
        return {cid: {"method": p.method, "guess": p.guess, "original": p.original, "clue": p.clue, "text": p.describe()}
                for cid, p in self.auto.by_id().items() if cid in self.sources}

    def state(self) -> dict:
        """Everything the page starts from: clips with their words, the current selection, a version to save against."""
        text = self._text()
        if text:
            sel = editdoc.selection(text, self._words())
            edits, _ = editdoc.read(text, self._words())
            respelled = [e.clip_id for e in edits if e.respelled]
        else:
            sel, respelled = Selection(list(self.sources), set(), {cid: set() for cid in self.sources}), []
        return {
            "title": self.title, "maxDuration": self.max_duration, "version": _version(text),
            "respelled": respelled, "renders": self.renders(), "sorting": self.sorting(),
            "provenance": self.provenance(), **_dump(sel),
            "clips": {cid: {"speaker": self.speakers[cid], "duration": s.duration,
                            "words": [{"s": w.start, "e": w.end, "t": w.text.strip(), "line": w.line} for w in s.words]}
                      for cid, s in self.sources.items()},
        }

    def preview(self, sel: Selection) -> dict:
        """The edit.md this selection writes, and what `render` would make of it."""
        prov = {cid: v["text"] for cid, v in self.provenance().items()} or None
        text = editdoc.write_selection(self.title, sel, {cid: (self.speakers[cid], s.words) for cid, s in self.sources.items()},
                                       provenance=prov)
        cut = plan(text, self.sources, self.edit, intro=self.intro, outro=self.outro, max_duration=self.max_duration)
        by_path = {s.path: cid for cid, s in self.sources.items()}
        per_clip = {cid: 0.0 for cid in self.sources}
        for p in cut.pieces:
            if p.source in by_path:
                per_clip[by_path[p.source]] += p.duration
        return {"text": text, "duration": cut.duration, "notes": list(cut.notes), "perClip": per_clip}

    def save(self, sel: Selection, version: str) -> str:
        """Write edit.md, backing up the old one. Raises Conflict if edit.md changed since `version`."""
        old = self._text()
        if _version(old) != version:
            raise Conflict("edit.md changed on disk since the page loaded it; reload the page")
        text = self.preview(sel)["text"]
        if old:
            self.edit_md.with_name("edit.md.bak").write_text(old)
        self.edit_md.write_text(text)
        return _version(text)


    def renders(self) -> list[dict]:
        """Every rendered file in out_dir, newest first."""
        found = renders(self.out_dir) if self.out_dir else []
        return [{"name": f.name, "size": st.st_size, "mtime": st.st_mtime, "duration": self._length(f, st.st_mtime),
                 "cutList": cut_list(f).name if cut_list(f).exists() else None}
                for f in found for st in [f.stat()]]

    def _length(self, f: Path, mtime: float) -> float | None:
        key = (f.name, mtime)
        if key not in self._lengths:
            try:
                self._lengths[key] = audio.duration(f)
            except (subprocess.CalledProcessError, KeyError, ValueError):   # half-written or not audio
                return None
        return self._lengths[key]

    def cuts_of(self, name: str) -> dict:
        """The selection a render was made from, to load into the page. Raises LookupError if `name` is not a
        render with a cut list, ValueError if that cut list no longer fits the clips."""
        f = next((f for f in renders(self.out_dir) if f.name == name) if self.out_dir else (), None)
        if not f or not cut_list(f).exists():
            raise LookupError(f"{name} is not a render with a cut list")
        text = cut_list(f).read_text()
        try:
            sel = editdoc.selection(text, self._words())
        except ValueError as e:
            raise ValueError(f"{cut_list(f).name} no longer fits this episode's clips: {e}") from None
        edits, notes = editdoc.read(text, self._words())
        notes = [n.replace("edit.md", cut_list(f).name) for n in notes if "added after" not in n]
        if m := editdoc.STAMPS_RE.search(text):   # clips prepared after this render
            stamped = {kv.split("=", 1)[0] for kv in m[1].split()}
            notes += [f"clip {cid} is newer than {name}, so it loads as dropped" for cid in self.sources if cid not in stamped]
        return {**_dump(sel), "notes": notes, "respelled": [e.clip_id for e in edits if e.respelled]}

    def output_file(self, name: str) -> Path | None:
        """A file the page may fetch from out_dir: a listed render or its cut list, nothing else."""
        for f in renders(self.out_dir) if self.out_dir else []:
            for g in (f, cut_list(f)):
                if g.name == name and g.exists():
                    return g
        return None


def _dump(sel: Selection) -> dict:
    return {"order": sel.order, "dropped": sorted(sel.dropped), "cut": {k: sorted(v) for k, v in sel.cut.items()}}


def _load(body: dict, clips) -> Selection:
    order = [c for c in body["order"] if c in clips]
    if sorted(order) != sorted(clips):
        raise ValueError("order must list every clip once")
    return Selection(order, set(body["dropped"]) & set(clips),
                     {cid: {int(i) for i in body["cut"].get(cid, [])} for cid in clips})


def _handler(editor: Editor):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code: int, body: bytes, ctype: str, headers=()):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            for h in headers:
                self.send_header(*h)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code=200):
            self._send(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json")

        def _foreign(self) -> bool:
            """A request naming another host: a web page that DNS-rebound its own name to 127.0.0.1."""
            port = self.server.server_address[1]
            if self.headers.get("Host") in (f"localhost:{port}", f"127.0.0.1:{port}"):
                return False
            self._send(403, b"forbidden", "text/plain")
            return True

        def do_GET(self):
            if self._foreign():
                return
            path = self.path.split("?")[0]
            if path == "/":
                return self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            if path == "/api/state":
                return self._json(editor.state())
            if path == "/api/renders":
                return self._json(editor.renders())
            if path.startswith("/audio/") and (src := editor.sources.get(path[len("/audio/"):])):
                return self._file(src.path, "audio/wav")
            if path.startswith("/api/cuts/"):
                try:
                    return self._json(editor.cuts_of(unquote(path[len("/api/cuts/"):])))
                except LookupError as e:
                    return self._json({"error": str(e)}, 404)
                except ValueError as e:
                    return self._json({"error": str(e)}, 400)
            if path.startswith("/out/") and (f := editor.output_file(unquote(path[len("/out/"):]))):
                return self._file(f, OUT_TYPES.get(f.suffix, "application/octet-stream"))
            self._send(404, b"not found", "text/plain")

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
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or "{}")
                sel = _load(body, editor.sources)
                if self.path == "/api/preview":
                    return self._json(editor.preview(sel))
                if self.path == "/api/save":
                    return self._json({"version": editor.save(sel, body.get("version", ""))})
                self._json({"error": "not found"}, 404)
            except Conflict as e:
                self._json({"error": str(e)}, 409)
            except (ValueError, KeyError, TypeError) as e:
                self._json({"error": f"bad request: {e}"}, 400)

    return H


def server(editor: Editor, port: int = 8765) -> ThreadingHTTPServer:
    """Bound to localhost only: the page can rewrite edit.md. port=0 picks a free one."""
    return ThreadingHTTPServer(("127.0.0.1", port), _handler(editor))
