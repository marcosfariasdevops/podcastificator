"""Project, clip and transcript commands. A selection can round-trip through a JSON file."""

from __future__ import annotations

import json
from math import isfinite
import sys
from tempfile import TemporaryDirectory
from pathlib import Path
from typing import Annotated

import typer

from . import audio, i18n, projects, protocol, render, settings, split, waveform
from .cutlist import word_times
from .clips import AUDIO_EXT
from .editor import Editor
from .episode import Episode, read_score, renders, score_file
from .protocol import emit

Json = Annotated[bool, typer.Option("--json", help="Print one compact JSON document.")]
project = typer.Typer(no_args_is_help=True, help="Create and inspect episodes.")
clip = typer.Typer(no_args_is_help=True, help="Manage recordings and their play order.")
edit = typer.Typer(no_args_is_help=True, help="Edit a transcript. Use edit EPISODE to open the browser.")


@project.command("create")
def create(title: str, format: Annotated[str, typer.Option("--format", "-f")],
           root: Path | None = None, date: str = "", as_json: Json = False):
    """Create an empty episode, optionally dated YYYY-MM-DD."""
    ep = projects.create(root or settings.episodes(), title, format, date)
    emit({"path": ep.root, "title": ep.title, "date": ep.meta["date"]}, compact=as_json)


@project.command("info")
def info(episode: Path, as_json: Json = False):
    """Read stage, clips, warnings and render history."""
    path = episode.resolve()
    row = projects.summary(path.parent, path.name)
    if "error" in row:
        raise ValueError(row["error"])
    emit({"project": row}, compact=as_json)


def _valid_findings(findings, duration):
    def time(value):
        return type(value) in (float, int) and 0 <= value <= duration + .25 and isfinite(value)

    if not isinstance(findings, list):
        return False
    for finding in findings:
        if not isinstance(finding, dict) or not time(finding.get("start")):
            return False
        kind = finding.get("kind")
        if kind == "dead_air":
            if not time(finding.get("end")) or finding["end"] < finding["start"]:
                return False
        elif kind == "filler":
            if not isinstance(finding.get("text"), str):
                return False
        elif kind != "hard_cut":
            return False
    return True


@project.command("inspect-render")
def inspect_render(episode: Path, name: str, max_points: Annotated[int, typer.Option("--max-points", min=64, max=4096)] = 1024,
                   events: bool = False, cancel_file: Path | None = None, as_json: Json = False):
    """Read the waveform and timed findings of a published episode export (not a preview)."""
    if events and as_json or cancel_file is not None and not events:
        raise typer.BadParameter("Use either --json or --events; --cancel-file requires --events.")

    def work(log):
        ep = Episode.open(episode)
        path = next((f for f in renders(ep.out) if f.name == name), None)
        if path is None or path.is_symlink() or ep.out.is_symlink():
            raise i18n.Missing("err.not_render", name=name)
        stamp = waveform.source_stamp(path)
        log(i18n.Note("log.inspect_render", name=name))
        try:
            data = waveform.reduced(waveform.peaks(path), max_points)
        except i18n.Coded:
            raise
        except (RuntimeError, OSError, ValueError) as e:
            raise i18n.Invalid("err.cannot_read", name=name, detail=i18n.t("err.audio_decode")) from e
        score = None if score_file(path).is_symlink() else read_score(path)
        overall = score.get("overall") if score is not None else None
        current = (score is not None and type(overall) in (int, float) and 0 <= overall <= 100
                   and score.get("render_source") == stamp
                   and _valid_findings(score.get("findings"), data["duration"]))
        localized = None
        if current:
            try:
                localized = i18n.localize(score)
            except (TypeError, ValueError, KeyError, AttributeError):
                current = False
        if waveform.source_stamp(path) != stamp or data["source"] != stamp:
            raise i18n.Invalid("err.render_changed")
        return {"name": name, "kind": "render", "url": path.resolve().as_uri(),
                "waveform": data, "scoreStatus": "current" if current else ("stale" if score else "missing"),
                "score": localized if current else None, "findings": score["findings"] if current else []}

    return protocol.run("inspect-render", work, events, cancel_file)


@project.command("import")
@clip.command("add")
def add(episode: Path, sources: list[Path], as_json: Json = False):
    """Copy recordings or folders of recordings into the episode."""
    files = []
    for src in sources:
        if not src.exists():
            raise FileNotFoundError(src)
        files.extend(f for f in (sorted(src.iterdir()) if src.is_dir() else [src])
                     if f.is_file() and f.suffix.lower() in AUDIO_EXT)
    if not files or len({f.name for f in files}) != len(files):
        raise ValueError("Supply audio files with distinct names.")
    ep = Episode.open(episode)
    auto = ep.add_audio(files)
    emit({"warnings": auto.warnings, "clips": _clips(ep)}, compact=as_json)


def _clips(ep):
    return [{"id": c.id, "speaker": c.speaker, "file": c.src.name} for c in ep.clips()[0]]


@clip.command("list")
def list_clips(episode: Path, as_json: Json = False):
    """List raw recordings in number order."""
    emit({"clips": _clips(Episode.open(episode))}, compact=as_json)


def _editor(path):
    return Editor.open(Episode.open(path))


