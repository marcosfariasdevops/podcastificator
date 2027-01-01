"""One episode on disk:

    episodes/<name>/
      episode.yaml     format + title (+ extra vocabulary for this episode's guests)
      raw/             files as received (001_Host.m4a, ...)
      work/            prepared clips: enhanced WAVs and transcripts (cache, rebuilt when stale)
      edit.md          the editable transcript
      out/             every render kept: <name>-v1.mp3 + <name>-v1.edit.md (the cut list it was made from)
                       + <name>-notes.md (the episode text the web editor generates)
                       + <name>-v1.score.json (its quality score, see score.py, and the checks' notes), -v2, ...
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import threading
from dataclasses import dataclass
from pathlib import Path

import yaml

from . import jobs, waveform
from . import aiassist, aiprovider, audio, autocut, autoorder, check, contentorder, editdoc, fix, i18n, localai, render, settings
from .clips import Clip, clip_key, discover, duplicates
from .config import CODECS, Format, load_format, safe_join
from .editdoc import mmss
from .cutlist import CutList, Source, fit, plan
from .prepared import PreparedClips, StaleClip
from .split import Split, apply as apply_split, atomic_bytes, publish as publish_split
from .transcribe import Transcriber, make_transcriber


@dataclass
class Episode:
    root: Path
    meta: dict
    fmt: Format
    auto: autoorder.AutoOrder | None = None
    allow_stale: bool = False   # read a stale clip's older prepare instead of raising StaleClip (see prepared)

    raw = property(lambda s: s.root / "raw")
    work = property(lambda s: s.root / "work")
    edit_md = property(lambda s: s.root / "edit.md")
    out = property(lambda s: s.root / "out")
    notes_file = property(lambda s: s.out / f"{s.root.name}-notes.md")   # the episode text the web editor generates
    title = property(lambda s: s.meta.get("title") or s.root.name)

    @classmethod
    def open(cls, root: Path) -> "Episode":
        meta = yaml.safe_load(safe_join(root, "episode.yaml").read_text())
        return cls(root, meta, load_format(meta["format"]))

    @classmethod
    def create(cls, root: Path, fmt_name: str | Path, sources: list[Path], title: str | None,
               probe=audio.probe) -> "Episode":
        if safe_join(root, "episode.yaml").exists():
            raise FileExistsError(f"{root} is already an episode; add files with `podcastificator web` or copy them "
                                  f"into {root / 'raw'} by hand")
        fmt = load_format(fmt_name)
        ep = cls(root, {"format": fmt.path.stem, "title": title or f"{fmt.name} — {root.name}", "vocabulary": ""}, fmt)
        ep.add_audio(sources, probe)
        return ep

    def add_audio(self, sources: list[Path], probe=audio.probe) -> autoorder.AutoOrder:
        """Copy audio files into raw/ named NNN_Speaker. Clips already there keep their numbers; the new files take
        the free ones, in the order autoorder works out for them. A file whose bytes are already in raw/ is skipped.
        Returns the episode's AutoOrder (also self.auto), its warnings covering this batch. Writes nothing when a
        name is taken."""
        files, skipped = expand_sources(sources)
        have = [c.src for c in self.clips()[0]] if self.raw.is_dir() else []
        dups = duplicates(have + files)
        skipped += [i18n.Note("warn.skipped_same", name=f.name, other=dups[f].name) for f in files if f in dups]
        files = [f for f in files if f not in dups]
        auto = autoorder.plan(have + files, self.fmt, probe)
        auto.warnings = skipped + auto.warnings
        new = {f.name for f in files}
        by_original = {p.original: p for p in auto.placements if p.original in new}
        copies = [(f, self.raw / (by_original[f.name].target_name() if f.name in by_original else f.name))
                  for f in files]
        seen: dict[Path, Path] = {}
        for f, dst in copies:
            if dst in seen or (dst.exists() and not dst.samefile(f)):
                raise FileExistsError(f"{f} would be copied to {dst}, which is already taken")
            seen[dst] = f
        if old := self.auto_order:   # earlier clips keep how they got their place
            auto.placements = sorted(old.placements + list(by_original.values()), key=lambda p: clip_key(p.clip_id))
        self.raw.mkdir(parents=True, exist_ok=True)
        for f, dst in copies:
            shutil.copy2(f, dst)
        if any(p.method != autoorder.NUMBERED for p in auto.placements):
            self.meta["auto_order"] = auto.to_yaml()
        self.save_meta()
        self.auto = auto
        return auto

    def needs_prepare(self, transcriber: Transcriber | None = None) -> bool:
        """True while edit.md is missing or a clip is not prepared, or changed since it was."""
        try:
            self._ready(transcriber)
        except StaleClip:
            return True
        return not self.edit_md.exists()

    def outdated(self, transcriber: Transcriber | None = None) -> bool:
        """True while some clip is read from an older prepare (allow_stale): `prepare` would bring it up to date."""
        return any(p.stale for p in self._ready(transcriber))

    def save_meta(self) -> None:
        (self.root / "episode.yaml").write_text(yaml.safe_dump(self.meta, allow_unicode=True, sort_keys=False))

    @property
    def auto_order(self) -> autoorder.AutoOrder | None:
        d = self.meta.get("auto_order")
        return autoorder.AutoOrder.from_yaml(d) if d else None

    def clips(self) -> tuple[list[Clip], list[str]]:
        return discover(self.raw, self.fmt)

    def split(self, sp: Split, *, staged: list[Path] | None = None, on_published=None) -> list[Path]:
        """Write the pieces of sp into raw/ (see split.apply) and record them in auto_order when there is one."""
        written = apply_split(sp, self.raw) if staged is None else publish_split(sp, self.raw, staged)
        if on_published is not None:
            on_published()
        auto = self.auto_order
        if auto:
            old = auto.by_id().get(sp.source.id)
            original = old.original if old else sp.source.src.name
            added = [autoorder.Placement(original, p.clip_id, sp.source.speaker, autoorder.SPLIT, sp.fills_gaps,
                                         f"{mmss(p.start)}–{mmss(p.end)} of {sp.source.src.name}")
                     for p in sp.pieces]
            kept = [p for p in auto.placements if p.clip_id != sp.source.id]
            auto.placements = sorted(kept + added, key=lambda p: clip_key(p.clip_id))
            self.meta["auto_order"] = auto.to_yaml()
            if staged is None:
                self.save_meta()
            else:
                atomic_bytes(self.root / "episode.yaml", yaml.safe_dump(self.meta, allow_unicode=True, sort_keys=False).encode())
        return written

    def prepared(self, transcriber: Transcriber | None = None) -> PreparedClips:
        vocab = ", ".join(v for v in (self.fmt.vocabulary, self.meta.get("vocabulary")) if v) or None
        t = self.fmt.transcription
        return PreparedClips(self.work, self.fmt.chain_for,
                             transcriber or make_transcriber(self.fmt.language, t.model, t.compute_type), vocab,
                             self.allow_stale)

    def prepare(self, log=print, rebuild: bool = False, reset_edit: bool = False,
                transcriber: Transcriber | None = None, ask=None, text: dict[str, dict[int, str]] | None = None,
                retakes: bool = True, write_edit=None) -> list[str]:
        """Bring every prepared clip up to date, check them, then write edit.md if missing (or when reset_edit).
        write_edit: optional version-checked writer for the editor.
        text: the corrected words for the order check (default: the saved edit.md's). retakes: False skips the search for
        retakes that Settings can turn on (ai_after_prepare)."""
        clips, warnings = self.clips()
        unknown = [c.src.name for c in clips if c.speaker == autoorder.UNKNOWN]
        if unknown:
            raise i18n.Invalid("err.speaker_unknown", names=", ".join(unknown))
        store = self.prepared(transcriber)
        ready = []
        for clip in clips:
            jobs.checkpoint()
            ready.append(store.get(clip, build=True, rebuild=rebuild, log=log))
        jobs.checkpoint()
        warnings += [n for p in ready for n in p.raw_notes] + check.clip_notes(ready, self.fmt.check)
        warnings += check.order_notes(clips)
        if not (self.auto_order and self.auto_order.uncertain):   # uncertain orders are content-ordered below
            warnings += self.check_order(ready, ask, {} if reset_edit else text)
        if self.edit_md.exists() and not reset_edit:
            warnings.append(i18n.Note("warn.edit_exists", doc="edit.md"))
        else:
            ed = self.fmt.edit
            rows = [(p.clip.id, p.clip.speaker, p.words, autocut.suggest(p.words, list(ed.autocut_phrases), ed.edge_window))
                    for p in ready]
            auto = self.auto_order
            note = None
            if auto and auto.uncertain:
                place = auto.by_id()
                in_rows = {r[0] for r in rows}
                movable = {cid for cid, p in place.items() if cid in in_rows
                           and p.method in (autoorder.ALTERNATION, autoorder.RECEIVED, autoorder.CONTENT)}
                items = [contentorder.Item(cid, spk, " ".join(w.text.strip() for w in words))
                         for cid, spk, words, _ in rows]
                sequenced = auto.sequenced()
                prop = contentorder.propose(items, movable, ask=ask, sequenced=sequenced,
                                            host=next(iter(self.fmt.speakers), None), instruction=self.instruction("order"))
                # why: the model orders from scratch and ignores the recording times; its order stays under Sorting
                method = "llm" if "llm" in prop.orders and not movable <= sequenced else "heuristic"
                auto.orders.pop("heuristic", None)
                auto.orders.pop("llm", None)
                auto.orders.update(prop.orders)
                for m in ("heuristic", "llm"):
                    auto.unavailable.pop(m, None)
                auto.unavailable.update(prop.unavailable)
                for cid in movable:
                    place[cid].method = autoorder.CONTENT
                order = prop.orders[method]
                rows.sort(key=lambda r: order.index(r[0]) if r[0] in order else len(order))
                label = autoorder.METHOD_LABELS[method]
                note = (f"Section order guessed from content ({label}); "
                        "check it, or pick another order under Sorting in `podcastificator edit`.")
                jobs.checkpoint()
                self.meta["auto_order"] = auto.to_yaml()
                self.save_meta()
                warnings.append(i18n.Note("warn.sections_ordered", doc="edit.md", label=i18n.Note("sort.label." + method)))
                if "llm" in prop.unavailable:
                    warnings.append(i18n.Note("warn.llm_unused", reason=i18n.Reason(prop.unavailable["llm"])))
            provenance = auto.comments() if auto else None
            jobs.checkpoint(final=True)
            (write_edit or self.edit_md.write_text)(editdoc.write(self.title, rows, provenance=provenance, note=note))
        if retakes:
            warnings += self.find_retakes({p.clip.id: p.words for p in ready}, log, ask)
        return warnings

    @property
    def retakes_file(self) -> Path:
        return self.work / "retakes.json"   # {clip id: {"words": fingerprint, "asked": what was asked of what, "cuts": [...]}}

    def _retakes(self) -> dict:
        try:
            data = json.loads(self.retakes_file.read_text())
            return {cid: v for cid, v in data.items() if isinstance(v, dict) and isinstance(v.get("cuts"), list)}
        except (OSError, ValueError, AttributeError):
            return {}

    def find_retakes(self, words: dict[str, list], log=print, ask=None) -> list[str]:
        """Look for retakes and production talk after prepare, when Settings says so, and keep the proposals for the
        editor (kept_retakes). Like the button in the page, it reads what the saved edit.md keeps. A clip already read is asked about again only when its transcript, the instruction, the provider or
        the model changed. Never fails prepare: what went wrong is a warning."""
        if not settings.load()["ai_after_prepare"] or not settings.ai_enabled("retakes"):
            return []
        own = self.instruction("retakes")
        provider = aiprovider.provider()
        asked = hashlib.sha256(repr((provider, aiprovider.base_url() if provider == "openai" else None,
                                     contentorder.model_label(), own)).encode()).hexdigest()[:16]
        have, sel = self._retakes(), self._saved(words) or editdoc.Selection(list(words), set(), {})
        kept = {cid: have[cid] for cid, ws in words.items()
                if cid in have and (have[cid].get("words"), have[cid].get("asked")) == (editdoc.fingerprint(ws), asked)}
        due = [(cid, editdoc.corrected(ws, sel.text.get(cid)), set(range(len(ws))) - sel.cut.get(cid, set()))
               for cid, ws in words.items() if cid not in kept and cid not in sel.dropped]
        if due and ask is None:
            try:
                reason = localai.ensure(log)   # starts the app's own Ollama
            except i18n.Failed as e:
                return [i18n.Note("warn.retakes_skipped", reason=e)]
            except OSError as e:
                reason = str(e)
            if reason:
                return [i18n.Note("warn.retakes_skipped", reason=i18n.Reason(reason))]
        new = {}

        def read(cid, ws, keep):
            jobs.checkpoint()
            log(i18n.Note("log.asking", cid=cid, model=contentorder.model_label()))
            cuts = [c.dump() for c in aiassist.retakes(cid, ws, keep, ask or contentorder.default_ask, own)]
            new[cid] = {"words": editdoc.fingerprint(words[cid]), "asked": asked, "cuts": cuts}
            return cuts
        found, failed = aiassist.per_clip(due, read)
        jobs.checkpoint()
        now = self._retakes()   # Dismiss may have emptied them meanwhile
        try:
            self._keep_retakes({**{cid: now.get(cid, v) for cid, v in kept.items()}, **new})
        except OSError as e:
            return [i18n.Note("warn.retakes_skipped", reason=str(e))]
        return [i18n.Note("note.not_checked", cid=cid, detail=i18n.Reason(why)) for cid, why in failed] + (
            [i18n.Note("warn.retakes_waiting", n=len(found))] if found else [])

    def _keep_retakes(self, data: dict) -> None:
        self.work.mkdir(parents=True, exist_ok=True)
        tmp = self.retakes_file.with_suffix(f".{threading.get_ident()}.tmp")   # prepare and Dismiss may both write
        tmp.write_text(json.dumps(data, ensure_ascii=False))
        tmp.replace(self.retakes_file)

    def kept_retakes(self, words: dict[str, list], cut: dict[str, set[int]]) -> list[dict]:
        """The proposals prepare left for the editor, without those for another transcript or already cut in edit.md."""
        if not settings.ai_enabled("retakes"):
            return []
        out = []
        for cid, v in self._retakes().items():
            if cid in words and v.get("words") == editdoc.fingerprint(words[cid]):
                out += [c for c in v["cuts"] if not set(c["words"]) <= cut.get(cid, set())]
        return out

    def forget_retakes(self) -> None:
        """The user dismissed the proposals: they do not come back until the clip or the question changes."""
        if data := self._retakes():
            self._keep_retakes({cid: {**v, "cuts": []} for cid, v in data.items()})

    def corrections(self, words: dict[str, list]) -> dict[str, dict[int, str]]:
        """The words corrected in the saved edit.md (Selection.text)."""
        sel = self._saved(words)
        return sel.text if sel else {}

    def _saved(self, words: dict[str, list]) -> editdoc.Selection | None:
        """The saved edit.md; None when it is missing or names a clip that is gone."""
        try:
            return editdoc.selection(self.edit_md.read_text(), words) if self.edit_md.exists() else None
        except ValueError:
            return None

    def instruction(self, feature: str) -> str:
        """What the AI is asked for `feature` in this show: the format's own instruction, else the one in Settings."""
        return self.fmt.prompts.get(feature) or settings.ai_prompt(feature)

    def check_order(self, ready: list, ask=None, text: dict[str, dict[int, str]] | None = None) -> list[str]:
        """Ask the local model to order the numbered clips; warn when it disagrees with the numbering. Its answer
        is kept in auto_order (offered under Sorting) and asked again only when the prompt (so a clip, a transcript or
        the instruction), the provider, its base URL or the model changes. text: the corrected words (default: the saved edit.md's)."""
        if not settings.ai_enabled("order"):   # switched off in Settings: skipped, no note
            return []
        text = self.corrections({p.clip.id: p.words for p in ready}) if text is None else text
        items = [contentorder.Item(p.clip.id, p.clip.speaker, " ".join(
            w.text.strip() for w in editdoc.corrected(p.words, text.get(p.clip.id)))) for p in ready]
        ids = [i.clip_id for i in items]
        provider = aiprovider.provider()
        asked = (provider, aiprovider.base_url() if provider == "openai" else None, contentorder.model_label(),
                 contentorder.order_prompt(items, set(ids), self.instruction("order")))
        key = hashlib.sha256(repr(asked).encode()).hexdigest()[:16]
        auto = self.auto_order or autoorder.AutoOrder()
        got = auto.orders.get("llm")
        if self.meta.get("order_check") != key or got is None:
            if ask is None and contentorder.llm_unavailable():
                return []
            try:
                jobs.checkpoint()
                got = contentorder.llm(items, set(ids), ask or contentorder.default_ask, self.instruction("order"))
            except contentorder.Unavailable as e:
                return [i18n.Note("note.order_unchecked", reason=i18n.Reason(str(e)))]
            jobs.checkpoint()
            auto.orders["llm"] = got
            self.meta["auto_order"], self.meta["order_check"] = auto.to_yaml(), key
            self.save_meta()
        if got == ids:
            return []
        moved = [c for c, g in zip(ids, got) if c != g]
        return [i18n.Note("note.order_differs", order=" ".join(got), moved=len(moved), total=len(ids))]

    def sources(self, transcriber: Transcriber | None = None
                ) -> tuple[dict[str, tuple[str, Source]], Source | None, Source | None]:
        """Clip id -> (speaker, prepared audio + transcript), plus the intro and outro. Raises StaleClip if
        prepare is due."""
        store = self.prepared(transcriber)
        clips = {}
        for c in self.clips()[0]:
            p = store.get(c, build=False)
            clips[c.id] = (c.speaker, Source(p.wav, p.duration, p.words))
        o = self.fmt.output
        bookend = lambda path: Source(path, audio.duration(path)) if path else None  # noqa: E731
        return clips, bookend(o.intro), bookend(o.outro)

    def plan(self, transcriber: Transcriber | None = None, text: str | None = None,
             fit_length: bool = True, speed: bool = False, target: float | None = None) -> CutList:
        """What render would produce from `text` (default: edit.md), without decoding any audio, with clips sped up
        to fit when `speed` (see speedup), to `target` seconds (default max_duration; only with `speed`).
        Raises StaleClip if prepare is due."""
        clips, intro, outro = self.sources(transcriber)
        return plan(self.edit_md.read_text() if text is None else text, {cid: s for cid, (_, s) in clips.items()},
                    self.fmt.edit, intro=intro, outro=outro, max_duration=self.fmt.max_duration,
                    fit_length=fit_length, max_speedup=self.speedup(speed), target=target if speed else None)

    def speedup(self, speed: bool) -> float:
        """How far clips may be sped up to fit max_duration: edit.max_speedup when the user turned speed to fit on
        (render --speed-to-fit, the editor's toggle), else 1. Never automatic."""
        return self.fmt.edit.max_speedup if speed else 1.0

    def played(self, text: str | None, on: bool, max_speedup: float, transcriber: Transcriber | None = None,
               target: float | None = None) -> CutList:
        """The cut list render plays from `text`: auto-fixed from the audio (fix.py) when `on`, then fitted to
        `target` (default max_duration) with clips sped up to max_speedup times (cutlist.fit)."""
        cut = self.plan(transcriber, text, fit_length=False)
        cut = fix.tidy(cut, self.fmt.edit.max_pause) if on else cut
        return fit(cut, self.fmt.max_duration, max_speedup, target)

    def next_output(self) -> Path:
        """out/<name>-v<N>.<format>, one past the highest version already in out/ (in any format)."""
        name = re.escape(self.root.name)
        taken = [int(m[1]) for f in (self.out.iterdir() if self.out.is_dir() else [])
                 if (m := re.fullmatch(rf"{name}-v(\d+)\..+", f.name))]
        return self.out / f"{self.root.name}-v{max(taken, default=0) + 1}.{self.fmt.output.format}"

    def _ready(self, transcriber: Transcriber | None):
        store = self.prepared(transcriber)
        return [store.get(c, build=False) for c in self.clips()[0]]

    def _check_render(self, out: Path, cut: CutList, ready, notes: list[str], fixed: bool,
                      speedup: float, target: float | None = None) -> tuple[list[str], dict]:
        """`notes` plus what checking the render `out` finds, and its score. Both are kept beside the render, so the
        renders list can show them later, with whether it was auto-fixed, how far clips could be sped up and to what target, so a
        later check plays the same cut."""
        stamp = waveform.source_stamp(out)
        more, sc = check.episode(out, cut, ready, self.fmt.output.loudness, self.fmt.check, self.fmt.max_duration)
        notes = notes + more
        if waveform.source_stamp(out) != stamp:
            raise i18n.Invalid("err.render_changed")
        sc = {**sc, "notes": notes, "fixed": fixed, "max_speedup": speedup, "target": target, "render_source": stamp}
        jobs.checkpoint(final=True)
        score_file(out).write_text(json.dumps(sc, ensure_ascii=False, indent=1))
        return notes, sc

    def render(self, out: Path | None = None, log=print, transcriber: Transcriber | None = None,
               fix_of: Path | None = None, speed: bool = False,
               target: float | None = None) -> tuple[Path, float, list[str], dict]:
        """Write the episode as a new version (never over an earlier one unless `out` names it), with the
        edit.md it came from beside it, then check and score it. Notes cover the edit and any problem heard in the
        result. With `fix_of` (an earlier render) it plays that render's cut list instead, auto-fixed whatever
        edit.auto_fix says: the render fixed, kept as a new version beside the original, sped up as that one was.
        With `speed`, clips are sped up to fit `target` seconds, default max_duration (see speedup)."""
        if fix_of is not None and not cut_list(fix_of).exists():
            raise FileNotFoundError(f"{fix_of.name} has no cut list saved beside it, so it cannot be fixed; render again")
        text = (cut_list(fix_of) if fix_of is not None else self.edit_md).read_text()
        on = fix_of is not None or self.fmt.edit.auto_fix
        if fix_of is not None:
            kept = read_score(fix_of) or {}
            speedup, target = kept.get("max_speedup", 1.0), kept.get("target")
        else:
            speedup, target = self.speedup(speed), target if speed else None
        cut = self.played(text, on, speedup, transcriber, target)
        out = out or self.next_output()
        dur = render.realise(cut, out, self.fmt.output, self.work / "_mix.wav", log=log)
        cut_list(out).write_text(text)
        log(i18n.Note("log.checking_episode"))
        notes, sc = self._check_render(out, cut, self._ready(transcriber), list(cut.notes), on, speedup, target)
        return out, dur, notes, sc

    def check(self, out: Path | None = None, transcriber: Transcriber | None = None) -> tuple[list[str], dict | None]:
        """Every quality check: raw recordings, prepared clips, and `out` (default: the newest render) if there is
        one, with that render's score (None without one)."""
        ready = self._ready(transcriber)
        notes = [n for p in ready for n in p.raw_notes] + check.clip_notes(ready, self.fmt.check)
        out = out or next(iter(renders(self.out)), None)
        if not (out and out.exists()):
            return notes + [i18n.Note("warn.no_render", out=str(out or self.out))], None
        made_from = cut_list(out)
        try:
            kept = read_score(out) or {}
            on = kept.get("fixed", False)                 # renders from before auto fix were not fixed
            speedup = kept.get("max_speedup", 1.0)        # nor, from before speed fitting, sped up
            target = kept.get("target")
            cut = self.played(made_from.read_text() if made_from.exists() else None, on, speedup, transcriber, target)
        except ValueError as e:   # the render names clips that are gone (split, renamed)
            return notes + [i18n.Note("warn.render_stale", name=out.name, detail=e)], None
        return self._check_render(out, cut, ready, notes, on, speedup, target)


COPY_MARK = re.compile(r" \(\d+\)(?=\.[^.]+$)")  # "guest (1).mp3", the copy a download makes


def expand_sources(sources: list[Path]) -> tuple[list[Path], list[str]]:
    """Regular files from the sources (a directory gives its files in sorted order, a file gives itself), without
    byte-identical repeats, plus a warning for each repeat dropped. A copy marked "(1)" is the one dropped."""
    files = [f for src in sources for f in (sorted(src.iterdir()) if src.is_dir() else [src]) if f.is_file()]
    dups = duplicates(sorted(files, key=lambda f: (bool(COPY_MARK.search(f.name)), f.name)))
    warnings = [i18n.Note("warn.skipped_same", name=f.name, other=dups[f].name) for f in files if f in dups]
    return [f for f in files if f not in dups], warnings


def renders(out_dir: Path) -> list[Path]:
    """The rendered episodes in out_dir, newest first."""
    files = [f for f in out_dir.iterdir() if f.is_file() and f.suffix[1:] in CODECS] if out_dir.is_dir() else []
    return sorted(files, key=lambda f: f.stat().st_mtime, reverse=True)


def score_file(rendered: Path) -> Path:
    """Where render and check keep a rendered file's score: <name>-v3.mp3 -> <name>-v3.score.json."""
    return rendered.with_suffix(".score.json")


def read_score(rendered: Path) -> dict | None:
    """The score kept beside a render, or None when it has none or the file is unreadable."""
    try:
        data = json.loads(score_file(rendered).read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and "overall" in data else None


def cut_list(rendered: Path) -> Path:
    """Where render keeps the edit.md a rendered file was made from: <name>-v3.mp3 -> <name>-v3.edit.md."""
    return rendered.with_suffix(".edit.md")
