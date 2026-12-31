"""Console entry point for native frontends; stdout is the machine protocol."""
import multiprocessing
import os
from pathlib import Path
import sys

if __name__ == "__main__":
    multiprocessing.freeze_support()
    if getattr(sys, "frozen", False):
        os.environ["PATH"] = str(Path(sys._MEIPASS) / "tools") + os.pathsep + os.environ.get("PATH", "")
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if stream is not None:
            stream.reconfigure(encoding="utf-8")
    from podcastificator import main
    main()
