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
        con.print(f"[bold]{f.stem}[/]  {fmt.name}  max {fmt['max_duration']}s")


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
def prepare(episode: Path, force: bool = typer.Option(False, help="Redo enhance/transcribe and overwrite edit.md")):
    """Clean up audio, transcribe, and write edit.md with suggested cuts."""
    ep = Episode.open(episode)
    _warn(ep.prepare(log=lambda m: con.print(f"[dim]{m}[/]"), force=force))
    con.print(f"edit [bold]{ep.edit_md}[/], then: [bold]podcastifiator render {episode}[/]")


@app.command()
def render(episode: Path, out: Path = typer.Option(None, help="Output file")):
    """Apply edit.md and write the finished episode."""
    ep = Episode.open(episode)
    path, dur, notes = ep.render(out, log=lambda m: con.print(f"[dim]{m}[/]"))
    _warn(notes)
    con.print(f"[green]wrote {path}[/]  {int(dur // 60)}:{int(dur % 60):02d}")


def main():
    app()
