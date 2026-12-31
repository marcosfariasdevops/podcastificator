import json

import pytest

from typer.testing import CliRunner

from podcastificator import aiprovider, cli, cli_setup, tinymodels, whispermodels
from test_cli_edit import invoke


def test_offline_setup_and_diagnostics(tmp_path, monkeypatch):
    monkeypatch.setattr("socket.create_connection", lambda *a, **k: pytest.fail("unexpected network access"))
    info = invoke("doctor", "--root", tmp_path / "new-library")
    assert info["ok"] and info["transcription"]["whisper"]
    assert not (tmp_path / "new-library").exists()
    assert invoke("model", "list")["backend"] == "whisper"
    assert invoke("model", "list", "--backend", "tinyasr")["backend"] == "tinyasr"
    assert invoke("config", "set", "ai_on", "false")["saved"] is False
    assert invoke("config", "get", "ai_on")["value"] is False
    assert invoke("config", "get", "ollama_pulled", exit_code=2)["error"]["code"] == "usage"


def test_model_install_uses_known_repo_and_offline_flag(monkeypatch):
    import faster_whisper.utils

    seen = []
    monkeypatch.setattr(faster_whisper.utils, "download_model", lambda name, **kwargs: seen.append((name, kwargs)))
    assert invoke("model", "install", "tiny", "--offline")["installed"]
    assert seen == [(whispermodels.REPO + "tiny", {"cache_dir": str(whispermodels.cache_dir()), "local_files_only": True})]
    assert invoke("model", "remove", "tiny")["freed"] == 0
    invoke("model", "install", "custom/repo", exit_code=1)
    assert len(seen) == 1


def test_provider_and_model_errors_do_not_print_credentials(monkeypatch):
    key = "sample-secret-for-test"
    monkeypatch.setenv("OPENAI_API_KEY", key)
    aiprovider.save("ollama", keys={"anthropic": "saved-secret-for-test"})
    runner = CliRunner()
    assert invoke("ai", "provider", "openai", "--model", "test-model")["provider"] == "openai"
    raw = runner.invoke(cli.app, ["ai", "provider", "--json"]).output
    assert key not in raw and "saved-secret-for-test" not in raw

    def broken(*args, **kwargs):
        raise RuntimeError(f"Authentication failed for {key}")

    monkeypatch.setattr(cli_setup.localai, "pull_model", broken)
    result = runner.invoke(cli.app, ["model", "install", "test", "--backend", "ollama", "--json"])
    assert result.exit_code == 1 and key not in result.output
    assert json.loads(result.stdout)["error"]["code"] == "failed"


def test_tinyasr_offline_missing_pack_never_downloads(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    monkeypatch.setattr(tinymodels, "require_available", lambda: None)
    monkeypatch.setattr(tinymodels, "urlopen", lambda *a, **k: pytest.fail("unexpected download"))
    result = invoke("model", "install", "pt", "--backend", "tinyasr", "--offline", exit_code=1)
    assert result["error"]["code"] == "not_found"


def test_ollama_startup_does_not_write_to_json_stdout(monkeypatch):
    localai = cli_setup.localai
    started = []

    def ensure(log=print):
        started.append(True)
        log("starting Ollama")

    monkeypatch.setattr(localai, "ensure_own", ensure)
    monkeypatch.setattr(localai, "models", lambda: [])
    monkeypatch.setattr(localai, "pulled", lambda *_: ["sample:latest"])
    monkeypatch.setattr(localai.contentorder, "ollama_url", lambda: "http://127.0.0.1:1")
    monkeypatch.setattr(localai.contentorder, "model", lambda: "other:latest")
    monkeypatch.setattr(localai, "_json", lambda *a, **k: {})
    monkeypatch.setattr(localai, "_record", lambda *a: None)
    assert invoke("model", "list", "--backend", "ollama")["models"] == []
    assert invoke("model", "remove", "sample", "--backend", "ollama")["name"] == "sample"
    assert len(started) == 2


def test_unsafe_ollama_override_does_not_expose_url(monkeypatch):
    monkeypatch.setenv("PODCASTIFICATOR_OLLAMA", "https://user:secret@example.org/?credential=hidden")
    assert invoke("config", "get", "ollama")["value"] == "[redacted]"
    assert invoke("config", "set", "ollama", "system")["value"] == "[redacted]"



def test_topic_split_suggests_without_mutating(tmp_path, prepared_guest, monkeypatch):
    from podcastificator import aiassist
    from test_prepared import FakeTranscriber

    monkeypatch.setattr("podcastificator.episode.make_transcriber", lambda *_: FakeTranscriber())
    monkeypatch.setattr(cli_setup.localai, "ensure", lambda *_: None)
    ep = prepared_guest(tmp_path)
    state = invoke("edit", "show", ep)
    state["text"]["002"] = {"0": "Corrected"}
    before = (ep / "edit.md").read_bytes()
    raw = sorted((ep / "raw").iterdir())
    seen = []

    def propose(words, ask, count, instruction):
        seen.append((words[0].text.strip(), count))
        return [5.0], ["Introduction", "Discussion"]

    monkeypatch.setattr(aiassist, "topics", propose)
    args = ("ai", "topics", ep, "002", "--pieces", "2", "--selection", "-")
    assert invoke(*args, "--revision", "stale", data=state, exit_code=1)["error"]["code"] == "err.conflict_edit"
    assert not seen
    response = invoke(*args, "--revision", state["revision"], data=state)
    assert seen == [("Corrected", 2)]
    assert response["revision"] == state["revision"]
    assert response["result"]["cuts"] == [5.0]
    assert response["result"]["labels"] == ["Introduction", "Discussion"]
    assert [p["id"] for p in response["preview"]["pieces"]] == ["002.1", "002.2"]
    assert response["preview"]["pieces"][1]["start"] == 5.0
    assert (ep / "edit.md").read_bytes() == before
    assert sorted((ep / "raw").iterdir()) == raw

    # Reject boundaries outside the source rather than advertising an unusable preview.
    monkeypatch.setattr(aiassist, "topics", lambda *_: ([0.0], ["A", "B"]))
    assert invoke(*args, "--revision", state["revision"], data=state, exit_code=1)["error"]["code"] == "invalid_input"
    assert (ep / "edit.md").read_bytes() == before

    def concurrent_edit(*_):
        (ep / "edit.md").write_bytes(before + b"\n")
        return [5.0], ["Introduction", "Discussion"]

    monkeypatch.setattr(aiassist, "topics", concurrent_edit)
    assert invoke(*args, "--revision", state["revision"], data=state, exit_code=1)["error"]["code"] == "err.conflict_edit"
    assert (ep / "edit.md").read_bytes() == before + b"\n"
    assert sorted((ep / "raw").iterdir()) == raw