@clip.command("reorder")
def reorder(episode: Path, ids: list[str], revision: Annotated[str, typer.Option("--revision")],
            as_json: Json = False):
    """Save a new play order containing every clip ID exactly once."""
    ed = _editor(episode)
    if sorted(ids) != sorted(ed.sources):
        raise ValueError("Expected every clip exactly once.")
    selection = ed.selection()
    selection.order = ids
    emit({"revision": ed.save(selection, revision)}, compact=as_json)


@clip.command("split")
def split_clip(episode: Path, clip_id: str, pieces: int | None = None,
               at: list[str] | None = None, fill: bool | None = None, dry_run: bool = False,
               revision: str | None = None, selection: Annotated[Path | None, typer.Option("--selection")] = None,
               as_json: Json = False):
    """Preview or split a prepared clip, retaining edits to the other clips."""
    ed = _editor(episode)
    times = [split.seconds(t) for t in at] if at else None
    pending = None
    if selection is not None or revision is not None:
        if not revision:
            raise typer.BadParameter("Missing --revision. Use edit show first.")
        ed._current(revision)
    if selection is not None:
        pending, snapshot_revision = _read(ed, selection, require_clips=True)
        if snapshot_revision != revision:
            raise ValueError("Snapshot revision does not match --revision.")
    if dry_run:
        data = ed.split_preview(clip_id, pieces, times, fill)
        if pending is not None:
            ed._current(revision)
            ed.validate_split_selection(clip_id, pending, [(p["start"], p["end"]) for p in data["pieces"]])
    else:
        if not revision:
            raise typer.BadParameter("Missing --revision. Use edit show first.")
        data = ed.split(clip_id, revision, pieces, times, fill, log=lambda _: None, selection=pending)
        data["revision"] = data.pop("version")
    emit(data, compact=as_json)


@edit.command("show")
def show(episode: Path, as_json: Json = False):
    """Read words and a versioned selection for preview or apply."""
    emit(_editor(episode).snapshot(), compact=as_json)


def _read(ed, source, *, require_clips=False):
    body = json.loads(sys.stdin.read() if str(source) == "-" else source.read_text(encoding="utf-8"))
    if not isinstance(body, dict) or body.get("version") != 1 or not isinstance(body.get("revision"), str):
        raise ValueError("Expected a version 1 edit snapshot.")
    if (require_clips or "clips" in body) and body.get("clips") != ed._clip_data():
        raise i18n.Invalid("err.split_source_changed" if require_clips else "err.transcript_changed")
    if not isinstance(body["order"], list) or sorted(body["order"]) != sorted(ed.sources):
        raise ValueError("Invalid clip order.")
    if not isinstance(body["dropped"], list) or set(body["dropped"]) - ed.sources.keys():
        raise ValueError("Invalid dropped clips.")
    for key in ("cut", "text"):
        if not isinstance(body[key], dict) or body[key].keys() - ed.sources.keys():
            raise ValueError("Invalid clip map.")
    for cid, indices in body["cut"].items():
        if not isinstance(indices, list) or any(type(i) is not int or not 0 <= i < len(ed.sources[cid].words)
                                                for i in indices):
            raise ValueError("Invalid word index.")
    return ed.selection(body), body["revision"]


@edit.command("preview")
def preview(episode: Path, source: Path | None = typer.Argument(None), as_json: Json = False):
    """Preview saved cuts or a show snapshot from a file or stdin (-)."""
    ed = _editor(episode)
    sel = ed.selection() if source is None else _read(ed, source)[0]
    emit(ed.preview(sel), compact=as_json)


@edit.command("apply")
def apply(episode: Path, source: Path, as_json: Json = False):
    """Save a show snapshot from a file or stdin (-) if still current."""
    ed = _editor(episode)
    sel, revision = _read(ed, source)
    emit({"revision": ed.save(sel, revision)}, compact=as_json)


@edit.command("undo")
def undo(episode: Path, revision: Annotated[str, typer.Option("--revision")], as_json: Json = False):
    """Swap the saved transcript with its previous backup."""
    emit({"revision": _editor(episode).undo(revision)}, compact=as_json)


@edit.command("restore")
def restore(episode: Path, render: str, revision: Annotated[str, typer.Option("--revision")], as_json: Json = False):
    """Restore a render's cuts without changing the exported audio."""
    emit({"revision": _editor(episode).restore(render, revision)}, compact=as_json)


@edit.command("listen")
def listen(episode: Path, source: Path, out: Annotated[Path, typer.Option("--out")], as_json: Json = False):
    """Produce an unmastered WAV preview and the timing of every retained word."""
    ed = _editor(episode)
    selection, revision = _read(ed, source)
    ed._current(revision)
    cut = ed.episode.plan(text=ed.preview(selection)["text"])
    if not cut.pieces:
        raise ValueError("The selection has no audio.")
    if out.suffix.lower() != ".wav":
        raise typer.BadParameter("--out must name a WAV file.")
    with TemporaryDirectory(dir=out.parent) as folder:
        staged = Path(folder) / "preview.wav"
        audio.save_wav(render.mix(cut), staged)
        staged.replace(out)
    emit({"url": out.resolve().as_uri(), "duration": cut.duration,
          "words": word_times(cut, ed.sources)}, compact=as_json)
