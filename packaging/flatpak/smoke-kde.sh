# Executed inside the installed Flatpak.
export QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software
export PODCASTIFICATOR_EPISODES="$XDG_CACHE_HOME/smoke-library"
podcastificator --version
podcastificator doctor --root "$PODCASTIFICATOR_EPISODES" --json
podcastificator project create Smoke -f solo --date 2026-01-01 --json
episode="$PODCASTIFICATOR_EPISODES/smoke-01-01-2026"
ffmpeg -v error -f lavfi -i 'sine=frequency=440:duration=1' -ac 1 "$XDG_CACHE_HOME/001_Host.wav"
podcastificator project import "$episode" "$XDG_CACHE_HOME/001_Host.wav" --json
python3.14 - "$episode" <<'PY'
from pathlib import Path
import sys
import ctranslate2
import faster_whisper
import onnxruntime
from podcastificator.episode import Episode
from podcastificator.transcribe import Whisper, Word

Whisper.__call__ = lambda self, wav, prompt: [Word(0.1, 0.4, "hello", 0), Word(0.55, 0.8, "world", 0)]
Episode.open(Path(sys.argv[1])).prepare(log=lambda _: None)
PY
podcastificator edit show "$episode" --json > "$XDG_CACHE_HOME/selection.json"
podcastificator edit listen "$episode" "$XDG_CACHE_HOME/selection.json" --out "$XDG_CACHE_HOME/preview.wav" --json
podcastificator render "$episode" --events
PODCASTIFICATOR_SMOKE_STATE=ready PODCASTIFICATOR_SMOKE_EPISODE=1 podcastificator-kde --smoke
