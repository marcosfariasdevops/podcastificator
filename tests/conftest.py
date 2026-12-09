import pytest

from podcastificator import config, contentorder, localai


@pytest.fixture(autouse=True)
def own_formats_dir(tmp_path, monkeypatch):
    """Tests read and write formats in a fresh folder (seeded from the bundled ones), never ~/.config."""
    monkeypatch.setattr(config, "FORMATS_DIR", tmp_path / "user-formats")


@pytest.fixture(autouse=True)
def no_local_model(monkeypatch):
    """Tests never reach or start a real Ollama server; tests that want the model pass `ask`."""
    monkeypatch.setattr(contentorder, "llm_unavailable", lambda: "ollama not running (ollama serve)")
    monkeypatch.setattr(localai, "serve", lambda log=print: None)
