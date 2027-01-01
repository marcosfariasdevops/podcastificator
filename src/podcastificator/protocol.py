"""Version 1 of the terminal protocol used by native clients."""

from __future__ import annotations

import contextlib
import json
import math
import os
import signal
import sys
from pathlib import Path

import typer
from typer.core import TyperGroup
from typer.exceptions import TyperException

from . import aiprovider, i18n, jobs, localai


_DIAGNOSTICS = {"message", "warnings", "notes", "logs"}


def _clean(value, secrets, redact=False):
    if isinstance(value, dict):
        return {k: _clean(v, secrets, redact or k in _DIAGNOSTICS) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [_clean(v, secrets, redact) for v in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, (str, Path)):
        value = str(value)
        if redact:
            for key in secrets:
                value = value.replace(key, "[redacted]")
    return value


def emit(data, *, compact=True, stream=None):
    """Write exactly one complete JSON record, including when output is piped."""
    secrets = {os.getenv("HF_TOKEN")}
    saved = aiprovider.load().get("keys") or {}
    if isinstance(saved, dict):
        secrets.update(key for key in saved.values() if isinstance(key, str))
    for provider in aiprovider.CLOUD:
        secrets.add(os.getenv(aiprovider.ENV_KEY[provider]))
    record = _clean({"version": 1, **data}, sorted(filter(None, secrets), key=len, reverse=True))
    print(json.dumps(record, allow_nan=False, indent=None if compact else 2), file=stream or sys.stdout, flush=True)


def failure(exc, *, events=False, task=None):
    code, message, status = "failed", "Operation failed.", 1
    if isinstance(exc, TyperException):
        code, message, status = "usage", "Invalid arguments. See --help.", 2
    elif isinstance(exc, i18n.Coded):
        code = exc.key
        message = i18n.message(exc)
    elif isinstance(exc, FileNotFoundError):
        code, message = "not_found", "File or directory not found."
    elif isinstance(exc, FileExistsError):
        code, message = "already_exists", "Destination already exists."
    elif isinstance(exc, (ValueError, KeyError, TypeError)):
        code, message = "invalid_input", "Invalid input."
    elif isinstance(exc, PermissionError):
        code, message = "permission_denied", "Permission denied."
    data = {"error": {"code": code, "message": message}}
    if events:
        data.update(event="failed", task=task)
    emit(data)
    return status


class Root(TyperGroup):
    """Catch parser errors before Typer turns them into terminal markup."""
    def main(self, args=None, **kwargs):
        argv = list(sys.argv[1:] if args is None else args)
        if argv[:1] == ["edit"] and len(argv) > 1 and argv[1] not in {
            "open", "show", "preview", "apply", "undo", "restore", "listen", "--help"
        }:
            argv.insert(1, "open")  # preserve edit EPISODE [--port ...]
        args_before_separator = argv[:argv.index("--")] if "--" in argv else argv
        events = "--events" in args_before_separator
        setup = argv[:1] in (["ai"], ["model"], ["config"], ["format"], ["doctor"])
        if not (events or "--json" in args_before_separator or setup) or "--help" in args_before_separator:
            return super().main(args=argv, **kwargs)
        standalone = kwargs.pop("standalone_mode", True)
        try:
            status = super().main(args=argv, standalone_mode=False, **kwargs) or 0
        except Exception as exc:
            status = failure(exc, events=events, task=argv[0] if argv else None)
        if standalone:
            raise SystemExit(status)
        return status


def run(task, work, events, cancel_file):
    """Run inline so subprocess.run waits for its children, including during cancellation."""
    interrupted = False

    def interrupt(*_):
        nonlocal interrupted
        interrupted = True

    def requested():
        return interrupted or (cancel_file is not None and cancel_file.exists())

    stream = sys.stdout

    def send(event, **fields):
        emit({"event": event, "task": task, **fields}, stream=stream)

    def progress(message):
        if events:
            send("progress", stage=getattr(message, "key", "log"), message=str(message))

    with contextlib.ExitStack() as stack:
        for name in ("SIGINT", "SIGTERM", "SIGBREAK", "SIGHUP"):
            if sig := getattr(signal, name, None):
                previous = signal.signal(sig, interrupt)
                stack.callback(signal.signal, sig, previous)
        stack.callback(localai.stop)
        if events:
            send("started")
        try:
            with jobs.cancellable(requested):
                result = work(progress)
        except jobs.Cancelled:
            if events:
                send("cancelled")
            else:
                emit({"error": {"code": "cancelled", "message": "Operation cancelled."}})
            raise typer.Exit(130) from None
        if events:
            send("completed", result=result)
        else:
            emit(result)
