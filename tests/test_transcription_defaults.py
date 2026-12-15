"""Settings → Transcription: the default Whisper model and language, language detection, and the models on disk."""
import pytest

from podcastificator import config, settings, transcribe, whispermodels
from podcastificator.transcribe import Whisper


@pytest.fixture(autouse=True)
def own_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "hub"))


def fake_model(name, size=1000):
    snap = whispermodels.folder(name) / "snapshots" / "abc"
    snap.mkdir(parents=True)
    (snap / "model.bin").write_bytes(b"x" * size)
    return snap


def test_a_format_without_its_own_values_uses_the_defaults_from_settings(tmp_path):
    f = tmp_path / "f.yaml"
    f.write_text("name: F\n")
    assert (config.load_format(f).language, config.load_format(f).transcription.model) == ("pt", "small")
    settings.save({"language": "auto", "whisper_model": "medium"})
    fmt = config.load_format(f)
    assert (fmt.language, fmt.transcription.model) == ("auto", "medium")


def test_a_formats_own_model_and_language_win(tmp_path):
    settings.save({"language": "en", "whisper_model": "tiny"})
    f = tmp_path / "f.yaml"
    f.write_text("name: F\nlanguage: es\ntranscription: {model: base}\n")
    fmt = config.load_format(f)
    assert (fmt.language, fmt.transcription.model, fmt.transcription.compute_type) == ("es", "base", "int8")


@pytest.mark.parametrize("change, msg", [
    ({"whisper_model": "huge"}, "not one of tiny, base"),
    ({"language": "português"}, "not a language code"),
    ({"language": 3}, "not a language code"),
])
def test_a_bad_transcription_setting_is_refused(change, msg):
    with pytest.raises(ValueError, match=msg):
        settings.save(change)
    assert not settings.FILE.exists()


def test_a_language_is_kept_lowercase_and_null_restores_it():
    settings.save({"language": " EN "})
    assert settings.load()["language"] == "en"
    settings.save({"language": None})
    assert settings.load()["language"] is None


class FakeModel:
    def __init__(self):
        self.languages = []

    def transcribe(self, x, language, **kw):
        self.languages.append(language)
        return iter(()), None


def test_auto_leaves_the_language_to_whisper_to_detect(monkeypatch):
    model = FakeModel()
    monkeypatch.setattr(transcribe, "_model", lambda *a: model)
    monkeypatch.setattr(transcribe.audio, "load", lambda wav, sr: [0.0])
    Whisper("auto", "small", "int8")("x.wav", None)
    Whisper("en", "small", "int8")("x.wav", None)
    assert model.languages == [None, "en"]
    assert Whisper("auto", "small", "int8").key != Whisper("pt", "small", "int8").key


def test_models_on_disk_are_listed_with_their_size_and_removed():
    assert [m["bytes"] for m in whispermodels.status()["models"]] == [None] * 5
    fake_model("small", 1234)
    partial = whispermodels.folder("tiny") / "blobs"
    partial.mkdir(parents=True)
    (partial / "x.incomplete").write_bytes(b"x")   # a download that never finished is not a model
    sizes = {m["name"]: m["bytes"] for m in whispermodels.status()["models"]}
    assert sizes["small"] == 1234 and sizes["tiny"] is None
    assert whispermodels.remove("small") == 1234
    assert not whispermodels.folder("small").exists() and whispermodels.remove("small") == 0
    with pytest.raises(ValueError, match="no Whisper model"):
        whispermodels.remove("../../etc")


def test_removing_a_model_forgets_the_one_loaded_in_memory(monkeypatch):
    cleared = []
    monkeypatch.setattr(transcribe, "_model", type("M", (), {"cache_clear": lambda self: cleared.append(1)})())
    whispermodels.remove("base")
    assert cleared == [1]
