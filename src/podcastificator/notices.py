"""Notices: what a job that ended tells the app window, so it can notify while the window is in the background.

A job (prepare, export, render, check, an AI job) ends in a thread of the web server. It calls publish(); when the
window has attached to BUS (the app window does, a plain `podcastificator web` does not) and the Settings switch
"notifications" is on, a Notice waits in the queue until the window drains it on its own thread and decides, by its
focus, whether to show it. A notice carries the project's folder name, so a click can open that episode.
"""

from __future__ import annotations

import queue
from dataclasses import dataclass

from . import i18n, settings

# The English labels; describe() words them through the catalogue (notice.kind.<kind>).
KINDS = {"prepare": "Prepare", "export": "Export", "render": "Render", "fix": "Fix", "check": "Check",
         "order": "Order check", "retakes": "Retakes search", "fitcuts": "Cuts to fit", "eptext": "Episode text",
         "names": "Names search", "review": "Transcript review", "topics": "Split by topic", "fillers": "Filler search"}


@dataclass(frozen=True)
class Notice:
    project: str | None   # the project's folder name, as the page's URL hash names it; None without a workspace
    title: str
    body: str
    ok: bool
    editor: bool = False   # the job ran in the project's editor page (/p/<name>/), which alone shows its result


def _score(result) -> str:
    sc = (result or {}).get("score")
    overall = sc.get("overall") if isinstance(sc, dict) else sc
    return i18n.t("notice.score", n=f"{overall:g}") if isinstance(overall, (int, float)) and not isinstance(overall, bool) else ""


def describe(kind: str, project: str | None, result: dict | None, error: str | None) -> tuple[str, str, bool]:
    """(title, body, ok) for a job that ended: its result (done, the score, the file) or its error."""
    what = i18n.t(f"notice.kind.{kind}") if kind in KINDS else kind.capitalize()
    if error:
        return i18n.t("notice.failed", what=what), f"{project}: {error}" if project else error, False
    detail = " - ".join(x for x in (_score(result), (result or {}).get("name") or "") if x)
    return i18n.t("notice.done", what=what), f"{project}: {detail}" if project and detail else project or detail, True


class Bus:
    """The notices waiting for the window. Off (publish drops them) until the window attaches."""

    def __init__(self) -> None:
        self.attached = False
        self._q: queue.SimpleQueue[Notice] = queue.SimpleQueue()

    def publish(self, kind: str, project: str | None, result: dict | None = None, error: str | None = None,
                editor: bool = False) -> None:
        if self.attached and settings.get("notifications"):
            self._q.put(Notice(project, *describe(kind, project, result, error), editor))

    def drain(self) -> list[Notice]:
        out = []
        while True:
            try:
                out.append(self._q.get_nowait())
            except queue.Empty:
                return out


BUS = Bus()
