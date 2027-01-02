from __future__ import annotations

import signal
import sys
from importlib.metadata import version
from pathlib import Path

import typer
from rich.console import Console

from . import cli_edit, cli_format, cli_setup
from .config import formats_dir, load_format
from .editdoc import mmss, parse_mmss
from . import audio, autoorder, localai, protocol
from .episode import Episode, expand_sources
from .prepared import StaleClip
from .split import free_numbers, gaps, pauses, piece_count, plan, seconds, sub_ids

app = typer.Typer(cls=protocol.Root, no_args_is_help=True, add_completion=False, help="Raw clips in, edited podcast out.")
con = Console()
app.add_typer(cli_setup.model, name="model")
app.add_typer(cli_setup.ai, name="ai")
app.add_typer(cli_setup.config, name="config")
app.add_typer(cli_format.format_cli, name="format")
app.command()(cli_setup.doctor)



def _version(value: bool):
    if value:
        con.print(f"podcastificator {version('podcastificator')}", highlight=False)
        raise typer.Exit()


@app.callback()
def _root(
    show_version: bool = typer.Option(False, "--version", callback=_version, is_eager=True,
                                      help="Print the version and exit."),
):
    """Raw clips in, edited podcast out."""


def episodes_root(root: Path | None) -> tuple[Path, str | None]:
    """The episodes folder (created) and what fixed it: the argument, else PODCASTIFICATOR_EPISODES, else the one
    chosen in Settings, else ./episodes in a checkout, else Music/Podcastificator."""
    from . import settings

    fixed = settings.COMMAND_LINE if root else settings.overridden("episodes")
    chosen = root or settings.episodes()
    try:
        chosen.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        if fixed:
            raise
        # the folder chosen in Settings is gone (an unplugged disk, a revoked portal grant): fall back to the default
        con.print(f"[yellow]! cannot use {chosen} ({e.strerror}); using {settings.default_episodes()}[/]", highlight=False)
        chosen = settings.default_episodes()
        chosen.mkdir(parents=True, exist_ok=True)
    return chosen, fixed


def _warn(msgs):
    for m in msgs:
        con.print(f"[yellow]! {m}[/]")


project = cli_edit.project
app.add_typer(cli_edit.clip, name="clip")
app.add_typer(cli_edit.edit, name="edit")
app.add_typer(project, name="project")


@project.command("list")
def list_projects(
    root: Path | None = typer.Option(None, "--root", file_okay=False, help="Override the episodes folder."),
    as_json: bool = typer.Option(False, "--json", help="Print one JSON document for other programs."),
):
    """List projects, newest metadata first."""
    from . import projects, settings

    folder = root or settings.episodes()
    rows = projects.list_projects(folder)
    if as_json:
        protocol.emit({"projects": rows})
    elif not rows:
        typer.echo("No projects found.")
    else:
        for row in rows:
            status = row["error"] if "error" in row else row["stage"]
            typer.echo(f"{row['name']}\t{status}\t{row['title']}")


@app.command()
def formats(as_json: bool = typer.Option(False, "--json")):
    """List the show formats (~/.config/podcastificator/formats, or $PODCASTIFICATOR_FORMATS)."""
    rows = [(f.stem, load_format(f)) for f in sorted(formats_dir().glob("*.yaml"))]
    if as_json:
        return protocol.emit({"formats": [{"id": stem, "title": fmt.name} for stem, fmt in rows]})
    for stem, fmt in rows:
        con.print(f"[bold]{stem}[/]  {fmt.name}  max {fmt.max_duration}s")


