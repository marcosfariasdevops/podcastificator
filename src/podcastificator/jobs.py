"""Single-operation background jobs for editor and library clients."""

from __future__ import annotations

import contextvars
from contextlib import contextmanager
import threading
from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4
from weakref import WeakValueDictionary

from . import i18n


class Cancelled(Exception):
    pass


_active = contextvars.ContextVar("active_job", default=None)
_locks = WeakValueDictionary()
_registry_lock = threading.Lock()


def episode_lock(path: Path) -> threading.Lock:
    """Editors in this process share a writer lock even when opened independently."""
    key = path.resolve()
    with _registry_lock:
        return _locks.setdefault(key, threading.Lock())


@contextmanager
def cancellable(requested):
    """Use the same safe points for a foreground process as for background jobs."""
    token = _foreground.set(requested)
    try:
        checkpoint()
        yield
        checkpoint()
    finally:
        _foreground.reset(token)


_foreground = contextvars.ContextVar("foreground_cancel", default=None)


def checkpoint(*, final: bool = False) -> None:
    """Stop at a safe boundary. Close cancellation before publishing durable output."""
    if requested := _foreground.get():
        if requested():
            raise Cancelled
        if final:
            _foreground.set(None)
    job = _active.get()
    if job is not None:
        with job._guard:
            if job._requested:
                raise Cancelled
            if final:
                job._accepting = False


@dataclass
class Job:
    id: int
    kind: str
    log: list[str] = field(default_factory=list)
    result: dict | None = None
    error: str | None = None
    done: bool = False
    cancelled: bool = False
    token: str = field(default_factory=lambda: uuid4().hex, init=False)
    _requested: bool = field(default=False, init=False)
    _accepting: bool = field(default=True, init=False)
    _guard: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)

    def dump(self) -> dict:
        with self._guard:
            return {"id": self.id, "token": self.token, "kind": self.kind, "log": self.log[-200:], "result": self.result,
                    "error": self.error, "done": self.done, "cancelled": self.cancelled,
                    "cancelling": self._requested and not self.done,
                    "cancellable": self._accepting and not self._requested and not self.done}

    def cancel(self) -> bool:
        """Request a stop at the next checkpoint. False once final publication starts."""
        with self._guard:
            if self.done or not self._accepting:
                return False
            self._requested = True
            return True

    def _report(self, message: str) -> None:
        # A clip rebuild reports progress while its transcript cache is incomplete.
        # Only the worker knows when it is safe to interrupt.
        with self._guard:
            self.log.append(message)

    def start(self, work, lock: threading.Lock, *, invalidate=None, on_done=None) -> dict:
        """Take ownership of an acquired lock. Preserve the caller's translation context."""
        def run():
            token = _active.set(self)
            result = error = None
            try:
                checkpoint()
                result = work(self._report)
            except Cancelled:
                pass
            except Exception as exc:
                error = i18n.message(exc) or type(exc).__name__
            finally:
                _active.reset(token)
                if invalidate:
                    try:
                        invalidate()
                    except Exception as exc:
                        error = i18n.message(exc) or type(exc).__name__
                with self._guard:
                    self.cancelled = self._requested and error is None
                    self.result = None if self.cancelled else result
                    self.error = i18n.t("err.job_cancelled") if self.cancelled else error
                    self.done = True
                    lock.release()
                if on_done:
                    on_done(self)

        try:
            threading.Thread(target=contextvars.copy_context().run, args=(run,), daemon=True).start()
        except BaseException:
            with self._guard:
                self.done = True
                lock.release()
            raise
        return self.dump()
