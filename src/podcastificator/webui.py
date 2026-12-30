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

import hashlib
import json
import contextvars
import os
import re
import shutil
import subprocess
import threading
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote

import yaml

from . import (aiassist, aiprovider, audio, autocut, autoorder, config, contentorder, editdoc, i18n, localai, notices,
               portal, prompts, settings, split, tinymodels, waveform, whispermodels)
from .clips import AUDIO_EXT, clip_key
from .episode import Episode, cut_list, read_score, renders
from .config import EditSettings, Format, load_format
from .cutlist import Source, plan, word_times
from .editdoc import Selection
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
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")   # a project folder or format name: no path, no dotfile
UPLOADS = ".upload"
# Format settings the home page's New project form sets, as "section.key": type. The rest come from the base format.
FORMAT_FIELDS = {"language": str, "vocabulary": str, "max_duration": float, "transcription.model": str, "edit.gap": float, "edit.max_pause": float,
                 "edit.pad": float, "edit.max_speedup": float, "output.format": str, "output.bitrate": str,
                 "output.loudness": float}
OUT_TYPES = {".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".wav": "audio/wav", ".md": "text/plain; charset=utf-8"}


class NotAList(i18n.Coded, TypeError):
    """A request field of the wrong type (a 400)."""


class Conflict(i18n.Failed):
    """edit.md changed on disk since the page loaded it (a 409)."""


class PrepareFailed(i18n.Failed):
    """The split was written to raw/ but preparing the pieces failed."""


class FeatureOff(i18n.Failed):
    """An AI feature (or the whole AI) is switched off in Settings: a 403 with the reason."""


class Busy(i18n.Failed):
    """A render, check, prepare or split is already running."""


@dataclass
class Job:
    id: int
    kind: str                           # render | check | prepare | retakes | fitcuts
    log: list[str] = field(default_factory=list)
    result: dict | None = None
    error: str | None = None
    done: bool = False

    def dump(self) -> dict:
        return {"id": self.id, "kind": self.kind, "log": self.log[-200:], "result": self.result,
                "error": self.error, "done": self.done}


def _episode_models(ep: Episode) -> dict:
    def label(model):
        return i18n.t("episode.tinyasr") if model == "tinyasr" else f"Whisper {model}"

    choices = {"": i18n.t("episode.default_model", model=label(ep.fmt.transcription.model))}
    choices.update({name: label(name) for name in whispermodels.MODELS})
    if tinymodels.catalog():
        try:
            tinymodels.resolve(ep.fmt.language)
        except i18n.Invalid:
            pass
        else:
            choices["tinyasr"] = label("tinyasr")
    selected = ep.meta.get("transcription_model", "")
    if selected == "tinyasr" and selected not in choices:
        choices[selected] = i18n.t("err.tinyasr_unavailable") if not tinymodels.catalog() else i18n.t("err.tinyasr")
    return {"selected": selected, "choices": choices}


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
    episode: object | None = None       # the Episode, for splitting; None -> no splits
    transcriber: object | None = None   # for preparing split pieces; None -> the format's Whisper
    _lengths: dict = field(default_factory=dict, repr=False)   # (name, mtime) -> seconds, so ffprobe runs once per file
    _pauses: dict = field(default_factory=dict, repr=False)    # (path, mtime) -> pauses, decoded once per file
    _timelines: dict = field(default_factory=dict, repr=False)  # (render name, mtime) -> its word times (auto fix decodes)
    job: Job | None = None              # the latest render, check or prepare, running or finished
    on_done: object | None = None       # called with the Job when it ends (the Workspace notifies through it)
    outdated: bool = False              # some clip is read from an older prepare (Episode.allow_stale)
    _busy: threading.Lock = field(default_factory=threading.Lock, repr=False)   # held by a split or a job

    @classmethod
    def open(cls, ep, transcriber=None) -> "Editor":
        """Raises StaleClip if a clip needs `prepare` first."""
        ed = cls(ep.edit_md, ep.title, {}, {}, ep.fmt.edit, max_duration=ep.fmt.max_duration, out_dir=ep.out,
                 episode=ep, transcriber=transcriber)
        ed._reload()
        return ed

    def _reload(self) -> None:
        ep = self.episode
        clips, self.intro, self.outro = ep.sources(self.transcriber)
        self.speakers = {cid: spk for cid, (spk, _) in clips.items()}
        self.sources = {cid: s for cid, (_, s) in clips.items()}
        self.auto = ep.auto_order
        self.outdated = ep.outdated(self.transcriber)

    def _said(self, sel: Selection, cid: str) -> list:
        """The clip's words as the page shows them, corrections in: what the AI features read."""
        return editdoc.corrected(self.sources[cid].words, sel.text.get(cid))

    def _text(self) -> str:
        return self.edit_md.read_text() if self.edit_md.exists() else ""

    def _words(self) -> dict:
        return {cid: s.words for cid, s in self.sources.items()}

    def sorting(self) -> dict | None:
        """The Sorting selector: one option per method, greyed (order None) with a reason when it has no usable order."""
        ids = sorted(self.sources)
        if self.auto is None or not self.auto.placements:   # clips arrived numbered: their numbering, a content
            num = sorted(ids, key=clip_key)                    # guess, and the local model's check if prepare ran it
            items = [contentorder.Item(c, self.speakers[c], " ".join(w.text.strip() for w in self.sources[c].words))
                     for c in num]
            host = next(iter(self.episode.fmt.speakers), None) if self.episode else None
            orders = {"received": num, "heuristic": contentorder.heuristic(items, set(num), host=host),
                      **(self.auto.orders if self.auto else {})}
            unavailable = {}
        else:
            orders, unavailable = self.auto.orders, self.auto.unavailable
        if not settings.ai_enabled("order"):   # switched off: the model's order and its reason are hidden too
            orders = {m: o for m, o in orders.items() if m != "llm"}
            unavailable = {m: r for m, r in unavailable.items() if m != "llm"}
        options = []
        for m in autoorder.ORDER_METHODS:
            order = orders.get(m)
            reason = unavailable.get(m)
            if order is not None and sorted(order) != ids:
                order, reason = None, i18n.t("status.order_stale")
            if order is None and reason is None:
                continue
            options.append({"method": m, "label": i18n.t(f"sorting.method.{m}"), "order": order,
                            "reason": None if order else aiprovider.reason_text(reason)})
        return {"options": options}

    @staticmethod
    def _describe(p) -> str:
        """Placement.describe() (English, as in edit.md) in the language in use."""
        method = i18n.t("sort.method." + p.method)
        key = "sort.placed" + ("_guess" if p.guess else "") + ("_clue" if p.clue else "")
        return i18n.t(key, method=method, original=p.original, clue=p.clue or "")

    def provenance(self) -> dict:
        """Clip id -> how it got its place, for the badges."""
        if self.auto is None:
            return {}
        return {cid: {"method": p.method, "guess": p.guess, "original": p.original, "clue": p.clue, "text": self._describe(p)}
                for cid, p in self.auto.by_id().items() if cid in self.sources}

    def _selection(self, text: str) -> Selection:
        if text:
            return editdoc.selection(text, self._words())
        return Selection(list(self.sources), set(), {cid: set() for cid in self.sources})

    def saved_at(self) -> float | None:
        """When edit.md was last written, to tell a render older than the edit."""
        return self.edit_md.stat().st_mtime if self.edit_md.exists() else None

    def state(self) -> dict:
        """Everything the page starts from: clips with their words, the current selection, a version to save against."""
        text = self._text()
        sel = self._selection(text)
        notes = editdoc.read(text, self._words())[1] if text else []
        return {
            "retranscribed": [n.values["cid"] for n in notes if n.key == "note.transcript_changed"],   # until a save
            "title": self.title, "maxDuration": self.max_duration, "maxSpeedup": self.edit.max_speedup, "gap": self.edit.gap,
            "version": _version(text), "savedAt": self.saved_at(), "outdated": self.outdated,
            "canSplit": self.episode is not None, "canRun": self.episode is not None,
            "aiUnavailable": aiprovider.reason_text(reason := contentorder.llm_unavailable() if self.episode else None),
            "aiStartable": localai.startable(reason),
            "aiFeatures": {f: settings.ai_enabled(f) for f in settings.AI_FEATURES},
            "models": _episode_models(self.episode) if self.episode else None,
            "vocabulary": (self.episode.meta.get("vocabulary") or "") if self.episode else "",
            "fillers": list(self.episode.fmt.check.fillers) if self.episode else [],
            "job": self.job.dump() if self.job else None,
            "proposals": self.episode.kept_retakes(
                {cid: w for cid, w in self._words().items() if cid not in sel.dropped}, sel.cut) if self.episode else [],
            "episodeText": f.read_text() if self.episode and (f := self.episode.notes_file).exists() else None,
            "renders": self.renders(), "sorting": self.sorting(),
            "provenance": self.provenance(), **_dump(sel),
            "clips": {cid: {"speaker": self.speakers[cid], "duration": s.duration,
                            "words": [{"s": w.start, "e": w.end, "t": w.text.strip(), "line": w.line} for w in s.words]}
                      for cid, s in self.sources.items()},
        }

    def preview(self, sel: Selection, speed: bool = False, target: float | None = None) -> dict:
        """The edit.md this selection writes, and what `render` would make of it, with clips sped up to fit `target`
        seconds (default max_duration) when `speed`. natural is the length before any speed-up, which tells the page when to offer it; speeds holds
        each sped-up clip's speed."""
        prov = {cid: v["text"] for cid, v in self.provenance().items()} or None
        text = editdoc.write_selection(self.title, sel, {cid: (self.speakers[cid], s.words) for cid, s in self.sources.items()},
                                       provenance=prov)
        cut = plan(text, self.sources, self.edit, intro=self.intro, outro=self.outro, max_duration=self.max_duration,
                   max_speedup=self.edit.max_speedup if speed else 1.0, target=target if speed else None)
        by_path = {s.path: cid for cid, s in self.sources.items()}
        per_clip, speeds = {cid: 0.0 for cid in self.sources}, {}
        for p in cut.pieces:
            if p.source in by_path:
                per_clip[by_path[p.source]] += p.duration
                if p.speed > 1:
                    speeds[by_path[p.source]] = p.speed
        natural = sum(p.length for p in cut.pieces) + cut.gap * max(0, len(cut.pieces) - 1)
        return {"text": text, "duration": cut.duration, "natural": natural, "notes": list(cut.notes),
                "perClip": per_clip, "speeds": speeds}

    def _current(self, version: str) -> str:
        """edit.md as it is now. Raises Conflict if it changed since `version`."""
        old = self._text()
        if _version(old) != version:
            raise Conflict("err.conflict_edit")
        return old

    def _write(self, old: str, text: str) -> str:
        """Write edit.md, keeping `old` as edit.md.bak. Returns the new version."""
        if old:
            self.edit_md.with_name("edit.md.bak").write_text(old)
        self.edit_md.write_text(text)
        return _version(text)

    def save(self, sel: Selection, version: str) -> str:
        """Write edit.md, backing up the old one. Raises Conflict if edit.md changed since `version`.
        Waits for a running split, which writes edit.md when it ends."""
        with self._busy:
            old = self._current(version)
            return self._write(old, self.preview(sel)["text"])

    def _split_plan(self, clip_id: str, pieces: int | None, at: list[float] | None, fill: bool | None):
        if self.episode is None:
            raise i18n.Invalid("err.no_episode.split")
        clips = self.episode.clips()[0]
        source = next((c for c in clips if c.id == clip_id), None)
        if source is None:
            raise i18n.Missing("err.no_clip", clip_id=clip_id)
        can_fill = bool(split.free_numbers(clips, source))
        fill = can_fill if fill is None else fill
        if pieces is None and at is None and not (fill and can_fill):
            pieces = 2   # the default with no gaps to count: one cut, at the longest pause
        key = (source.src, source.src.stat().st_mtime)
        if at is None and key not in self._pauses:
            self._pauses[key] = split.pauses(source.src)
        sp = split.plan(source, clips, audio.duration(source.src), [] if at is not None else self._pauses[key],
                        pieces=pieces, at=at, fill=fill)
        return sp, can_fill

    def split_preview(self, clip_id: str, pieces: int | None = None, at: list[float] | None = None,
                      fill: bool | None = None) -> dict:
        """Where a split would cut and what it would name the pieces, without writing anything."""
        sp, can_fill = self._split_plan(clip_id, pieces, at, fill)
        return {"clip": clip_id, "fill": sp.fills_gaps, "canFill": can_fill,
                "pieces": [{"id": p.clip_id, "name": sp.name(p), "start": p.start, "end": p.end} for p in sp.pieces]}

    def split(self, clip_id: str, version: str, pieces: int | None = None, at: list[float] | None = None,
              fill: bool | None = None, log=print) -> dict:
        """Split a clip (raw/ gets the pieces, the original moves to raw/original/), prepare the pieces, and write
        edit.md with the pieces in the clip's place: auto-cut suggestions for them, every other clip as it was.
        Raises Conflict if edit.md changed since `version` (the page must save first), PrepareFailed if the
        pieces were written but could not be prepared."""
        with self._busy:
            old = self._current(version)
            sel = self._selection(old)
            sp, _ = self._split_plan(clip_id, pieces, at, fill)
            said = {cid: v for cid, v in sel.text.items() if cid != clip_id}
            self.episode.split(sp)
            try:   # with the corrections: edit.md still names the clip that is gone, so prepare cannot read them there
                warnings = self.episode.prepare(log=log, transcriber=self.transcriber, text=said, retakes=False)
                self._reload()
            except Exception as e:
                raise PrepareFailed("err.split_prepare_failed", detail=i18n.message(e)) from e
            ids = [p.clip_id for p in sp.pieces]
            dropped = sel.dropped - {clip_id} | (set(ids) if clip_id in sel.dropped else set())
            cut = {cid: v for cid, v in sel.cut.items() if cid != clip_id}
            for cid in ids:
                cut[cid] = autocut.suggest(self.sources[cid].words, list(self.edit.autocut_phrases), self.edit.edge_window)
            text = self.preview(Selection(_place(sel.order, clip_id, ids, sp.fills_gaps), dropped, cut, said))["text"]
            return {"version": self._write(old, text), "pieces": ids,
                    "warnings": [w for w in warnings if not _edit_exists(w)]}

    def _start(self, kind: str, work, version: str | None = None) -> dict:
        """Run work(log) -> result in a thread as the one job. Raises Busy if a job or split is running,
        Conflict if `version` is given and edit.md changed since."""
        if self.episode is None:
            raise i18n.Invalid(f"err.no_episode.{kind}")
        if not self._busy.acquire(blocking=False):
            raise Busy(f"err.busy.{self.job.kind if self.job and not self.job.done else 'split'}")
        try:
            if version is not None:
                self._current(version)
        except BaseException:
            self._busy.release()
            raise
        job = self.job = Job((self.job.id + 1) if self.job else 1, kind)

        def run():
            try:
                job.result = work(job.log.append)
            except Exception as e:   # shown in the page; the server keeps running
                job.error = i18n.message(e) or type(e).__name__   # worded now, in the language of the request that started it
            finally:
                job.done = True
                self._busy.release()
                if self.on_done:
                    self.on_done(job)

        _thread(run)
        return job.dump()

    def render(self, version: str, speed: bool = False, target: float | None = None) -> dict:
        """Start rendering edit.md as saved into the next version in out/ (see Episode.render), clips sped up to
        fit `target` seconds (default max_duration) when `speed`. The page must save first: Conflict if edit.md changed since `version`."""
        def work(log):
            path, dur, notes, sc = self.episode.render(log=log, transcriber=self.transcriber, speed=speed, target=target)
            return {"name": path.name, "duration": dur, "notes": notes, "score": sc}
        return self._start("render", work, version)

    def fix(self, name: str) -> dict:
        """Start rendering the render `name`'s own cut list again, auto-fixed, into the next version in out/
        (see Episode.render). Raises LookupError if `name` is not a render with a cut list."""
        f = next((f for f in renders(self.out_dir) if f.name == name) if self.out_dir else (), None)
        if f is None or not cut_list(f).exists():
            raise i18n.Missing("err.not_render_cuts", name=name)

        def work(log):
            log(i18n.t("log.fixing", name=name))
            path, dur, notes, sc = self.episode.render(log=log, transcriber=self.transcriber, fix_of=f)
            return {"name": path.name, "from": name, "duration": dur, "notes": notes, "score": sc}
        return self._start("fix", work)

    def check(self, name: str | None = None) -> dict:
        """Start every quality check (see Episode.check) against the render `name`, default the newest.
        Raises LookupError if `name` is not a render."""
        f = None
        if name:
            f = next((f for f in renders(self.out_dir) if f.name == name) if self.out_dir else (), None)
            if f is None:
                raise i18n.Missing("err.not_render", name=name)

        def work(log):
            target = f or (next(iter(renders(self.out_dir)), None) if self.out_dir else None)
            log(i18n.t("log.checking_render", name=target.name) if target else i18n.t("log.checking"))
            notes, sc = self.episode.check(target, self.transcriber)
            return {"name": target.name if target else None, "notes": notes, "score": sc}
        return self._start("check", work)

    @staticmethod
    def _allowed(feature: str) -> None:
        if reason := settings.ai_refusal_error(feature):
            raise FeatureOff(reason.key, **reason.values)

    def _ai(self, kind, work, ask=None) -> dict:
        """Start work(log, ask) as the one job, on the provider chosen in Settings unless `ask` is given; the job
        fails with how to set it up when that provider is not available."""
        def run(log):
            if ask is None and (reason := localai.ensure(log)):
                raise i18n.Invalid("err.ai_unavailable", reason=aiprovider.reason_text(reason))
            return work(log, ask or contentorder.default_ask)
        return self._start(kind, run)

    def _per_clip(self, feature: str, sel: Selection, read, ask=None, key: str = "proposals") -> dict:
        """Start read(cid, words, keep, ask, instruction) over each kept clip, as the job of an AI feature. Proposals only:
        it never writes edit.md."""
        self._allowed(feature)

        def work(log, ask):
            own = self.episode.instruction(feature)

            def one(cid, words, keep):
                log(i18n.t("log.asking", cid=cid, model=contentorder.model_label()))
                return read(cid, words, keep, ask, own)
            clips = [(cid, words := self._said(sel, cid), set(range(len(words))) - sel.cut.get(cid, set()))
                     for cid in sel.order if cid not in sel.dropped]
            found, failed = aiassist.per_clip(clips, one)
            return {key: found, "notes": [i18n.t("note.not_checked", cid=cid, detail=aiprovider.reason_text(why)) for cid, why in failed]}
        return self._ai(feature, work, ask)

    def retakes(self, sel: Selection, ask=None) -> dict:
        """Start the search for retakes and production talk."""
        return self._per_clip("retakes", sel, lambda cid, words, keep, ask, own: [
            c.dump() for c in aiassist.retakes(cid, words, keep, ask, own)], ask)

    def find_fillers(self, sel: Selection, ask=None) -> dict:
        """Start the search for words that are fillers where they are, beyond the format's list (check.fillers)."""
        known = {editdoc.tok(f) for f in self.episode.fmt.check.fillers} if self.episode else set()
        return self._per_clip("fillers", sel, lambda cid, words, keep, ask, own: aiassist.fillers(
            cid, words, keep, ask, known, own), ask)

    def review(self, sel: Selection, ask=None) -> dict:
        """Start the search for misheard words; the vocabulary of the show and the episode says how names are spelled."""
        return self._per_clip("review", sel, lambda cid, words, keep, ask, own: aiassist.corrections(
            cid, words, keep, ask, self._vocabulary(), own), ask, key="corrections")

    def topics(self, clip_id: str, count: int | None = None, text: dict[str, dict[int, str]] | None = None, ask=None) -> dict:
        """Start the search for where a clip's subject changes, for the split dialog, in `count` pieces when given."""
        self._allowed("topics")
        if clip_id not in self.sources:
            raise i18n.Missing("err.no_clip", clip_id=clip_id)

        def work(log, ask):
            log(i18n.t("log.asking", cid=clip_id, model=contentorder.model_label()))
            try:
                cuts, labels = aiassist.topics(editdoc.corrected(self.sources[clip_id].words, (text or {}).get(clip_id)), ask,
                                               count, self.episode.instruction("topics"))
            except contentorder.Unavailable as e:
                raise i18n.Failed("err.topics", detail=aiprovider.reason_text(str(e))) from e
            return {"clip": clip_id, "cuts": cuts, "labels": labels, "notes": []}
        return self._ai("topics", work, ask)

    def _vocabulary(self) -> str:
        return ", ".join(v for v in (self.episode.fmt.vocabulary, self.episode.meta.get("vocabulary")) if v)

    def suggest_names(self, ask=None, text: dict[str, dict[int, str]] | None = None) -> dict:
        """Start the local model's search for proper names in the transcripts that the vocabulary lacks. Proposals only.
        text: the corrected words (default: the saved edit.md's)."""
        self._allowed("names")
        def work(log, ask):
            found, notes, gone = [], [], None
            said = self.episode.corrections(self._words()) if text is None else text
            for cid, src in self.sources.items():
                if gone:
                    notes.append(i18n.t("note.not_read", cid=cid, detail=gone))
                    continue
                log(i18n.t("log.asking", cid=cid, model=contentorder.model_label()))
                try:
                    said_text = " ".join(w.text.strip() for w in editdoc.corrected(src.words, said.get(cid)))
                    found += aiassist.names(said_text, ask, self.episode.instruction("names"))
                except contentorder.Unavailable as e:
                    why = aiprovider.reason_text(str(e))
                    notes.append(i18n.t("note.not_read", cid=cid, detail=why))
                    gone = why if isinstance(e, aiprovider.NoAnswer) else None
            return {"names": aiassist.new_names(found, self._vocabulary()), "notes": notes}
        return self._ai("names", work, ask)

    def add_vocabulary(self, names: list) -> dict:
        """Append the names not yet there to `vocabulary` in episode.yaml. Busy while a job runs (prepare writes it too)."""
        if not self.episode:
            raise i18n.Invalid("err.no_episode_open")
        if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
            raise NotAList("err.names_list")
        if not self._busy.acquire(blocking=False):
            raise Busy("err.busy_job")
        try:
            meta = self.episode.meta
            added = aiassist.new_names([n.replace(",", " ").strip() for n in names if n.strip()], self._vocabulary())
            if added:
                meta["vocabulary"] = ", ".join(v for v in ((meta.get("vocabulary") or "").strip(), *added) if v)
                self.episode.save_meta()
            return {"vocabulary": meta.get("vocabulary") or "", "added": added}
        finally:
            self._busy.release()

    @staticmethod
    def _part_log(log):
        """A long transcript is asked for in parts: say which one, since each can take minutes on a CPU."""
        return lambda n, total: log(i18n.t("log.asking_part", n=n, total=total))

    def fit_cuts(self, sel: Selection, ask=None) -> dict:
        """Start the local model's picks of whole sentences to cut so the edit fits max_duration. Proposals only."""
        self._allowed("fitcuts")
        if not self.max_duration:
            raise i18n.Invalid("err.no_max_duration")
        over = self.preview(sel)["duration"] - self.max_duration
        if over <= 0:
            raise i18n.Invalid("err.already_fits")

        def work(log, ask):
            log(i18n.t("log.asking_cuts", model=contentorder.model_label(), over=f"{over:.0f}"))
            clips = [(cid, self._said(sel, cid), set(range(len(self.sources[cid].words))) - sel.cut.get(cid, set()))
                     for cid in sel.order if cid not in sel.dropped]
            own = self.episode.instruction("fitcuts")
            cuts, saved, failed = aiassist.fit_cuts(clips, over, ask, contentorder.prompt_limit(own), self._part_log(log), own)
            notes = [i18n.t("note.part_failed", n=n, total=total, detail=aiprovider.reason_text(why)) for n, total, why in failed]
            notes += [i18n.t("note.fit_saves", saved=f"{saved:.0f}", over=f"{over:.0f}")] if saved < over else []
            return {"proposals": [c.dump() for c in cuts], "notes": notes, "over": over}
        return self._ai("fitcuts", work, ask)

    def episode_text(self, sel: Selection, ask=None) -> dict:
        """Start the local model's title, description and topics from the kept text; written to out/<name>-notes.md."""
        self._allowed("eptext")
        text = aiassist.kept_text([(self.speakers[c], self._said(sel, c),
                                    set(range(len(self.sources[c].words))) - sel.cut.get(c, set()))
                                   for c in sel.order if c not in sel.dropped])
        if not text:
            raise i18n.Invalid("err.nothing_kept")

        def work(log, ask):
            log(i18n.t("log.asking_text", model=contentorder.model_label()))
            own = self.episode.instruction("eptext")
            md = aiassist.episode_text(self.title, text, ask, contentorder.prompt_limit(own), self._part_log(log), own)
            f = self.episode.notes_file
            f.parent.mkdir(exist_ok=True)
            if f.exists():
                f.with_name(f.name + ".bak").write_text(f.read_text())   # hand edits survive one regeneration
            f.write_text(md)
            return {"name": f.name, "text": md}
        return self._ai("eptext", work, ask)

    def check_order(self, ask=None, text: dict[str, dict[int, str]] | None = None) -> dict:
        """Start the local model's order check (see Episode.check_order): notes when it disagrees with the
        numbering, and the Sorting options with its order added. Fails when the local AI is not set up."""
        self._allowed("order")
        ep = self.episode

        def work(log):
            if ask is None and (reason := localai.ensure(log)):
                raise i18n.Invalid("err.ai_unavailable", reason=aiprovider.reason_text(reason))
            log(i18n.t("log.asking_order", model=contentorder.model_label()))
            store = ep.prepared(self.transcriber)
            notes = ep.check_order([store.get(c, build=False) for c in ep.clips()[0]], ask, text)
            self.auto = ep.auto_order
            return {"notes": notes, "sorting": self.sorting()}
        return self._start("order", work)

    def prepare(self, version: str, rebuild: bool = False, reset_edit: bool = False,
                vocabulary: str | None = None, model: str | None = None) -> dict:
        """Start `prepare`: store the episode's vocabulary when given, bring every clip up to date (all of them
        when `rebuild`), write a fresh edit.md when `reset_edit` (the old one kept as edit.md.bak), then reload
        the clips. Conflict if edit.md changed since `version`."""
        ep = self.episode

        def work(log):
            ep.set_model(model)
            if vocabulary is not None and vocabulary.strip() != (ep.meta.get("vocabulary") or ""):
                ep.meta["vocabulary"] = vocabulary.strip()
                ep.save_meta()
                log(i18n.t("log.vocabulary_saved"))
            old = self._text()
            warnings = ep.prepare(log=log, rebuild=rebuild, reset_edit=reset_edit, transcriber=self.transcriber)
            if reset_edit and old:
                self.edit_md.with_name("edit.md.bak").write_text(old)
            self._reload()
            return {"warnings": [w for w in warnings if not _edit_exists(w)],
                    "version": _version(self._text())}
        return self._start("prepare", work, version)

    def renders(self) -> list[dict]:
        """Every rendered file in out_dir, newest first, with the score render or check kept beside it."""
        found = renders(self.out_dir) if self.out_dir else []
        return [{"name": f.name, "size": st.st_size, "mtime": st.st_mtime, "duration": self._length(f, st.st_mtime),
                 "cutList": cut_list(f).name if cut_list(f).exists() else None, "score": read_score(f)}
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
        f = self._render(name)
        text = cut_list(f).read_text()
        try:
            sel = editdoc.selection(text, self._words())
        except ValueError as e:
            raise i18n.Invalid("err.cut_list_stale", name=cut_list(f).name, detail=i18n.message(e)) from None
        _, notes = editdoc.read(text, self._words())
        notes = [n.with_values(doc=cut_list(f).name) for n in notes if n.key != "note.clip_not_in_doc"]
        if m := editdoc.STAMPS_RE.search(text):   # clips prepared after this render
            stamped = {kv.split("=", 1)[0] for kv in m[1].split()}
            notes += [i18n.Note("note.clip_newer", cid=cid, name=name) for cid in self.sources if cid not in stamped]
        return {**_dump(sel), "notes": notes}

    def _render(self, name: str) -> Path:
        """Render `name` in out/. Raises LookupError unless it is one with a cut list."""
        f = next((f for f in renders(self.out_dir) if f.name == name) if self.out_dir else (), None)
        if not f or not cut_list(f).exists():
            raise i18n.Missing("err.not_render_cuts", name=name)
        return f

    def timeline(self, name: str) -> list:
        """[start, end, clip id, word index] of each word render `name` plays, in its seconds, for the page to follow
        it in the transcript. The cut is rebuilt as render played it (Episode.played). Raises LookupError as _render,
        ValueError if its cut list no longer fits the clips."""
        f = self._render(name)
        if self.episode is None:
            raise i18n.Missing("err.no_episode_rebuild")
        key = (name, f.stat().st_mtime)
        if key not in self._timelines:
            kept = read_score(f) or {}
            cut = self.episode.played(cut_list(f).read_text(), kept.get("fixed", False), kept.get("max_speedup", 1.0),
                                      self.transcriber, kept.get("target"))
            self._timelines[key] = [[round(a, 3), round(b, 3), cid, i] for a, b, cid, i in word_times(cut, self.sources)]
        return self._timelines[key]

    def output_file(self, name: str) -> Path | None:
        return output_file(self.out_dir, name) if self.out_dir else None

    def waveform(self, name: str) -> dict:
        """The waveform and long silences of render `name` (see waveform.peaks). Raises LookupError if it is not a
        render, ValueError if ffmpeg cannot read it."""
        f = next((f for f in renders(self.out_dir) if f.name == name) if self.out_dir else (), None)
        if not f:
            raise i18n.Missing("err.not_render", name=name)
        try:
            return waveform.peaks(f)
        except (RuntimeError, OSError) as e:
            raise i18n.Invalid("err.cannot_read", name=name, detail=str(e)) from None


def output_file(out_dir: Path, name: str) -> Path | None:
    """A file a page may fetch from out_dir: a listed render or its cut list, nothing else."""
    for f in renders(out_dir):
        for g in (f, cut_list(f)):
            if g.name == name and g.exists():
                return g
    return None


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
        """Raises LookupError unless `name` is a project folder in root. Its stale clips read as their last prepare,
        so a changed format does not lock the editor until the next prepare."""
        try:
            root = _inside(self.root, name)
        except LookupError:
            root = None
        if not root or not (root / "episode.yaml").is_file():
            raise i18n.Missing("err.no_project", value=repr(name))
        ep = Episode.open(root)
        ep.allow_stale = True
        return ep

    def _ended(self, name: str, job: Job, editor: bool = False) -> None:
        """Tell the app window a job ended (see notices); never lets that fail the job."""
        try:
            notices.BUS.publish(job.kind, name, job.result, job.error, editor)
        except Exception:   # a notice is a courtesy
            pass

    def _lock(self, name: str) -> threading.Lock:
        return self._locks.setdefault(name, threading.Lock())

    def editor(self, name: str) -> Editor:
        """The project's Editor. Raises StaleClip while it needs prepare."""
        if name not in self._editors:
            ed = Editor.open(self.episode(name), self.transcriber)
            ed._busy = self._lock(name)
            ed.on_done = lambda job: self._ended(name, job, editor=True)
            self._editors.setdefault(name, ed)
        return self._editors[name]

    def projects(self) -> dict:
        dirs = [d for d in self.root.iterdir() if (d / "episode.yaml").is_file()] if self.root.is_dir() else []
        dirs.sort(key=lambda d: (d / "episode.yaml").stat().st_mtime, reverse=True)
        fmts, app = [load_format(f) for f in sorted(config.formats_dir().glob("*.yaml"))], config.defaults()
        return {"tinyasr": tinymodels.catalog(), "formats": [{"name": f.path.stem, "label": f.name, "settings": _prefill(f, app)} for f in fmts],
                "defaults": _settings(config._build(config.formats_dir() / "defaults.yaml", app)),
                "projects": [self.summary(d.name) for d in dirs]}

    def summary(self, name: str) -> dict:
        """One project as the home page shows it. stage: audio (no clips), prepare, edit (nothing exported), done.
        warnings: what discover finds wrong in raw/ (the same recording twice, numbers missing).
        outdated: it can be edited, but some clip is read from an older prepare. A project that cannot be read comes
        with its error instead."""
        ep = self.episode(name)
        job = self._jobs.get(name)
        try:
            clips, clip_warnings = ep.clips() if ep.raw.is_dir() else ([], [])
            if not clips:
                stage = "audio"
            elif job and not job.done and job.kind == "prepare":   # its work/ files are being written
                stage = "prepare"
            else:
                stage = "prepare" if ep.needs_prepare(self.transcriber) else "edit" if not renders(ep.out) else "done"
            outdated = stage in ("edit", "done") and ep.outdated(self.transcriber)
        except (OSError, ValueError, KeyError) as e:
            return {"name": name, "title": name, "error": i18n.message(e) or type(e).__name__}
        return {"name": name, "title": ep.title, "date": episode_date(ep), "format": ep.fmt.name, "stage": stage, "outdated": outdated,
                "models": _episode_models(ep),
                "busy": self._lock(name).locked(), "job": job.dump() if job else None,
                "clips": [{"id": c.id, "speaker": c.speaker, "file": c.src.name} for c in clips],
                "warnings": clip_warnings,   # what discover found in raw/: a clip there twice, numbers missing
                "renders": [{"name": f.name, "mtime": f.stat().st_mtime, "score": (read_score(f) or {}).get("overall")}
                            for f in renders(ep.out)]}

    def create(self, title: str, fmt: str, day: str = "") -> dict:
        """A new, empty project named after its title and date (YYYY-MM-DD, default today), kept in episode.yaml.
        Raises ValueError for a format not in formats/ or a bad date."""
        fmt_path = self._format_file(fmt)
        d = date.fromisoformat(day) if day else date.today()
        base = f"{_slug(title) or fmt}-{d:%d-%m-%Y}"
        root = next(r for i in range(1, 1000) if not (r := _inside(self.root, base if i == 1 else f"{base}-{i}")).exists())
        ep = Episode.create(root, fmt_path, [], title.strip() or None)
        ep.meta["date"] = d.isoformat()
        ep.save_meta()
        return self.summary(root.name)

    @staticmethod
    def _format_file(fmt: str) -> Path:
        """formats/<fmt>.yaml. ValueError unless fmt names a format there."""
        try:
            p = _inside(config.formats_dir(), fmt, ".yaml")
        except LookupError:
            p = None
        if not p or not p.is_file():
            raise i18n.Invalid("err.no_format", value=repr(fmt))
        return p

    def create_format(self, body: dict) -> dict:
        """A new show format (what the page calls a project) in formats/: `base`'s YAML (another format, or none for
        the defaults) with `name` and the FORMAT_FIELDS in body over it. An empty max_duration means no limit.
        Raises ValueError for a taken name or a value the format would not load with; then nothing is written."""
        label = str(body.get("name") or "").strip()
        stem, base = _slug(label), str(body.get("base") or "")
        if not stem:
            raise i18n.Invalid("err.project_name_required")
        dst = config.formats_dir() / f"{stem}.yaml"
        if dst.exists() or label in (load_format(f).name for f in config.formats_dir().glob("*.yaml")):
            raise i18n.Invalid("err.project_exists", value=repr(label))
        d = yaml.safe_load(self._format_file(base).read_text()) if base else {}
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
        dst.write_text(yaml.safe_dump(d, allow_unicode=True, sort_keys=False))
        try:
            fmt = load_format(dst)
        except Exception:
            dst.unlink()
            raise
        return {"name": stem, "label": fmt.name, "settings": _prefill(fmt, config.defaults())}

    def upload(self, name: str, filename: str, body, length: int) -> dict:
        """Keep one uploaded file in the project's .upload/ until add_uploads places the batch."""
        ep = self.episode(name)
        fname = Path(filename).name
        if not fname or fname.startswith(".") or Path(fname).suffix.lower() not in AUDIO_EXT:
            raise i18n.Invalid("err.not_audio", value=repr(filename))
        dst = ep.root / UPLOADS / fname
        dst.parent.mkdir(exist_ok=True)
        with dst.open("wb") as f:
            while length > 0:
                chunk = body.read(min(length, 1 << 20))
                if not chunk:
                    raise i18n.Invalid("err.upload_short", name=fname)
                f.write(chunk)
                length -= len(chunk)
        return {"file": fname}

    def add_uploads(self, name: str) -> dict:
        """Place every uploaded file into raw/ (see Episode.add_audio), then clear .upload/. Busy while a job runs."""
        ep, lock = self.episode(name), self._lock(name)
        if not lock.acquire(blocking=False):
            raise Busy("err.busy_project")
        try:
            staged = ep.root / UPLOADS
            warnings = ep.add_audio(sorted(staged.iterdir()) if staged.is_dir() else []).warnings
            self._editors.pop(name, None)
        finally:
            shutil.rmtree(ep.root / UPLOADS, ignore_errors=True)
            lock.release()
        return {"warnings": warnings, "project": self.summary(name)}

    def prepare(self, name: str, model: str | None = None) -> dict:
        def work(ep, log):
            ep.set_model(model)
            return {"warnings": [w for w in ep.prepare(log=log, transcriber=self.transcriber) if not _edit_exists(w)]}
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

        def run():
            try:
                job.result = work(ep, job.log.append)
            except Exception as e:   # shown in the page; the server keeps running
                job.error = i18n.message(e) or type(e).__name__   # worded now, in the language of the request that started it
            finally:
                self._editors.pop(name, None)   # its clips may have changed
                job.done = True
                lock.release()
                self._ended(name, job)

        _thread(run)
        return job.dump()


def _thread(run) -> None:
    """Run `run` in a daemon thread that keeps the language of the request which started it (a job's log, notes and
    error are worded in it)."""
    threading.Thread(target=contextvars.copy_context().run, args=(run,), daemon=True).start()


def _inside(root: Path, name: str, suffix: str = "") -> Path:
    """root/<name><suffix> for a NAME. LookupError for anything else, so a request cannot name a path out of root."""
    try:
        if not NAME.fullmatch(name):
            raise ValueError(name)
        return config.safe_join(root, name, suffix)
    except ValueError:
        raise i18n.Missing("err.no_item", value=repr(name)) from None


def _slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower())
    return s.strip("-")[:60].strip("-")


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


DMY = re.compile(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})")


