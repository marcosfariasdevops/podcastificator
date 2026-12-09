import pytest

from podcastificator.config import BUNDLED_FORMATS, FormatError, load_format


def write(tmp_path, text):
    p = tmp_path / "show.yaml"
    p.write_text(text)
    return p


def test_shipped_formats_load():
    for f in BUNDLED_FORMATS.glob("*.yaml"):
        fmt = load_format(f)
        assert fmt.output.codec_args and fmt.chain_for("Anyone", lambda: {"snr": 60, "clipped": 0})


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
    ("chains: {voice: [{filter: x, when: hum}]}\n", "when 'hum' must be a property"),
    ("chains: {voice: [{filter: x, when: snr ~ 3}]}\n", "must be a property"),
    ("chains: {voice: [{filter: x}]}\n", "a step is a filter string"),
    ("chains: {voice: []}\n", "chains.voice must be a list"),
])
def test_bad_formats_fail_at_load(tmp_path, yaml_text, message):
    with pytest.raises(FormatError, match=message.replace("(", r"\(").replace(".", r"\.")):
        load_format(write(tmp_path, yaml_text))


def test_custom_chains_and_speakers_are_free_form(tmp_path):
    fmt = load_format(write(tmp_path, "chains: {radio: [volume=2]}\nspeakers: {Guest: {chain: radio}}\n"))
    assert fmt.chain_for("Guest") == ["volume=2"] and fmt.chain_for("Host") == fmt.chains["voice"]


def test_conditional_steps_follow_the_raw_measurements(tmp_path):
    fmt = load_format(write(tmp_path, "chains: {voice: [a, {filter: d, when: snr < 35}, {filter: c, when: clipped}]}\n"))
    assert fmt.chain_for("Host", lambda: {"snr": 26.0, "clipped": 0}) == ["a", "d"]
    assert fmt.chain_for("Host", lambda: {"snr": 35.0, "clipped": 3}) == ["a", "c"]


def test_shipped_format_treats_only_noisy_or_clipped_clips():
    fmt = load_format(BUNDLED_FORMATS / "bom-dia-cuite.yaml")
    clean, noisy = fmt.chain_for("Host", lambda: {"snr": 50, "clipped": 2}), fmt.chain_for("Guest", lambda: {"snr": 26, "clipped": 9})
    assert not any(f.startswith(("afftdn", "adeclip")) for f in clean)
    assert any(f.startswith("afftdn") for f in noisy) and "adeclip" in noisy


def test_shipped_format_has_speaker_rules():
    from podcastificator.audio import Probe
    fmt = load_format(BUNDLED_FORMATS / "bom-dia-cuite.yaml")
    assert fmt.guess_speaker(Probe("aac", "Core Media Audio", None)) == "Host"
    assert fmt.guess_speaker(Probe("mp3", None, None)) == "Guest"


def test_shipped_format_suggests_cutting_production_talk():
    from podcastificator.autocut import suggest
    from podcastificator.transcribe import Word
    fmt = load_format(BUNDLED_FORMATS / "bom-dia-cuite.yaml")
    words = [Word(i * 0.4, i * 0.4 + 0.3, f" {t}", 0) for i, t in enumerate("vou começar o primeiro áudio agora bom dia".split())]
    assert suggest(words, list(fmt.edit.autocut_phrases), fmt.edit.edge_window) == {0, 1, 2, 3, 4, 5}
