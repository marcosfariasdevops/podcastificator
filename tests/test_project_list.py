import json
import os
import sys

import pytest
from typer.testing import CliRunner

from podcastificator import cli, i18n, projects
from podcastificator.webui import Workspace


def test_list_empty_without_setup(tmp_path, monkeypatch, capsys):
    folder = tmp_path / "missing"
    monkeypatch.setenv("PODCASTIFICATOR_EPISODES", str(folder))
    monkeypatch.setattr(sys, "argv", ["podcastificator", "project", "list", "--json"])
    monkeypatch.setattr(cli, "_exit_on_signals", lambda: None)
    monkeypatch.setattr(cli.localai, "first_run", lambda *_: sys.exit(99))
    with pytest.raises(SystemExit) as exit_info:
        cli.main()
    assert exit_info.value.code == 0
    assert json.loads(capsys.readouterr().out) == {"version": 1, "projects": []}
    assert not folder.exists()


def test_list_matches_web_without_process_state(tmp_path, monkeypatch):
    monkeypatch.setenv("PODCASTIFICATOR_EPISODES", str(tmp_path / "other"))
    folder = tmp_path / "legacy"
    folder.mkdir()
    (folder / "episode.yaml").write_text("format: solo\ntitle: Café 03/02/2025\n")
    runner = CliRunner()
    args = ["project", "list", "--root", str(tmp_path)]
    result = runner.invoke(cli.app, args + ["--json"])
    assert result.exit_code == 0, result.exception
    row, = json.loads(result.stdout)["projects"]
    assert row["date"] == "2025-02-03"
    assert row["stage"] == "audio"
    assert Workspace(tmp_path).summary("legacy") == {**row, "job": None, "busy": False}
    assert runner.invoke(cli.app, args).stdout == "legacy\taudio\tCafé 03/02/2025\n"


def test_project_order_errors_and_boundaries(tmp_path):
    root = tmp_path / "episodes"
    root.mkdir()
    for index, name in enumerate(["old", "broken", "new"]):
        folder = root / name
        folder.mkdir()
        meta = folder / "episode.yaml"
        meta.write_text("[" if name == "broken" else "format: interview\n")
        os.utime(meta, (index, index))
    (root / "empty").mkdir()
    (tmp_path / "episode.yaml").write_text("format: solo\n")
    (root / "outside").symlink_to(tmp_path, target_is_directory=True)
    result = CliRunner().invoke(cli.app, ["project", "list", "--root", str(root), "--json"])
    assert result.exit_code == 0, result.exception
    rows = json.loads(result.stdout)["projects"]
    assert [row["name"] for row in rows] == ["new", "broken", "old"]
    assert rows[1]["error"]
    assert rows[2]["stage"] == "audio"


def test_cli_includes_names_outside_web_routes(tmp_path):
    folder = tmp_path / "São Paulo"
    folder.mkdir()
    (folder / "episode.yaml").write_text("format: solo\n")
    assert projects.list_projects(tmp_path)[0]["name"] == folder.name
    ws = Workspace(tmp_path)
    assert ws.projects()["projects"] == []
    with pytest.raises(i18n.Missing):
        ws.summary(folder.name)


def test_disappearing_project_does_not_abort_listing(tmp_path, monkeypatch):
    for name in ["gone", "kept"]:
        (tmp_path / name).mkdir()
        (tmp_path / name / "episode.yaml").write_text("format: solo\n")
    original = projects.open_project

    def open_after_removal(root, name, **kwargs):
        if name == "gone":
            (root / name / "episode.yaml").unlink()
        return original(root, name, **kwargs)

    monkeypatch.setattr(projects, "open_project", open_after_removal)
    assert [row["name"] for row in projects.list_projects(tmp_path)] == ["kept"]
    with pytest.raises(i18n.Missing):
        Workspace(tmp_path).summary("missing")