def episode_date(ep: Episode) -> str:
    """YYYY-MM-DD the home page files a project under: episode.yaml's date, else a dd/mm/yyyy in its title or folder
    name (projects made before the date field), else the day episode.yaml was last written."""
    if d := ep.meta.get("date"):
        return str(d)
    for s in (ep.title, ep.root.name):
        if (m := DMY.search(s)) and (d := _day(int(m[3]), int(m[2]), int(m[1]))):
            return d
    return date.fromtimestamp((ep.root / "episode.yaml").stat().st_mtime).isoformat()


def _day(y: int, m: int, d: int) -> str | None:
    try:
        return date(y, m, d).isoformat()
    except ValueError:
        return None


def _place(order: list[str], source: str, ids: list[str], fill: bool) -> list[str]:
    """The play order with `source` replaced by its pieces: sub-clips (002.1, 002.2) where it stood; gap-filling
    pieces each right after the last clip numbered below it, so they land between the clips around them."""
    if not fill:
        i = order.index(source)
        return order[:i] + ids + order[i + 1:]
    out = [c for c in order if c != source]
    for cid in ids:
        below = [k for k, c in enumerate(out) if clip_key(c) < clip_key(cid)]
        out.insert(below[-1] + 1 if below else 0, cid)
    return out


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


