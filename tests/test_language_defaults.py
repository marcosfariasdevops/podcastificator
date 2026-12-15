"""Fillers and production-talk phrases per language, and the starter formats."""
import pytest

from podcastificator import autocut, check, config, settings
from podcastificator.config import BUNDLED_FORMATS, load_format
from podcastificator.transcribe import Word


def words(text, start=0.0):
    out, t = [], start
    for w in text.split():
        out.append(Word(t, t + 0.3, " " + w, 0))
        t += 0.35
    return out


def fmt(tmp_path, text):
    p = tmp_path / "show.yaml"
    p.write_text(text)
    return load_format(p)


def test_a_format_without_fillers_or_phrases_gets_its_languages(tmp_path):
    en, pt = fmt(tmp_path, "language: en\n"), fmt(tmp_path, "language: pt\n")
    assert "um" in en.check.fillers and "hã" not in en.check.fillers and en.edit.autocut_phrases
    assert "hã" in pt.check.fillers and "um" not in pt.check.fillers and pt.edit.autocut_phrases
    assert fmt(tmp_path, "{}\n").check.fillers == pt.check.fillers   # the built-in language is pt


def test_a_regional_code_counts_as_its_language(tmp_path):
    assert fmt(tmp_path, "language: en-US\n").check.fillers == fmt(tmp_path, "language: en\n").check.fillers


@pytest.mark.parametrize("language", ["auto", "es"])
def test_auto_and_unlisted_languages_count_only_the_shared_fillers_and_cut_no_phrases(tmp_path, language):
    f = fmt(tmp_path, f"language: {language}\n")
    assert set(f.check.fillers) == {"hmm", "eh", "ah", "uh"} and f.edit.autocut_phrases == ()


def test_a_portuguese_um_is_not_a_filler_under_auto(tmp_path):
    assert "um" not in fmt(tmp_path, "language: auto\n").check.fillers


def test_what_a_format_sets_wins_even_when_empty(tmp_path):
    f = fmt(tmp_path, "language: en\ncheck: {fillers: [blah]}\nedit: {autocut_phrases: []}\n")
    assert f.check.fillers == ("blah",) and f.edit.autocut_phrases == ()


def test_a_bad_phrase_list_is_refused(tmp_path):
    with pytest.raises(config.FormatError, match="autocut_phrases"):
        fmt(tmp_path, "edit: {autocut_phrases: oops}\n")


@pytest.mark.parametrize("text", [
    "I'm going to start the first audio now hello everyone and welcome",
    "okay let me start that again welcome to the show",
    "ready? so today we talk about bread",
])
def test_english_production_talk_is_cut_at_the_start_of_a_clip(tmp_path, text):
    f = fmt(tmp_path, "language: en\n")
    ws = words(text)
    cut = autocut.suggest(ws, list(f.edit.autocut_phrases), f.edit.edge_window)
    assert cut and min(cut) <= 1 and max(cut) < len(ws) - 3   # the talk goes, the content stays


def test_english_talk_in_the_middle_of_a_long_clip_is_kept(tmp_path):
    f = fmt(tmp_path, "language: en\n")
    ws = words("so " * 40 + "lets start the garden now " + "and " * 40)
    assert autocut.suggest(ws, list(f.edit.autocut_phrases), f.edit.edge_window) == set()


def test_portuguese_phrases_are_not_cut_in_an_english_format(tmp_path):
    f = fmt(tmp_path, "language: en\n")
    assert autocut.suggest(words("vou começar o primeiro áudio agora olá"), list(f.edit.autocut_phrases), 8) == set()


def test_english_fillers_are_counted(tmp_path):
    f = fmt(tmp_path, "language: en\n")
    assert {check.tok(x) for x in f.check.fillers} >= {"um", "uh", "er"}


def test_the_new_project_defaults_pick_their_lists_from_the_language():
    settings.save({"language": "en"})
    f = config._build(config.formats_dir() / "defaults.yaml", config.defaults())
    assert "um" in f.check.fillers and f.edit.autocut_phrases


def test_the_bundled_formats_are_the_starters_and_the_example():
    assert {p.stem for p in BUNDLED_FORMATS.glob("*.yaml")} == {"bom-dia-cuite", "interview", "solo"}


@pytest.mark.parametrize("name, speakers", [("interview", {"Host", "Guest"}), ("solo", {"Host"})])
def test_starter_formats_load_with_the_audio_chain_of_the_example(name, speakers):
    f, ex = load_format(BUNDLED_FORMATS / f"{name}.yaml"), load_format(BUNDLED_FORMATS / "bom-dia-cuite.yaml")
    assert f.name == name.title() and set(f.speakers) == speakers and f.chains == ex.chains
    assert f.language == "auto" and f.edit.autocut_phrases == () and f.check.fillers   # the language decides, once set


def test_the_example_keeps_its_own_phrases_and_the_old_fillers():
    ex = load_format(BUNDLED_FORMATS / "bom-dia-cuite.yaml")
    assert ex.check.fillers == tuple(config.LANGUAGES["pt"]["fillers"]) and len(ex.edit.autocut_phrases) == 6


