import pytest

from podcastifiator.config import FORMATS_DIR, FormatError, load_format


def write(tmp_path, text):
    p = tmp_path / "show.yaml"
    p.write_text(text)
    return p


def test_shipped_formats_load():
    for f in FORMATS_DIR.glob("*.yaml"):
        fmt = load_format(f)
        assert fmt.output.codec_args and fmt.chain_for("Anyone") == fmt.chains["voice"]


def test_defaults_fill_missing_keys_and_name_falls_back_to_file(tmp_path):
    fmt = load_format(write(tmp_path, "edit: {pad: 0.1}\n"))
    assert fmt.name == "show" and fmt.edit.pad == 0.1 and fmt.edit.gap == 0.35


@pytest.mark.parametrize("yaml_text, message", [
    ("edit: {max_pase: 2}\n", "unknown key edit.max_pase"),
    ("titel: x\n", "unknown key titel"),
    ("output: {format: ogg}\n", "output.format 'ogg' not supported"),
    ("speakers: {Host: {chain: radio}}\n", "no chain named 'radio'"),
    ("clip_pattern: '^(\\d+)_(.+)$'\n", "named groups"),
    ("edit: {gap: -1}\n", "edit.gap must be a number"),
    ("output: {intro: missing.mp3}\n", "output.intro"),
    ("check: {silence_db: 10}\n", "check.silence_db must be below 0"),
    ("check: {silence_min: 0}\n", "check.silence_min must be > 0"),
    ("check: {clip_sprad: 2}\n", "unknown key check.clip_sprad"),
    ("speaker_rules: [{codec: aac}]\n", "needs a speaker"),
    ("speaker_rules: [{speaker: Host}]\n", "needs codec or handler"),
    ("speaker_rules: [{default: Guest}, {codec: aac, speaker: Host}]\n", "default must be the last rule"),
    ("speaker_rules: [{codc: aac, speaker: Host}]\n", "unknown key"),
])
def test_bad_formats_fail_at_load(tmp_path, yaml_text, message):
    with pytest.raises(FormatError, match=message.replace("(", r"\(").replace(".", r"\.")):
        load_format(write(tmp_path, yaml_text))


def test_custom_chains_and_speakers_are_free_form(tmp_path):
    fmt = load_format(write(tmp_path, "chains: {radio: [volume=2]}\nspeakers: {Guest: {chain: radio}}\n"))
    assert fmt.chain_for("Guest") == ["volume=2"] and fmt.chain_for("Host") == fmt.chains["voice"]


def test_shipped_format_has_speaker_rules():
    from podcastifiator.audio import Probe
    fmt = load_format(FORMATS_DIR / "bom-dia-cuite.yaml")
    assert fmt.guess_speaker(Probe("aac", "Core Media Audio", None)) == "Host"
    assert fmt.guess_speaker(Probe("mp3", None, None)) == "Guest"


def test_shipped_format_suggests_cutting_production_talk():
    from podcastifiator.autocut import suggest
    from podcastifiator.transcribe import Word
    fmt = load_format(FORMATS_DIR / "bom-dia-cuite.yaml")
    words = [Word(i * 0.4, i * 0.4 + 0.3, f" {t}", 0) for i, t in enumerate("vou começar o primeiro áudio agora bom dia".split())]
    assert suggest(words, list(fmt.edit.autocut_phrases), fmt.edit.edge_window) == {0, 1, 2, 3, 4, 5}
