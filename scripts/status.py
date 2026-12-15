#!/usr/bin/env python3
"""Is the dev stack up? Web UI on 8765, the program's own `ollama serve` (dynamic port) and its model.
No database exists in this project (episodes are files under episodes/). Exit 0 all up, 3 otherwise, with `next:`."""
import json, os, sys, urllib.request
from pathlib import Path

PORT = os.environ.get("PORT", "8765")


def saved():
    """settings.json, where Settings → AI → Local AI keeps the instance and the model; {} when missing."""
    f = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "podcastificator" / "settings.json"
    try:
        return json.loads(f.read_text())
    except (OSError, ValueError):
        return {}


MODEL = os.environ.get("PODCASTIFICATOR_LLM") or saved().get("ollama_model") or "llama3.2:3b"


def get(url):
    try:
        with urllib.request.urlopen(url, timeout=3) as r:
            return r.read()
    except OSError:
        return None


def ollama_hosts():
    """Hosts of running `ollama serve` processes: PODCASTIFICATOR_OLLAMA, else OLLAMA_HOST read from /proc (own processes only)."""
    if os.environ.get("PODCASTIFICATOR_OLLAMA"):
        return [os.environ["PODCASTIFICATOR_OLLAMA"]]
    if (chosen := saved().get("ollama")) and chosen != "own":   # chosen in Settings: the system's or a URL
        return ["http://127.0.0.1:11434" if chosen == "system" else chosen]
    hosts = []
    for p in Path("/proc").glob("[0-9]*"):
        try:
            if not (p / "cmdline").read_bytes().replace(b"\0", b" ").strip().endswith(b"ollama serve"):
                continue
            for kv in (p / "environ").read_bytes().split(b"\0"):
                if kv.startswith(b"OLLAMA_HOST="):
                    hosts.append("http://" + kv[12:].decode().split("://")[-1])
        except OSError:
            pass
    return hosts


problems = []  # (what, next)
if get(f"http://localhost:{PORT}/") is None:
    problems.append((f"web UI: not answering on {PORT}", "uv run podcastificator web --no-browser   # foreground; run it in the background"))
else:
    print(f"web UI: up on {PORT}")
print("db: none (episodes are files under episodes/)")

hosts = ollama_hosts()
if not hosts:
    problems.append(("ollama: no podcastificator-owned `ollama serve` running (started on demand by web/prepare)",
                     "open Settings in the web UI, or run `uv run podcastificator web --no-browser` and trigger prepare"))
for h in hosts:
    raw = get(f"{h}/api/tags")
    if raw is None:
        problems.append((f"ollama: {h} not answering", "restart `uv run podcastificator web --no-browser`"))
        continue
    names = {m["name"] for m in json.loads(raw).get("models", [])}
    if MODEL in names or f"{MODEL}:latest" in names:
        print(f"ollama: up at {h}, model {MODEL} installed")
    else:
        problems.append((f"ollama: {h} up but model {MODEL} missing", f"OLLAMA_HOST={h.split('//')[1]} ollama pull {MODEL}"))

for what, _ in problems:
    print(what)
if problems:
    print(f"next: {problems[0][1]}", file=sys.stderr)
    sys.exit(3)