def test_a_users_existing_formats_are_not_touched():
    config.FORMATS_DIR.mkdir()
    (config.FORMATS_DIR / "mine.yaml").write_text("name: Mine\n")
    config.formats_dir()
    assert [p.name for p in config.FORMATS_DIR.glob("*.yaml")] == ["mine.yaml"]


@pytest.mark.parametrize("text", [
    "we should do this again sometime", "I'll try to answer that", "things were going to start changing",
    "starting a business is hard", "we were testing the new vaccine", "recording studios are expensive",
    "let me start by thanking our sponsors", "I will record my thoughts later", "that is the end of the story",
    "How did that work?", "So how did that work with your family?", "You moved to Berlin in 2019. How did that work out?",
    "What did you do to get ready? Tell me about it.", "Is this recording going to be public?",
    "After the divorce I'm going to start over in a new city", "By the end of the recording we were all exhausted",
])
def test_ordinary_english_at_a_clip_edge_keeps_every_word(tmp_path, text):
    f = fmt(tmp_path, "language: en\n")
    assert autocut.suggest(words(text.replace("'", "")), list(f.edit.autocut_phrases), 8) == set()


@pytest.mark.parametrize("text", ["lets start the first take now ok", "okay im going to record the audio hello", "let me start that over hello",
                                  "recording the first take hello", "we are going to start the recording hello",
                                  "ready? so today we talk", "is this recording? ok so", "can you hear me? great hello", "okay are we recording? good"])
def test_english_production_talk_still_goes(tmp_path, text):
    f = fmt(tmp_path, "language: en\n")
    assert autocut.suggest(words(text), list(f.edit.autocut_phrases), 8)


@pytest.mark.parametrize("text, cut", [("pronto? vamos lá então", True), ("tá gravando? bom dia", True), ("deu certo? ótimo", True),
                                       ("deu certo o plano ontem", False), ("pronto vamos começar", False)])
def test_the_portuguese_question_phrases_match_only_as_questions(tmp_path, text, cut):
    for f in (fmt(tmp_path, "language: pt\n"), load_format(BUNDLED_FORMATS / "bom-dia-cuite.yaml")):
        assert bool(autocut.suggest(words(text), list(f.edit.autocut_phrases), 8)) is cut


def test_an_episode_made_directly_from_a_starter_does_not_force_portuguese(tmp_path):
    from podcastificator.episode import Episode
    ep = Episode.create(tmp_path / "ep", "interview", [], "T")
    assert ep.fmt.language == "auto" and "um" not in ep.fmt.check.fillers and ep.fmt.edit.autocut_phrases == ()


def test_new_project_offers_the_settings_language_for_a_starter(tmp_path):
    from podcastificator.webui import _prefill
    settings.save({"language": "en"})
    d = config.defaults()
    assert _prefill(load_format(BUNDLED_FORMATS / "interview.yaml"), d)["language"] == "en"
    assert _prefill(load_format(BUNDLED_FORMATS / "bom-dia-cuite.yaml"), d)["language"] == "pt"


@pytest.mark.parametrize("text", [
    "Você se sentiu pronto?", "Quando você soube que estava pronto?", "E aí, deu certo?",
    "E a mudança pra Lisboa, deu certo?", "O projeto ficou pronto? Conta pra gente.",
    "Vou começar uma empresa nova", "Vou gravar um disco no ano que vem", "Ela estava testando a vacina",
    "Começando a vida em outro país", "Gravando um disco novo em casa",
    "Depois do divórcio vou recomeçar em outra cidade", "Deixa eu começar contando como foi",
    "Acabou a guerra e fomos embora", "e foi o fim", "deu certo o plano ontem",
])
def test_ordinary_portuguese_at_a_clip_edge_keeps_every_word(tmp_path, text):
    f = fmt(tmp_path, "language: pt\n")
    assert autocut.suggest(words(text), list(f.edit.autocut_phrases), 8) == set()


@pytest.mark.parametrize("text", [
    "Você se sentiu pronto?", "Quando você soube que estava pronto?", "E aí, deu certo?",
    "E a mudança pra Lisboa, deu certo?", "O projeto ficou pronto? Conta pra gente.", "deu certo o plano ontem",
])
def test_the_example_show_keeps_its_own_phrases_but_not_the_questions_pronto_and_deu_certo(text):
    f = load_format(BUNDLED_FORMATS / "bom-dia-cuite.yaml")
    assert autocut.suggest(words(text), list(f.edit.autocut_phrases), 8) == set()


@pytest.mark.parametrize("text", [
    "vou começar o primeiro áudio agora olá", "vou mandar o próximo áudio olá", "gravando o segundo áudio olá",
    "testando o áudio olá", "deixa eu começar de novo olá", "deixa eu repetir a pergunta olá",
    "acabou o áudio", "terminei a gravação", "fim do áudio", "pronto? vamos lá então", "tá gravando? bom dia",
    "deu certo? ótimo", "Oi, tudo bem? Pronto? Então vamos",
])
def test_portuguese_production_talk_still_goes(tmp_path, text):
    f = fmt(tmp_path, "language: pt\n")
    assert autocut.suggest(words(text), list(f.edit.autocut_phrases), 8)
