"""Native configuration: retain the existing YAML and settings.json formats."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sys
import stat
from pathlib import Path

import typer
import yaml

from . import config, i18n, projects, prompts, settings, whispermodels
from .cli_edit import Json
from .protocol import emit

format_cli = typer.Typer(no_args_is_help=True, help="Read and edit show-format YAML.")
MAX_FORMAT_BYTES = 1024 * 1024


def _revision(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _path(format_id: str) -> Path:
    # Match the existing project-format identifier grammar and reject device names
    # even on Unix so these files remain usable on Windows.
    devices = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
    if not projects.NAME.fullmatch(format_id) or format_id.split(".")[0].lower() in devices:
        raise i18n.Invalid("err.format_id")
    path = config.formats_dir() / (format_id + ".yaml")
    if path.is_symlink():
        raise i18n.Invalid("err.format_id")
    return path


def _text(path: Path) -> str:
    if path.is_symlink():
        raise i18n.Invalid("err.format_id")
    # O_NOFOLLOW stops a last-moment symlink on POSIX; O_NONBLOCK avoids hanging
    # on a named pipe until fstat confirms we opened a regular file.
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise i18n.Invalid("err.format_id")
        raw = stream.read(MAX_FORMAT_BYTES + 1)
    if len(raw) > MAX_FORMAT_BYTES:
        raise i18n.Invalid("err.format_size")
    return config.decode_yaml(raw)


def _payload(source: Path) -> dict:
    if str(source) == "-":
        text = sys.stdin.read(8 * MAX_FORMAT_BYTES)
    else:
        with source.open(encoding="utf-8") as stream:
            text = stream.read(8 * MAX_FORMAT_BYTES)
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("Expected an object.")
    return data


def _record(format_id: str, text: str) -> dict:
    return {"id": format_id, "yaml": text, "revision": _revision(text)}


@format_cli.command("template")
def template(as_json: Json = False):
    """New-format defaults (no file is created)."""
    base = config.defaults()
    # Keep defaults visible but do not freeze unrelated defaults in a new show.
    value = {key: base[key] for key in ("name", "language", "vocabulary", "max_duration", "transcription")}
    value["name"] = "New show"
    value["ai"] = {"prompts": {}}
    emit({"yaml": yaml.safe_dump(value, allow_unicode=True, sort_keys=False), "revision": None}, compact=as_json)


@format_cli.command("show")
def show(format_id: str, as_json: Json = False):
    """Read exact YAML, including comments and format-specific settings."""
    emit(_record(format_id, _text(_path(format_id))), compact=as_json)


def _number(value, *, positive=False):
    if type(value) not in (int, float) or not math.isfinite(value) or (positive and value <= 0):
        raise ValueError("Expected a finite number.")
    return value


def _validate(path: Path, text: str, previous: str | None):
    try:
        data = yaml.safe_load(text)
        if not isinstance(data, dict):
            raise ValueError("Expected a mapping.")
        d = config._merge(config.DEFAULTS, data, "")
        fmt = config._build(path, d)
        if d["name"] is not None and (not isinstance(d["name"], str) or not d["name"].strip()):
            raise ValueError("Name must be text.")
        if not isinstance(fmt.language, str) or not fmt.language.strip():
            raise ValueError("Language must be text.")
        if d["vocabulary"] is not None and not isinstance(d["vocabulary"], str):
            raise ValueError("Vocabulary must be text.")
        if fmt.max_duration is not None:
            _number(fmt.max_duration, positive=True)
        model, compute = fmt.transcription.model, fmt.transcription.compute_type
        if not isinstance(model, str) or not model.strip():
            raise ValueError("Model must be text.")
        if model != "tinyasr":
            # New Whisper formats use the app's known models. Do not reject a
            # pre-existing custom model unless the user changes it.
            old_model = None
            if previous is not None:
                try:
                    old_model = config._merge(config.DEFAULTS, yaml.safe_load(previous), "")["transcription"]["model"]
                except (ValueError, TypeError, AttributeError, KeyError, yaml.YAMLError):
                    pass
            if model != old_model or model in whispermodels.MODELS:
                settings.CHECKS["whisper_model"](model)
            if settings.CHECKS["language"](fmt.language) != fmt.language:
                raise ValueError("Use a supported language code.")
        if not isinstance(compute, str) or compute not in {
            "auto", "default", "int8", "int8_float32", "int8_float16", "int8_bfloat16",
            "int16", "float32", "float16", "bfloat16",
        }:
            raise ValueError("Invalid compute type.")
        for value in d["edit"].values():
            # Other edit fields (regex lists and flags) are checked by _build().
            if type(value) in (int, float):
                _number(value)
        for key in ("gap", "max_pause", "pad", "edge_window", "max_speedup"):
            _number(d["edit"][key])
        for key in ("silence_db", "silence_min", "loudness_tolerance", "clip_spread", "lra_max", "snr_min"):
            _number(d["check"][key])
        for key in ("sample_rate", "channels"):
            if type(d["output"][key]) is not int or not 0 < d["output"][key]:
                raise ValueError("Expected a positive integer.")
        if not -70 <= _number(d["output"]["loudness"]) <= -5:
            raise ValueError("Invalid loudness target.")
        bitrate = d["output"]["bitrate"]
        if type(bitrate) not in (int, float, str) or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?[kKmM]?", str(bitrate)) or float(str(bitrate).rstrip("kKmM")) <= 0:
            raise ValueError("Invalid bitrate.")
    except (ValueError, TypeError, AttributeError, KeyError, OverflowError, RecursionError, yaml.YAMLError):
        # Do not echo the arbitrary YAML, which may contain private names or accidental credentials.
        raise i18n.Invalid("err.format_yaml") from None


@format_cli.command("save")
def save(format_id: str, source: Path, as_json: Json = False):
    """Save {yaml, revision} from a JSON file or stdin (-); null revision means create only."""
    payload = _payload(source)
    text, revision = payload.get("yaml"), payload.get("revision")
    if "revision" not in payload or not isinstance(text, str) or (revision is not None and not isinstance(revision, str)):
        raise ValueError("Expected YAML and revision.")
    if len(text.encode("utf-8")) > MAX_FORMAT_BYTES:
        raise i18n.Invalid("err.format_size")
    # The directory lock coordinates both native CLI writers and web format creates.
    # Read, compare, validate and publish while it is held. External editors that
    # do not use this lock are detected if their change occurs before publication.
    with config.formats_write_lock():
        path = _path(format_id)
        if revision is None and path.exists():
            raise FileExistsError(path)
        previous = _text(path) if path.exists() else None
        if revision is not None and (previous is None or revision != _revision(previous)):
            raise i18n.Invalid("err.format_conflict")
        _validate(path, text, previous)
        if path.is_symlink() or (previous is not None and (not path.exists() or _revision(_text(path)) != revision)):
            raise i18n.Invalid("err.format_conflict")
        config.publish_format(path, text, replace=previous is not None)
    emit(_record(format_id, text), compact=as_json)


def instruction_record(feature: str, snapshot: dict | None = None):
    if feature not in prompts.DEFAULTS:
        raise i18n.Invalid("err.ai_prompts_unknown", feature=feature, choices=", ".join(prompts.DEFAULTS), max=prompts.MAX_LENGTH)
    custom = (settings.load() if snapshot is None else snapshot)["ai_prompts"]
    value = custom.get(feature) if isinstance(custom, dict) else None
    effective = value if prompts.problem(feature, value) is None else prompts.DEFAULTS[feature]
    return {"feature": feature, "instruction": effective, "default": prompts.DEFAULTS[feature],
            "custom": value is not None and prompts.problem(feature, value) is None,
            "revision": _revision(json.dumps(value, sort_keys=True, ensure_ascii=False))}


def instruction(feature: str, as_json: Json = False):
    """Read the effective, built-in and custom state of one AI instruction."""
    emit(instruction_record(feature), compact=as_json)


def save_instruction(feature: str, source: Path, as_json: Json = False):
    """Update just one AI instruction from {instruction, revision}; null restores the built-in default."""
    data = _payload(source)
    if "instruction" not in data:
        raise ValueError("Expected instruction.")

    def mutate(snapshot):
        record = instruction_record(feature, snapshot)
        if data.get("revision") != record["revision"]:
            raise i18n.Invalid("err.instruction_conflict")
        custom = snapshot["ai_prompts"]
        if custom is not None and not isinstance(custom, dict):
            raise i18n.Invalid("err.ai_prompts_obj")
        changed = dict(custom or {})
        changed[feature] = data["instruction"]
        return {"ai_prompts": changed}

    saved = settings.update(mutate)
    emit(instruction_record(feature, saved), compact=as_json)
