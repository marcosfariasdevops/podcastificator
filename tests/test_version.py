import tomllib
from pathlib import Path

from typer.testing import CliRunner

from podcastificator import cli


def test_version_prints_the_pyproject_version():
    want = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text())["project"]["version"]
    r = CliRunner().invoke(cli.app, ["--version"])
    assert r.exit_code == 0
    assert r.output.strip() == f"podcastificator {want}"
