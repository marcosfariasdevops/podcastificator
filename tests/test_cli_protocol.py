import json
import subprocess
import sys

from typer.testing import CliRunner

from podcastificator import cli


def test_cancel_and_reap_children():
    subprocess.run([sys.executable, "scripts/check_cli_cancel.py"], check=True, timeout=75)


def test_failure_and_usage_are_machine_readable(tmp_path):
    runner = CliRunner()
    for task in ["prepare", "render"]:
        result = runner.invoke(cli.app, [task, str(tmp_path), "--events"])
        assert result.exit_code == 1, result.output
        start, end = map(json.loads, result.stdout.splitlines())
        assert start == {"version": 1, "event": "started", "task": task}
        assert end["event"] == "failed" and end["error"]["code"] == "not_found"
        result = runner.invoke(cli.app, [task, "--events"])
        assert result.exit_code == 2 and json.loads(result.stdout)["error"]["code"] == "usage"


def test_json_and_events_stop_before_work(tmp_path):
    marker = tmp_path / "stop"
    marker.touch()
    for flag in ["--json", "--events"]:
        r = CliRunner().invoke(cli.app, ["render", str(tmp_path), flag, "--cancel-file", str(marker)])
        assert r.exit_code == 130, r.output
        assert "cancelled" in r.stdout
