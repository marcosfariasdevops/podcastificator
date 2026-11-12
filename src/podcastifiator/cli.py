from __future__ import annotations

from pathlib import Path

import typer
from rich.console import Console

from .config import FORMATS_DIR, load_format
from .episode import Episode

app = typer.Typer(no_args_is_help=True, add_completion=False, help="Raw clips in, edited podcast out.")
con = Console()


def _warn(msgs):
    for m in msgs:
        con.print(f"[yellow]! {m}[/]")


@app.command()
def formats():
    """List show formats in formats/."""
    for f in sorted(FORMATS_DIR.glob("*.yaml")):
        fmt = load_format(f)
        con.print(f"[bold]{f.stem}[/]  {fmt.name}  max {fmt.max_duration}s")


@app.command()
def new(
    episode: Path = typer.Argument(..., help="Episode folder to create, e.g. episodes/bdc-2026-11-06"),
    sources: list[Path] = typer.Argument(..., help="Raw audio files or a folder of them"),
    format: str = typer.Option(..., "--format", "-f", help="Format name from formats/"),
    title: str = typer.Option(None, help="Episode title"),
):
    """Create an episode folder and copy the raw files into it."""
    ep = Episode.create(episode, format, sources, title)
    clips, warnings = ep.clips()
    for c in clips:
        con.print(f"  {c.id:>6}  {c.speaker:<8} {c.src.name}")
    _warn(warnings)
    con.print(f"next: [bold]podcastifiator prepare {episode}[/]")


@app.command()
def prepare(
    episode: Path,
    rebuild: bool = typer.Option(False, help="Redo enhance/transcribe even for clips that are up to date"),
    reset_edit: bool = typer.Option(False, help="Overwrite edit.md with a fresh transcript (loses your edits)"),
):
    """Clean up audio, transcribe, and write edit.md with suggested cuts. Only stale clips are redone."""
    ep = Episode.open(episode)
    _warn(ep.prepare(log=lambda m: con.print(f"[dim]{m}[/]"), rebuild=rebuild, reset_edit=reset_edit))
    con.print(f"edit [bold]{ep.edit_md}[/] (or [bold]podcastifiator edit {episode}[/]), then: "
              f"[bold]podcastifiator render {episode}[/]")


@app.command()
def edit(
    episode: Path,
    port: int = typer.Option(8765, help="Local port for the page"),
    browser: bool = typer.Option(True, help="Open the page in a browser"),
):
    """Pick cuts in a web page: strike words, drop or reorder clips, listen as edited. Save writes edit.md."""
    import webbrowser

    from .webui import Editor, server

    editor = Editor.open(Episode.open(episode))
    editor.state()  # a broken edit.md fails here, not in the page
    srv = server(editor, port)
    url = f"http://localhost:{srv.server_address[1]}/"
    con.print(f"editing [bold]{episode}[/] at [bold]{url}[/]  (Ctrl+C to stop)")
    if browser:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        con.print(f"stopped. next: [bold]podcastifiator render {episode}[/]")


def _mmss(s: float) -> str:
    return f"{int(s // 60)}:{int(s % 60):02d}"


@app.command()
def render(
    episode: Path,
    out: Path = typer.Option(None, help="Output file (default: the next version in out/, e.g. <episode>-v3.mp3)"),
    dry_run: bool = typer.Option(False, help="Only show what edit.md keeps and the episode length"),
):
    """Apply edit.md and write the finished episode."""
    ep = Episode.open(episode)
    if dry_run:
        cut = ep.plan()
        for p in cut.pieces:
            con.print(f"  {p.source.name:<24} {len(p.spans):>3} spans  {_mmss(p.duration)}")
        _warn(cut.notes)
        con.print(f"total {_mmss(cut.duration)}")
        return
    path, dur, notes = ep.render(out, log=lambda m: con.print(f"[dim]{m}[/]"))
    _warn(notes)
    con.print(f"[green]wrote {path}[/]  {_mmss(dur)}")


@app.command()
def check(episode: Path, out: Path = typer.Option(None, help="Rendered file to check (default: the newest in out/)")):
    """Look for clipping, dropouts, mismatched clip levels, dead air and off-target loudness."""
    notes = Episode.open(episode).check(out)
    _warn(notes)
    if not notes:
        con.print("[green]no problems found[/]")


def main():
    app()