def _dump(sel: Selection) -> dict:
    return {"order": sel.order, "dropped": sorted(sel.dropped), "cut": {k: sorted(v) for k, v in sel.cut.items()},
            "text": sel.text}


def _load_text(body: dict, clips) -> dict[str, dict[int, str]]:
    """The corrected words the page sent, {clip id: {word index: text}}; one that says what the transcript says is none."""
    out = {}
    try:
        for cid, said in (body.get("text") or {}).items():
            words = clips[cid].words if cid in clips else []
            for i, text in said.items() if words else ():
                i, text = int(i), " ".join(str(text).split())
                if not 0 <= i < len(words):
                    raise i18n.Invalid("err.text_map")
                own = words[i].text.strip()
                if text == own:
                    continue
                if text != editdoc.clean(text) or not editdoc.tok(text) or not editdoc.tok(own):
                    raise i18n.Invalid("err.word_text", word=repr(own), text=repr(text), chars=" ".join(editdoc.UNSAFE))
                out.setdefault(cid, {})[i] = text
    except AttributeError:   # not a map of maps
        raise i18n.Invalid("err.text_map") from None
    return out


def _load(body: dict, clips) -> Selection:
    order = [c for c in body["order"] if c in clips]
    if sorted(order) != sorted(clips):
        raise i18n.Invalid("err.order_all")
    return Selection(order, set(body["dropped"]) & set(clips),
                     {cid: {int(i) for i in body["cut"].get(cid, [])} for cid in clips}, _load_text(body, clips))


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
                    if m := re.fullmatch(r"/api/projects/([^/]+)/(audio|prepare|export)", path):
                        name = unquote(m[1])
                        return self._json(ws.add_uploads(name) if m[2] == "audio" else ws.prepare(name, body.get("model"))
                                          if m[2] == "prepare" else ws.export(name, bool(body.get("speed")), _target(body)))
                    m = re.fullmatch(r"/p/([^/]+)(/.*)", path)
                    if not m:
                        return self._json(i18n.error_body(i18n.Missing("err.not_found")), 404)
                    editor, path = ws.editor(unquote(m[1])), m[2]
                self.path = path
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
                                                     bool(body.get("resetEdit")), None if vocab is None else str(vocab),
                                                     body.get("model")))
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


def _edit_exists(warning: str) -> bool:
    """The "edit.md already exists" warning of prepare, which the pages do not show."""
    return getattr(warning, "key", None) == "warn.edit_exists"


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
    return {"saved": settings.load(), "episodes": str(ws.root), "episodesShown": portal.host_path(str(ws.root)),
            "episodesDefault": str(settings.default_episodes()), "episodesFixed": ws.fixed,
            "episodesFixedText": None if not ws.fixed else i18n.t("settings.set_by_cli") if ws.fixed == settings.COMMAND_LINE
            else i18n.t("settings.set_by", name=ws.fixed),
            "aiFeatures": {k: i18n.t(f"ai_feature.{k}") for k in settings.AI_FEATURES},
            "aiPrompts": {k: {"text": settings.ai_prompt(k), "default": prompts.DEFAULTS[k], "answer": prompts.ANSWER[k]}
                          for k in settings.AI_FEATURES},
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
