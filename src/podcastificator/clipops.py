"""Clip operations shared by clients editing a prepared episode."""

from __future__ import annotations

from contextlib import contextmanager

from . import audio, autocut, i18n, jobs, split
from .clips import Clip, clip_key, file_sha
from .editdoc import Selection
from .episode import Episode


class PrepareFailed(i18n.Failed):
    """The split was written to raw/ but preparing the pieces failed."""


def place(order: list[str], source: str, ids: list[str], fill: bool) -> list[str]:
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


def checked_order(order: list[str], clips) -> list[str]:
    """Ignore removed clips, but require each current clip exactly once."""
    current = [cid for cid in order if cid in clips]
    if sorted(current) != sorted(clips):
        raise i18n.Invalid("err.order_all")
    return current


def plan_split(ep: Episode, clip_id: str, pieces: int | None = None, at: list[float] | None = None,
               fill: bool | None = None, *, pauses: dict | None = None) -> tuple[split.Split, bool]:
    """Reuse detected pauses across previews until the source changes."""
    if pauses is None:
        pauses = {}
    clips = ep.clips()[0]
    source = next((c for c in clips if c.id == clip_id), None)
    if source is None:
        raise i18n.Missing("err.no_clip", clip_id=clip_id)
    can_fill = bool(split.free_numbers(clips, source))
    fill = can_fill if fill is None else fill
    if pieces is None and at is None and not (fill and can_fill):
        pieces = 2   # the default with no gaps to count: one cut, at the longest pause
    key = (source.src, source.src.stat().st_mtime_ns)
    if at is None and key not in pauses:
        pauses[key] = split.pauses(source.src)
    sp = split.plan(source, clips, audio.duration(source.src), [] if at is not None else pauses[key],
                    pieces=pieces, at=at, fill=fill)
    return sp, can_fill


@contextmanager
def stage_prepared_split(ep: Episode, sp: split.Split, *, transcriber=None, log=print):
    """Prepare new pieces before changing raw IDs; content-addressed caches can be reused after publishing."""
    if ep.raw.is_symlink() or sp.source.src.is_symlink() or (ep.raw / "original").is_symlink():
        raise i18n.Invalid("err.no_clip", clip_id=sp.source.id)
    original = file_sha(sp.source.src)
    with split.staged_pieces(sp, ep.raw) as paths:
        try:
            store = ep.prepared(transcriber)
            for piece, path in zip(sp.pieces, paths):
                jobs.checkpoint()
                store.get(Clip(piece.clip_id, sp.source.speaker, path), build=True, log=log)
        except jobs.Cancelled:
            raise
        except Exception as e:
            raise i18n.Failed("err.split_stage_failed", detail=i18n.message(e)) from e
        def verify_source():
            if not sp.source.src.is_file() or file_sha(sp.source.src) != original:
                raise i18n.Invalid("err.split_source_changed")

        verify_source()
        yield paths, verify_source


def apply_split(ep: Episode, sp: split.Split, sel: Selection, *, transcriber=None, log=print, staged=None, before_publish=None):
    """Prepare pieces and return the updated selection, warnings and refreshed audio sources.

    The caller owns the edit version check, lock and persistence of the new selection.
    """
    clip_id = sp.source.id
    clips = ep.clips()[0]
    if sp.source not in clips or ep.raw.is_symlink() or sp.source.src.is_symlink() or (ep.raw / "original").is_symlink():
        raise i18n.Invalid("err.no_clip", clip_id=clip_id)
    order = checked_order(sel.order, [c.id for c in clips])
    ids = [p.clip_id for p in sp.pieces]
    order = place(order, clip_id, ids, sp.fills_gaps)
    said = {cid: v for cid, v in sel.text.items() if cid != clip_id}
    if before_publish is not None:
        before_publish()
    ep.split(sp, staged=staged)
    try:
        warnings = ep.prepare(log=log, transcriber=transcriber, text=said, retakes=False)
        sources = ep.sources(transcriber)
    except Exception as e:
        raise PrepareFailed("err.split_prepare_failed", detail=i18n.message(e)) from e
    dropped = sel.dropped - {clip_id} | (set(ids) if clip_id in sel.dropped else set())
    cut = {cid: v for cid, v in sel.cut.items() if cid != clip_id}
    edit = ep.fmt.edit
    for cid in ids:
        words = sources[0][cid][1].words
        cut[cid] = autocut.suggest(words, list(edit.autocut_phrases), edit.edge_window)
    return Selection(order, dropped, cut, said), warnings, sources
