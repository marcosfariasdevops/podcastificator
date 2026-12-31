"""Episode editing, version history and background actions without an HTTP server."""

from __future__ import annotations

import hashlib
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path

from . import (aiassist, aiprovider, audio, autocut, autoorder, clipops, contentorder, editdoc, i18n, jobs,
               localai, settings, waveform, split_remap, split as split_files)
from .clips import clip_key
from .config import EditSettings
from .cutlist import Source, plan, word_times
from .editdoc import Selection
from .episode import cut_list, read_score, renders
from .jobs import Job


class NotAList(i18n.Coded, TypeError):
    """A request field of the wrong type (a 400)."""


class Conflict(i18n.Failed):
    """edit.md changed on disk since the page loaded it (a 409)."""


class FeatureOff(i18n.Failed):
    """An AI feature (or the whole AI) is switched off in Settings: a 403 with the reason."""


class Busy(i18n.Failed):
    """A render, check, prepare or split is already running."""


def start_prepare(ep, transcriber=None, *, on_done=None) -> Job:
    """Prepare a newly imported episode before it can be opened in an editor."""
    lock = jobs.episode_lock(ep.root)
    if not lock.acquire(blocking=False):
        raise Busy("err.busy_project")
    job = Job(1, "prepare")
    job.start(lambda log: prepare_episode(ep, log, transcriber), lock, on_done=on_done)
    return job


