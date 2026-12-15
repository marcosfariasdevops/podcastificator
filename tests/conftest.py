import fcntl
import os
import shutil

import pytest

from podcastificator import aiprovider, config, contentorder, localai, settings
from podcastificator.episode import Episode


@pytest.fixture(autouse=True)
def own_formats_dir(tmp_path, monkeypatch):
    """Tests read and write formats in a fresh folder (seeded from the bundled ones), never ~/.config."""
    monkeypatch.setattr(config, "FORMATS_DIR", tmp_path / "user-formats")


@pytest.fixture(autouse=True)
def own_settings(tmp_path, monkeypatch):
    """Tests read and write settings.json (and the old local-ai marker) in a fresh folder, never ~/.config, with no
    episodes folder from the environment."""
    monkeypatch.setattr(settings, "FILE", tmp_path / "config" / "settings.json")
    monkeypatch.setattr(settings, "OLD_MARKER", tmp_path / "config" / "local-ai")
    monkeypatch.delenv("PODCASTIFICATOR_EPISODES", raising=False)


@pytest.fixture(autouse=True)
def english_system(monkeypatch):
    """Tests see an English system (and no Accept-Language), whatever the developer's own locale is."""
    for var in ("LC_ALL", "LC_MESSAGES"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("LANGUAGE", "en")
    monkeypatch.setenv("LANG", "en_US.UTF-8")


@pytest.fixture(autouse=True)
def own_model_cache(tmp_path, monkeypatch):
    """Tests list and remove Whisper models in a fresh cache, never the developer's real one."""
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "hf-hub"))


@pytest.fixture(autouse=True)
def own_ai_settings(tmp_path, monkeypatch):
    """Tests read and write the AI provider settings in a fresh file, never ~/.config, and see no API key or
    provider from the environment: the default provider is the local one."""
    monkeypatch.setattr(aiprovider, "SETTINGS", tmp_path / "ai.yaml")
    for var in ("PODCASTIFICATOR_OLLAMA", "PODCASTIFICATOR_LLM", "PODCASTIFICATOR_AI", "PODCASTIFICATOR_AI_MODEL", "OPENAI_BASE_URL", *aiprovider.ENV_KEY.values()):
        monkeypatch.delenv(var, raising=False)


@pytest.fixture(autouse=True)
def no_local_model(monkeypatch):
    """Tests never reach or start a real Ollama server; tests that want the model pass `ask`."""
    monkeypatch.setattr(contentorder, "llm_unavailable", lambda: "ollama not running (ollama serve)")
    monkeypatch.setattr(localai, "serve", lambda log=print: None)


def _built_once(tmp_path_factory, name, build):
    """The folder `build(folder)` filled, built by one xdist worker while the others wait, then shared by all."""
    base = tmp_path_factory.getbasetemp()
    shared = base.parent if os.environ.get("PYTEST_XDIST_WORKER") else base   # the workers' common folder
    root = shared / name
    with open(shared / f"{name}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not (root / "ready").exists():
            root.mkdir()
            build(root)
            (root / "ready").touch()
    return root


@pytest.fixture(scope="session")
def prepared_guest(tmp_path_factory):
    """Copies the guest episode of test_split with its clips already prepared (enhanced, transcribed by the
    fake transcriber). Why: preparing runs ffmpeg per clip and was the bulk of the slow tests; the cache is
    keyed by content hashes, not paths, so a copy in another folder is as good as a fresh build."""
    from test_prepared import FakeTranscriber
    from test_split import episode_with_guest

    def build(root):
        Episode.open(episode_with_guest(root)).prepare(log=lambda m: None, transcriber=FakeTranscriber())

    root = _built_once(tmp_path_factory, "prepared-guest", build)

    def copy_to(tmp_path):
        shutil.copytree(root / "ep", tmp_path / "ep")
        return tmp_path / "ep"
    return copy_to


@pytest.fixture(scope="session")
def prepared_order_clips(tmp_path_factory):
    """Copies the raw clips and the prepared cache (work/) of test_prepare_order's four-clip episode, so each
    test starts with them prepared. Why: same as prepared_guest."""
    import yaml
    from test_prepare_order import CLIPS_OF_ORDER, FakeTranscriber
    from test_prepared import tone

    def build(root):
        (root / "raw").mkdir()
        for cid, spk in CLIPS_OF_ORDER:
            tone(root / "raw" / f"{cid}_{spk}.wav")
        (root / "episode.yaml").write_text(yaml.safe_dump({"format": "bom-dia-cuite", "title": "T"}))
        Episode.open(root).prepare(log=lambda m: None, transcriber=FakeTranscriber())

    root = _built_once(tmp_path_factory, "prepared-order", build)

    def copy_to(dest):
        for sub in ("raw", "work"):
            shutil.copytree(root / sub, dest / sub)
    return copy_to
