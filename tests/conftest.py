import pytest

from podcastifiator import contentorder, localai


@pytest.fixture(autouse=True)
def no_local_model(monkeypatch):
    """Tests never reach or start a real Ollama server; tests that want the model pass `ask`."""
    monkeypatch.setattr(contentorder, "llm_unavailable", lambda: "ollama not running (ollama serve)")
    monkeypatch.setattr(localai, "serve", lambda log=print: None)
