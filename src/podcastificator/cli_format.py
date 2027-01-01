"""Native configuration: retain the existing YAML and settings.json formats."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path

import typer
import yaml

from . import config, i18n, prompts, settings
from .cli_edit import Json
from .protocol import emit

format_cli = typer.Typer(no_args_is_help=True, help="Read and edit show-format YAML.")
MAX_FORMAT_BYTES = 1024 * 1024


def _revision(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _path(format_id: str) -> Path:
    # Never accept a caller-provided path, and do not follow links at write time.
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", format_id) or len(format_id) > 128:
        raise i18n.Invalid("err.format_id")
    path = config.formats_dir() / (format_id + ".yaml")
    if path.is_symlink():
        raise i18n.Invalid("err.format_id")
    return path


def _text(path: Path) -> str:
    with path.open("rb") as stream:
        raw = stream.read(MAX_FORMAT_BYTES + 1)
    if len(raw) > MAX_FORMAT_BYTES:
        raise i18n.Invalid("err.format_size")
    return raw.decode("utf-8")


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


def _validate(path: Path, text: str):
    try:
        data = yaml.safe_load(text)
        if not isinstance(data, dict):
            raise ValueError("Expected a mapping.")
        d = config._merge(config.DEFAULTS, data, "")
        fmt = config._build(path, d)
        if not isinstance(fmt.name, str) or not fmt.name.strip() or not isinstance(fmt.language, str) or not fmt.language.strip():
            raise ValueError("Name and language must be text.")
        if not isinstance(fmt.vocabulary, str) or not isinstance(fmt.transcription.model, str) or not fmt.transcription.model.strip():
            raise ValueError("Vocabulary and model must be text.")
    except (ValueError, TypeError, AttributeError, KeyError, OverflowError, yaml.YAMLError):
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
    path = _path(format_id)
    _validate(path, text)
    if revision is None and path.exists():
        raise FileExistsError(path)
    if revision is not None and (not path.exists() or revision != _revision(_text(path))):
        raise i18n.Invalid("err.format_conflict")
    # Write the entire validated document before making it visible. Exclusive create
    # never replaces an existing format; editing checks the revision again before replace.
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".format-", delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(text.encode("utf-8"))
        except BaseException:
            stream.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        if revision is None:
            os.link(tmp, path)
        else:
            if path.is_symlink() or not path.exists() or revision != _revision(_text(path)):
                raise i18n.Invalid("err.format_conflict")
            os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    emit(_record(format_id, text), compact=as_json)


def instruction_record(feature: str):
    if feature not in prompts.DEFAULTS:
        raise i18n.Invalid("err.ai_prompts_unknown", feature=feature, choices=", ".join(prompts.DEFAULTS), max=prompts.MAX_LENGTH)
    custom = settings.load()["ai_prompts"]
    value = custom.get(feature) if isinstance(custom, dict) else None
    effective = settings.ai_prompt(feature)
    return {"feature": feature, "instruction": effective, "default": prompts.DEFAULTS[feature],
            "custom": value is not None and prompts.problem(feature, value) is None,
            "revision": _revision(json.dumps(value, sort_keys=True, ensure_ascii=False))}


def instruction(feature: str, as_json: Json = False):
    """Read the effective, built-in and custom state of one AI instruction."""
    emit(instruction_record(feature), compact=as_json)


def save_instruction(feature: str, source: Path, as_json: Json = False):
    """Update just one AI instruction from {instruction, revision}; null restores the built-in default."""
    record = instruction_record(feature)
    data = _payload(source)
    if data.get("revision") != record["revision"]:
        raise i18n.Invalid("err.instruction_conflict")
    if "instruction" not in data:
        raise ValueError("Expected instruction.")
    custom = settings.load()["ai_prompts"]
    if custom is not None and not isinstance(custom, dict):
        raise i18n.Invalid("err.ai_prompts_obj")
    changed = dict(custom or {})
    changed[feature] = data["instruction"]
    settings.save({"ai_prompts": changed})
    emit(instruction_record(feature), compact=as_json)