@app.command()
def new(
    episode: Path = typer.Argument(..., help="Episode folder to create, e.g. episodes/bdc-2026-11-06"),
    sources: list[Path] = typer.Argument(..., help="Raw audio files or a folder of them"),
    format: str = typer.Option(..., "--format", "-f", help="Format name (see podcastificator formats)"),
    title: str = typer.Option(None, help="Episode title"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Only show the order and names new would use"),
):
    """Create an episode folder, copy the raw files into it and name them NNN_Speaker in play order."""
    if dry_run:
        files, skipped = expand_sources(sources)
        auto = autoorder.plan(files, load_format(format))
        _show_order(auto)
        _warn(skipped + auto.warnings)
        return
    ep = Episode.create(episode, format, sources, title)
    clips, warnings = ep.clips()
    if ep.auto_order:
        _show_order(ep.auto)
    else:
        for c in clips:
            con.print(f"  {c.id:>6}  {c.speaker:<8} {c.src.name}")
    _warn(ep.auto.warnings + warnings)
    con.print(f"next: [bold]podcastificator prepare {episode}[/]")


def _show_order(auto):
    for p in auto.placements:
        con.print(f"  {p.clip_id:>6}  {p.speaker:<8} {p.target_name():<16} ← {p.original}  [{p.method}]",
                  markup=False, highlight=False)


def _check_output(events, as_json, cancel_file):
    if events and as_json:
        raise typer.BadParameter("Choose either --events or --json")
    if cancel_file and not (events or as_json):
        raise typer.BadParameter("--cancel-file requires --events or --json")


@app.command()
def prepare(
    episode: Path,
    rebuild: bool = typer.Option(False, help="Redo enhance/transcribe even for clips that are up to date"),
    reset_edit: bool = typer.Option(False, help="Overwrite edit.md with a fresh transcript (loses your edits)"),
    events: bool = typer.Option(False, "--events", help="Stream versioned NDJSON events."),
    as_json: bool = typer.Option(False, "--json", help="Print a single versioned JSON result."),
    cancel_file: Path | None = typer.Option(None, "--cancel-file", help="Stop safely when this file appears."),
):
    """Clean up audio, transcribe, and write edit.md with suggested cuts. Only stale clips are redone."""
    _check_output(events, as_json, cancel_file)
    if events or as_json:
        def work(log):
            ep = Episode.open(episode)
            notes = ep.prepare(log=log, rebuild=rebuild, reset_edit=reset_edit)
            return {"edit": ep.edit_md, "warnings": notes}
        return protocol.run("prepare", work, events, cancel_file)
    ep = Episode.open(episode)
    notes = ep.prepare(log=lambda m: con.print(f"[dim]{m}[/]"), rebuild=rebuild, reset_edit=reset_edit)
    _warn(notes)
    con.print(f"edit [bold]{ep.edit_md}[/] (or [bold]podcastificator edit {episode}[/]), then: "
              f"[bold]podcastificator render {episode}[/]")


@cli_edit.edit.command("open")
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
        con.print(f"stopped. next: [bold]podcastificator render {episode}[/]")


@app.command()
def web(
    root: Path = typer.Argument(None, help="Folder holding the episodes (default: the one chosen in Settings, "
                                           "else Music/Podcastificator)", show_default=False),
    port: int = typer.Option(8765, help="Local port for the page"),
    browser: bool = typer.Option(True, help="Open the page in a browser"),
):
    """Every project on one page: create one, add its audio, prepare, edit and export it."""
    import webbrowser

    from .webui import Workspace, server

    root, fixed = episodes_root(root)
    srv = server(port=port, ws=Workspace(root, fixed=fixed))
    url = f"http://localhost:{srv.server_address[1]}/"
    con.print(f"projects in [bold]{root}[/] at [bold]{url}[/]  (Ctrl+C to stop)")
    if browser:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        con.print("stopped")


@app.command("app")
def app_window(
    root: Path = typer.Argument(None, help="Folder holding the episodes (default: the one chosen in Settings, "
                                           "else Music/Podcastificator)", show_default=False),
):
    """The web UI in its own window (GTK 4 and libadwaita, as the Flatpak runs it); closing it stops the server."""
    from . import desktop

    root, fixed = episodes_root(root)
    desktop.run(root, fixed=fixed)


@app.command()
def render(
    episode: Path,
    out: Path = typer.Option(None, help="Output file (default: the next version in out/, e.g. <episode>-v3.mp3)"),
    dry_run: bool = typer.Option(False, help="Only show what edit.md keeps and the episode length"),
    fix: Path = typer.Option(None, "--fix", help="An earlier render: play its cut list again, auto-fixed, as a new version"),
    speed_to_fit: bool = typer.Option(False, "--speed-to-fit",
                                      help="Over max_duration, speed the slowest-paced clips up to fit (to edit.max_speedup)"),
    target: str = typer.Option(None, "--target", metavar="MM:SS",
                               help="With --speed-to-fit, the length to aim for (default: max_duration; may be above it)"),
    events: bool = typer.Option(False, "--events", help="Stream versioned NDJSON events."),
    as_json: bool = typer.Option(False, "--json", help="Print a single versioned JSON result."),
    cancel_file: Path | None = typer.Option(None, "--cancel-file", help="Stop safely when this file appears."),
):
    """Apply edit.md and write the finished episode."""
    if target and not speed_to_fit:
        raise typer.BadParameter("--target needs --speed-to-fit")
    try:
        goal = parse_mmss(target) if target else None
    except ValueError as e:
        raise typer.BadParameter(str(e), param_hint="--target") from None
    _check_output(events, as_json, cancel_file)
    if events or as_json:
        def work(log):
            ep = Episode.open(episode)
            if dry_run:
                cut = ep.plan(speed=speed_to_fit, target=goal)
                return {"duration": cut.duration, "warnings": cut.notes}
            path, dur, notes, score = ep.render(out, log=log, fix_of=fix, speed=speed_to_fit, target=goal)
            return {"path": path, "duration": dur, "warnings": notes, "score": score}
        return protocol.run("render", work, events, cancel_file)
    ep = Episode.open(episode)
    if dry_run:
        cut = ep.plan(speed=speed_to_fit, target=goal)
        for p in cut.pieces:
            sped = f"  ×{p.speed:.2f}" if p.speed > 1 else ""
            con.print(f"  {p.source.name:<24} {len(p.spans):>3} spans  {mmss(p.duration)}{sped}")
        _warn(cut.notes)
        con.print(f"total {mmss(cut.duration)}")
        return
    path, dur, notes, sc = ep.render(out, log=lambda m: con.print(f"[dim]{m}[/]"), fix_of=fix, speed=speed_to_fit, target=goal)
    _warn(notes)
    con.print(f"[green]wrote {path}[/]  {mmss(dur)}")
    _score(sc)


def _score(sc: dict | None):
    if not sc:
        return
    colour = "green" if sc["overall"] >= 75 else "yellow" if sc["overall"] >= 50 else "red"
    con.print(f"score [bold {colour}]{sc['overall']}[/] ({sc['grade']})  audio {sc['audio']} · edit {sc['edit']}")
    for m in sc["metrics"]:
        if m["score"] < 100:
            con.print(f"  [dim]{m['score']:>3}  {m['label']}: {m['shown']}[/]", highlight=False)


@app.command()
def check(episode: Path, as_json: bool = typer.Option(False, "--json"), out: Path = typer.Option(None, help="Rendered file to check (default: the newest in out/)")):
    """Look for clipping, dropouts, noise, mismatched clip levels, dead air, cuts on speech, fillers and
    off-target loudness, then score the render."""
    notes, sc = Episode.open(episode).check(out)
    if as_json:
        return protocol.emit({"warnings": notes, "score": sc})
    _warn(notes)
    if not notes:
        con.print("[green]no problems found[/]")
    _score(sc)


@app.command()
def split(
    episode: Path,
    clip_id: str = typer.Argument(..., help="Number of the long clip, e.g. 002"),
    pieces: int = typer.Option(None, "--pieces", help="How many pieces to cut it into"),
    at: list[str] = typer.Option(None, "--at", help="Cut at this time, m:ss or seconds (repeat for more cuts)"),
    fill: bool | None = typer.Option(None, "--fill/--no-fill",
                                     help="Name the pieces to fill the numbering gaps, or NNN.1, NNN.2, ..."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Show the plan and write nothing"),
):
    """Cut one long clip (say, a guest's answers in one file) into pieces, named to fill the gaps between the other
    clips. The original moves to raw/original/. Then prepare."""
    ep = Episode.open(episode)
    clips, _ = ep.clips()
    source = next((c for c in clips if c.id == clip_id), None)
    if source is None:
        raise ValueError(f"no clip {clip_id} in {ep.raw}")
    cuts = [seconds(t) for t in at] if at else None
    if fill is None and free_numbers(clips, source):
        n = piece_count(clips, source, pieces=pieces, at=cuts, fill=True)
        fill = typer.confirm(f"Name the pieces {', '.join(gaps(clips, source, n))} to fill the gaps between the "
                             f"other clips? (no: {', '.join(sub_ids(source, n))})", default=True)
        if pieces is None and cuts is None:
            pieces = n   # the count the question offered, either way
    fill = bool(fill)
    duration = audio.duration(source.src)
    sp = plan(source, clips, duration, pauses(source.src) if cuts is None else [],
              pieces=pieces, at=cuts, fill=fill)
    con.print(f"{source.src.name}: {mmss(duration)} into {len(sp.pieces)} pieces", highlight=False)
    for p in sp.pieces:
        con.print(f"  {sp.name(p):<18} {mmss(p.start)}–{mmss(p.end)}  {p.end - p.start:6.1f}s",
                  markup=False, highlight=False)
    if dry_run:
        return
    written = ep.split(sp)
    con.print(f"[green]wrote {len(written)} pieces; {source.src.name} is kept in {ep.raw / 'original'}[/]")
    if ep.edit_md.exists():
        con.print(f"next: [bold]podcastificator prepare --reset-edit {episode}[/] (edit.md still lists the old clip)")
    else:
        con.print(f"next: [bold]podcastificator prepare {episode}[/]")


def _exit_on_signals():
    """kill or a closed terminal exits like Ctrl+C does, so atexit stops our own ollama serve (localai.stop)."""
    for name in ("SIGTERM", "SIGHUP"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), lambda *a: sys.exit(0))


def main():
    """Expected failures (a stale clip, a broken edit.md or format, a file in the way) print one red line."""
    _exit_on_signals()
    if not set(sys.argv[1:]) & {"--version", "--events", "--json", "--help"} and sys.argv[1:2] not in (["project"], ["clip"], ["edit"], ["model"], ["ai"], ["config"], ["format"], ["doctor"]):
        localai.first_run(typer.confirm, con.print)
    try:
        app()
    except (ValueError, FileNotFoundError, FileExistsError, StaleClip) as e:
        con.print(f"[red]{e}[/]", highlight=False, soft_wrap=True)
        raise SystemExit(1)
