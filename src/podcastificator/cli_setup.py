"""Offline diagnostics and explicit model and AI operations."""

from __future__ import annotations

import json
import os
import re
import shutil
import threading
from enum import StrEnum
from importlib.util import find_spec
from pathlib import Path
from typing import Annotated

import typer

from . import aiprovider, cli_format, contentorder, i18n, localai, settings, tinymodels, whispermodels
from .cli_edit import Json, _editor, _read
from .protocol import emit

model = typer.Typer(no_args_is_help=True, help="Manage local models.")
ai = typer.Typer(no_args_is_help=True, help="Select an AI provider and generate suggestions.")
config = typer.Typer(no_args_is_help=True, help="Read and change application settings.")


ai.command("instruction")(cli_format.instruction)
ai.command("save-instruction")(cli_format.save_instruction)


class Backend(StrEnum):
    whisper = "whisper"
    ollama = "ollama"
    tinyasr = "tinyasr"


def _tiny_files(language):
    pack, _ = tinymodels.resolve(language)
    return pack, tinymodels.VAD


@model.command("list")
def list_models(backend: Backend = Backend.whisper, as_json: Json = False):
    """List cached models. Ollama queries the configured instance."""
    if backend == Backend.whisper:
        data = whispermodels.status()
    elif backend == Backend.ollama:
        localai.ensure_own(log=lambda _: None)
        data = {"models": localai.models()}
    else:
        data = {"models": [{"name": lang, **info,
                            "installed": all(tinymodels.cached_path(p).is_file() for p in _tiny_files(lang))}
                           for lang, info in sorted(tinymodels.catalog().items())]}
    emit({"backend": backend, **data}, compact=as_json)


@model.command("install")
def install(name: str, backend: Backend = Backend.whisper, offline: bool = False, as_json: Json = False):
    """Download a named model. With --offline, verify a cached Whisper or TinyASR model."""
    if backend == Backend.whisper:
        whispermodels.folder(name)  # validate against the same catalogue as the desktop
        from faster_whisper.utils import download_model
        download_model(whispermodels.REPO + name, cache_dir=str(whispermodels.cache_dir()), local_files_only=offline)
    elif backend == Backend.tinyasr:
        tinymodels.require_available()
        for pack in _tiny_files(name):
            tinymodels.fetch(pack, offline=offline)
    elif offline:
        raise ValueError("Offline model verification requires Whisper or TinyASR.")
    else:
        localai.pull_model(name, log=lambda _: None)
    emit({"backend": backend, "name": name, "installed": True}, compact=as_json)


@model.command("remove")
def remove(name: str, backend: Backend = Backend.whisper, as_json: Json = False):
    """Remove a local model. TinyASR language packs may be shared by several languages."""
    data = {"backend": backend, "name": name}
    if backend == Backend.whisper:
        data["freed"] = whispermodels.remove(name)
    elif backend == Backend.ollama:
        localai.remove_model(name, log=lambda _: None)
    else:
        pack, _ = _tiny_files(name)
        tinymodels.cached_path(pack).unlink(missing_ok=True)
        data["pack"] = pack
    emit(data, compact=as_json)


@ai.command("provider")
def provider(name: str | None = typer.Argument(None), model_name: str | None = typer.Option(None, "--model"),
             as_json: Json = False):
    """Show or select a provider. Supply cloud credentials through the environment."""
    if model_name and not name:
        raise typer.BadParameter("--model requires a provider.")
    if model_name is not None and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/:@+-]{0,255}", model_name.strip()):
        raise typer.BadParameter("Invalid model name.")
    if name:
        if name == "ollama" and model_name:
            settings.save({"ollama_model": model_name})
        aiprovider.save(name, models={name: model_name} if model_name and name != "ollama" else None)
    active = aiprovider.provider()
    chosen = contentorder.model() if active == "ollama" else aiprovider.model(active)
    emit({"provider": active, "model": chosen, "providers": list(aiprovider.PROVIDERS),
          "cloud": {p: {"configured": bool(aiprovider.api_key(p))} for p in aiprovider.CLOUD}}, compact=as_json)


