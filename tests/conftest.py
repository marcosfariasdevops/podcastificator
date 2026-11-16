import pytest

from podcastifiator import contentorder


@pytest.fixture(autouse=True)
def no_local_model(monkeypatch):
    """Tests never reach a real Ollama server; tests that want the model pass `ask`."""
    monkeypatch.setattr(contentorder, "llm_unavailable", lambda: "ollama not running (ollama serve)")