def prepare_episode(ep, log, transcriber=None) -> dict:
    warnings = ep.prepare(log=log, transcriber=transcriber)
    return {"warnings": [w for w in warnings if not _edit_exists(w)]}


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
    _busy: threading.Lock = field(init=False, repr=False)   # held by a split or a job

    def __post_init__(self):
        self._busy = jobs.episode_lock(self.edit_md.parent)

    @classmethod
    def open(cls, ep, transcriber=None) -> "Editor":
        """Raises StaleClip if a clip needs `prepare` first."""
        ed = cls(ep.edit_md, ep.title, {}, {}, ep.fmt.edit, max_duration=ep.fmt.max_duration, out_dir=ep.out,
                 episode=ep, transcriber=transcriber)
        ed._reload()
        return ed

    def _reload(self, sources=None) -> None:
        ep = self.episode
        clips, self.intro, self.outro = sources or ep.sources(self.transcriber)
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

    def snapshot(self) -> dict:
        """Only the editable transcript and word timestamps, with no provider or render probes."""
        text = self._text()
        return {"revision": _version(text), "title": self.title, **_dump(self._selection(text)),
                "clips": self._clip_data()}

    def _clip_data(self):
        return {cid: {"speaker": self.speakers[cid], "duration": s.duration,
                      "words": [{"s": w.start, "e": w.end, "t": w.text.strip(), "line": w.line} for w in s.words]}
                for cid, s in self.sources.items()}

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
            "vocabulary": (self.episode.meta.get("vocabulary") or "") if self.episode else "",
            "fillers": list(self.episode.fmt.check.fillers) if self.episode else [],
            "job": self.job.dump() if self.job else None,
            "proposals": self.episode.kept_retakes(
                {cid: w for cid, w in self._words().items() if cid not in sel.dropped}, sel.cut) if self.episode else [],
            "episodeText": f.read_text() if self.episode and (f := self.episode.notes_file).exists() else None,
            "renders": self.renders(), "sorting": self.sorting(),
            "provenance": self.provenance(), **_dump(sel),
            "clips": self._clip_data(),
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
        if self._text() != old:
            raise Conflict("err.conflict_edit")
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

    def selection(self, data: dict | None = None) -> Selection:
        """Read the saved selection or validate a client snapshot, including corrected words."""
        return self._selection(self._text()) if data is None else load_selection(data, self.sources)

    def undo(self, version: str) -> str:
        """Swap the last saved edit and its backup after validating it against current clips."""
        with self._busy:
            old = self._current(version)
            previous = self.edit_md.with_name("edit.md.bak").read_text()
            self._selection(previous)
            return self._write(old, previous)

    def restore(self, name: str, version: str) -> str:
        """Save the selection of a previous render without modifying its cut list."""
        with self._busy:
            old = self._current(version)
            selection = self.selection(self.cuts_of(name))
            return self._write(old, self.preview(selection)["text"])

    def _split_plan(self, clip_id: str, pieces: int | None, at: list[float] | None, fill: bool | None):
        if self.episode is None:
            raise i18n.Invalid("err.no_episode.split")
        return clipops.plan_split(self.episode, clip_id, pieces, at, fill, pauses=self._pauses)

    def split_preview(self, clip_id: str, pieces: int | None = None, at: list[float] | None = None,
                      fill: bool | None = None) -> dict:
        """Where a split would cut and what it would name the pieces, without writing anything."""
        sp, can_fill = self._split_plan(clip_id, pieces, at, fill)
        return {"clip": clip_id, "fill": sp.fills_gaps, "canFill": can_fill,
                "pieces": [{"id": p.clip_id, "name": sp.name(p), "start": p.start, "end": p.end} for p in sp.pieces]}

    def _split_default(self, clip_id: str) -> set[int]:
        return autocut.suggest(self.sources[clip_id].words, list(self.edit.autocut_phrases),
                               self.edit.edge_window)

    def validate_split_selection(self, clip_id: str, selection: Selection,
                                 boundaries: list[tuple[float, float]]) -> None:
        """Geometric preflight. Full word matching needs the staged transcriptions."""
        if clip_id in selection.dropped:
            if selection.cut.get(clip_id) or selection.text.get(clip_id):
                raise i18n.Invalid("err.split_edit_unmapped")
            return
        required = (selection.cut.get(clip_id, set()) ^ self._split_default(clip_id)) | set(selection.text.get(clip_id, {}))
        try:
            split_remap.validate_boundaries(self.sources[clip_id].words, required, boundaries)
        except split_remap.UnmappedEdit as e:
            raise i18n.Invalid("err.split_edit_unmapped") from e

    def _write_split(self, old: str, text: str) -> str:
        """Commit the new edit atomically; keep the previous backup if publication fails."""
        self._current(_version(old))
        backup = self.edit_md.with_name("edit.md.bak")
        if backup.is_symlink() or self.edit_md.is_symlink():
            raise i18n.Invalid("err.split_source_changed")
        previous = backup.read_bytes() if backup.exists() else None
        old_bytes = old.encode()
        split_files.atomic_bytes(backup, old_bytes)
        try:
            self._current(_version(old))
            split_files.atomic_bytes(self.edit_md, text.encode())
        except BaseException:
            if backup.is_file() and not backup.is_symlink() and backup.read_bytes() == old_bytes:
                if previous is None:
                    backup.unlink()
                else:
                    split_files.atomic_bytes(backup, previous)
            raise
        return _version(text)

    def split(self, clip_id: str, version: str, pieces: int | None = None, at: list[float] | None = None,
              fill: bool | None = None, log=print, *, selection: Selection | None = None) -> dict:
        """Split prepared audio. Snapshot clients stage, map and recover before final edit publication."""
        with self._busy:
            old = self._current(version)
            saved = self._selection(old)
            sel = saved if selection is None else selection
            sp, _ = self._split_plan(clip_id, pieces, at, fill)
            if selection is None:
                updated, warnings, sources = clipops.apply_split(self.episode, sp, sel, transcriber=self.transcriber, log=log)
                self._reload(sources)
                revision = self._write(old, self.preview(updated)["text"])
            else:
                if not self.edit_md.is_file() or self.edit_md.is_symlink():
                    raise i18n.Invalid("err.split_source_changed")
                self.validate_split_selection(clip_id, selection, [(p.start, p.end) for p in sp.pieces])
                with clipops.stage_prepared_split(self.episode, sp, transcriber=self.transcriber, log=log) as (staged, verify_source, words):
                    defaults = {cid: autocut.suggest(ws, list(self.edit.autocut_phrases), self.edit.edge_window)
                                for cid, ws in words.items()}
                    try:
                        mapped = split_remap.remap_edits(
                            self.sources[clip_id].words,
                            [split_remap.PieceTranscript(p.clip_id, p.start, p.end, words[p.clip_id]) for p in sp.pieces],
                            sel.cut.get(clip_id, set()), set() if clip_id in sel.dropped else self._split_default(clip_id),
                            sel.text.get(clip_id, {}), defaults)
                    except split_remap.UnmappedEdit as e:
                        raise i18n.Invalid("err.split_edit_unmapped") from e
                    expected = {cid: editdoc.fingerprint(src.words) for cid, src in self.sources.items() if cid != clip_id}
                    expected.update({cid: editdoc.fingerprint(ws) for cid, ws in words.items()})
                    remapped = (*mapped, expected)
                    # Pending edits become durable only after a successful mapping, before changing raw IDs.
                    verify_source()
                    self._current(_version(old))
                    if selection != saved:
                        pending = self.preview(selection)["text"]
                        self._write_split(old, pending)
                        old = pending

                    def before_publish():
                        verify_source()
                        self._current(_version(old))

                    cached = (self.speakers, self.sources, self.auto, self.intro, self.outro, self.outdated)
                    try:
                        with clipops.recoverable_publication(self.episode, sp, staged) as on_published:
                            updated, warnings, sources = clipops.apply_split(
                                self.episode, sp, sel, transcriber=self.transcriber, log=log, staged=staged,
                                before_publish=before_publish, on_published=on_published, remapped=remapped)
                            self._reload(sources)
                            revision = self._write_split(old, self.preview(updated)["text"])
                    except BaseException:
                        self.speakers, self.sources, self.auto, self.intro, self.outro, self.outdated = cached
                        raise
            return {"version": revision, "pieces": [p.clip_id for p in sp.pieces],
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

        return job.start(work, self._busy, on_done=self.on_done)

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
            def query(*args, **kwargs):
                jobs.checkpoint()
                answer = (ask or contentorder.default_ask)(*args, **kwargs)
                jobs.checkpoint()
                return answer
            return work(log, query)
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
            jobs.checkpoint(final=True)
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
                vocabulary: str | None = None) -> dict:
        """Start `prepare`: store the episode's vocabulary when given, bring every clip up to date (all of them
        when `rebuild`), write a fresh edit.md when `reset_edit` (the old one kept as edit.md.bak), then reload
        the clips. Conflict if edit.md changed since `version`."""
        ep = self.episode

        def work(log):
            if vocabulary is not None and vocabulary.strip() != (ep.meta.get("vocabulary") or ""):
                ep.meta["vocabulary"] = vocabulary.strip()
                ep.save_meta()
                log(i18n.t("log.vocabulary_saved"))
            warnings = ep.prepare(log=log, rebuild=rebuild, reset_edit=reset_edit, transcriber=self.transcriber,
                                  write_edit=lambda text: self._write(self._current(version), text))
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


def _dump(sel: Selection) -> dict:
    return {"order": sel.order, "dropped": sorted(sel.dropped), "cut": {k: sorted(v) for k, v in sel.cut.items()},
            "text": sel.text}


def load_text(body: dict, clips) -> dict[str, dict[int, str]]:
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


def load_selection(body: dict, clips) -> Selection:
    order = clipops.checked_order(body["order"], clips)
    return Selection(order, set(body["dropped"]) & set(clips),
                     {cid: {int(i) for i in body["cut"].get(cid, [])} for cid in clips}, load_text(body, clips))


def _edit_exists(warning: str) -> bool:
    """The "edit.md already exists" warning of prepare, which the pages do not show."""
    return getattr(warning, "key", None) == "warn.edit_exists"