@ai.command("suggest")
def suggest(episode: Path, feature: str, as_json: Json = False):
    """Suggest retakes, fillers, corrections, names or cuts to fit. Use summary for episode notes."""
    ed = _editor(episode)
    steps = {"retakes": ed.retakes, "fillers": ed.find_fillers, "corrections": ed.review,
             "fit-cuts": ed.fit_cuts, "names": ed.suggest_names, "summary": ed.episode_text}
    if feature not in steps:
        raise typer.BadParameter("Choose " + ", ".join(steps))
    done = threading.Event()
    ed.on_done = lambda _: done.set()
    if feature == "names":
        ed.suggest_names()
    else:
        steps[feature](ed.selection())
    done.wait()
    if ed.job.error is not None:
        raise i18n.Failed("err.cli_ai_failed")
    emit({"feature": feature, "result": ed.job.result}, compact=as_json)


@ai.command("topics")
def topics(episode: Path, clip_id: str, revision: Annotated[str, typer.Option("--revision")],
           pieces: Annotated[int | None, typer.Option("--pieces", min=2, max=100)] = None,
           selection: Annotated[Path | None, typer.Option("--selection")] = None, as_json: Json = False):
    """Suggest topic boundaries without splitting. May send transcript text to the configured AI provider."""
    ed = _editor(episode)
    old = ed._current(revision)
    sel = ed._selection(old)
    if selection is not None:
        sel, snapshot_revision = _read(ed, selection)
        if snapshot_revision != revision:
            raise ValueError("Snapshot revision does not match --revision.")
    done = threading.Event()
    ed.on_done = lambda _: done.set()
    ed.topics(clip_id, pieces, text=sel.text)
    done.wait()
    if ed.job.error is not None:
        raise i18n.Failed("err.cli_ai_failed")
    # Do not present suggestions for a revision changed while inference was running.
    ed._current(revision)
    result = ed.job.result
    preview = ed.split_preview(clip_id, at=result["cuts"], fill=False)
    emit({"revision": revision, "result": result, "preview": preview}, compact=as_json)


def _public(key):
    if key not in settings.DEFAULTS or key in settings.PRIVATE:
        raise typer.BadParameter("Unknown or application-managed setting.")
    return key


def _setting_value(key, value):
    if key == "ollama":
        try:
            return settings.CHECKS[key](value)
        except ValueError:
            return "[redacted]"
    return value


@config.command("get")
def get_setting(key: str, as_json: Json = False):
    """Read an effective setting and report any environment override."""
    _public(key)
    emit({"key": key, "value": _setting_value(key, settings.get(key)), "override": settings.overridden(key)}, compact=as_json)


@config.command("set")
def set_setting(key: str, value: str, as_json: Json = False):
    """Save a setting. Pass JSON for booleans, objects or null to reset."""
    _public(key)
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        parsed = value
    try:
        saved = settings.save({key: parsed})
    except (ValueError, TypeError):
        raise ValueError("Invalid setting value.") from None
    emit({"key": key, "value": _setting_value(key, settings.get(key)), "saved": saved[key], "override": settings.overridden(key)},
         compact=as_json)


def doctor(root: Path | None = None, as_json: Json = False):
    """Check executables, library storage and local backend availability without network access."""
    root = root or settings.episodes()
    existing = root.absolute()
    while not existing.exists() and existing != existing.parent:
        existing = existing.parent
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    writable = existing.is_dir() and os.access(existing, os.W_OK | os.X_OK)
    whisper = find_spec("faster_whisper") is not None and find_spec("ctranslate2") is not None
    tinyasr = bool(tinymodels.catalog())
    ok = bool(ffmpeg and ffprobe and writable and whisper)
    emit({"ok": ok, "ffmpeg": ffmpeg, "ffprobe": ffprobe, "storage": {"path": root, "writable": writable},
          "transcription": {"whisper": whisper, "tinyasr": tinyasr}}, compact=as_json)
    if not ok:
        raise typer.Exit(1)
