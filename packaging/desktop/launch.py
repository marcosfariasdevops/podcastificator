"""Portable desktop entry point. Use the local editor without the GNOME shell."""
import json
import multiprocessing
import os
from pathlib import Path
import sys
import tempfile
import threading
import urllib.request
import webbrowser


def smoke(server):
    from faster_whisper import WhisperModel
    from podcastificator import audio

    with tempfile.TemporaryDirectory() as folder:
        clip = Path(folder) / "check audio.mp3"
        audio.run(["-f", "lavfi", "-i", "sine=duration=1", "-c:a", "libmp3lame", str(clip)])
        if not 0.9 < audio.duration(clip) < 1.2 or not audio.load(clip).size:
            raise RuntimeError("Audio round trip failed")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_port}"
        with urllib.request.urlopen(base + "/", timeout=15) as page:
            if b"Podcastificator" not in page.read():
                raise RuntimeError("Missing editor resources")
        with urllib.request.urlopen(base + "/api/projects", timeout=15) as response:
            if "Bom dia Cuité" not in {item["label"] for item in json.load(response)["formats"]}:
                raise RuntimeError("Missing or incorrectly decoded formats")
    finally:
        server.shutdown()
        thread.join()


def main():
    tools = Path(sys._MEIPASS) / "tools"
    os.environ["PATH"] = str(tools) + os.pathsep + os.environ.get("PATH", "")
    from podcastificator.cli import episodes_root
    from podcastificator.webui import Workspace, server

    root, fixed = episodes_root(None)
    with server(port=0, ws=Workspace(root, fixed=fixed)) as srv:
        if sys.argv[1:] == ["--smoke-test"]:
            return smoke(srv)
        url = f"http://127.0.0.1:{srv.server_port}/"
        if not webbrowser.open(url):
            raise RuntimeError(f"Could not open browser for {url}")
        srv.serve_forever()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    if sys.argv[1:] == ["--smoke-test"]:
        import traceback
        try:
            main()
        except Exception:
            Path("smoke-error.txt").write_text(traceback.format_exc(), encoding="utf-8")
            sys.exit(1)
    else:
        main()
