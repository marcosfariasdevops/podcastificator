"""Portable cancellation smoke test, independent of the POSIX-only pytest fixtures."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

WORKER = """
from pathlib import Path
import subprocess, sys
from podcastificator import cli, jobs, localai

class Pipeline:
    def prepare(self, log, **kwargs):
        localai.PROC = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(20)'])
        log("awaiting cancellation")
        subprocess.run([sys.executable, '-c', 'import time; time.sleep(0.5)'], check=True)
        jobs.checkpoint()
        raise AssertionError('cancellation not observed')

cli.Episode.open = lambda path: Pipeline()
try:
    cli.main()
finally:
    assert localai.PROC.poll() is not None
"""


def check(use_signal=False):
    with tempfile.TemporaryDirectory() as folder:
        marker = Path(folder) / "cancel"
        args = [sys.executable, "-c", WORKER, "prepare", folder, "--events", "--cancel-file", str(marker)]
        with subprocess.Popen(args, stdout=subprocess.PIPE, text=True, env={**os.environ, "XDG_CONFIG_HOME": folder}) as process:
            assert json.loads(process.stdout.readline())["event"] == "started"
            assert json.loads(process.stdout.readline())["event"] == "progress"
            if use_signal:
                process.terminate()
            else:
                marker.touch()
            tail, _ = process.communicate(timeout=30)
            assert process.returncode == 130, (process.returncode, tail)
            assert json.loads(tail)["event"] == "cancelled"


if __name__ == "__main__":
    check()
    if os.name == "posix":
        check(use_signal=True)
