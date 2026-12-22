"""The instruction of each AI feature: the show format's, else the one in Settings, else the default."""
import json

import pytest

from podcastificator import config, contentorder, prompts, settings, webui

from test_webui import finish, split_editor


def test_every_feature_has_an_instruction_and_an_answer_format():
    assert set(prompts.DEFAULTS) == set(prompts.ANSWER) == set(settings.AI_FEATURES)
    assert all(prompts.problem(k, v) is None for k, v in prompts.DEFAULTS.items())


def test_only_changed_instructions_are_stored_and_null_restores_the_default():
    settings.save({"ai_prompts": {"names": "  Only people. ", "order": prompts.DEFAULTS["order"]}})
    assert json.loads(settings.FILE.read_text())["ai_prompts"] == {"names": "Only people."}
    assert settings.ai_prompt("names") == "Only people." and settings.ai_prompt("order") == prompts.DEFAULTS["order"]
    settings.save({"ai_prompts": {"names": None}})
    assert settings.load()["ai_prompts"] is None and settings.ai_prompt("names") == prompts.DEFAULTS["names"]


@pytest.mark.parametrize("value, match", [
    ({"cooking": "x"}, "unknown feature cooking"), ({"cooking": None}, "unknown feature cooking"), ({"names": " "}, "empty"),
    ({"names": 3}, "empty"), ({"names": "x" * (prompts.MAX_LENGTH + 1)}, "at most 2000"), (["names"], "object of feature")])
def test_a_bad_instruction_is_refused(value, match):
    with pytest.raises(ValueError, match=match):
        settings.save({"ai_prompts": value})
    assert not settings.FILE.exists()


def test_a_hand_edited_bad_value_reads_as_the_default():
    settings.FILE.parent.mkdir(parents=True, exist_ok=True)
    for bad in ({"names": 3}, "x"):
        settings.FILE.write_text(json.dumps({"ai_prompts": bad}))
        assert settings.ai_prompt("names") == prompts.DEFAULTS["names"]


def test_a_format_can_set_its_own_and_a_bad_one_fails_when_it_loads(tmp_path):
    f = tmp_path / "show.yaml"
    f.write_text("ai:\n  prompts:\n    names: Only places.\n")
    assert config.load_format(f).prompts == {"names": "Only places."}
    for bad, match in (("cooking: x", "unknown AI feature"), ("names: ''", "must be a text"), ("names: " + "x" * 2001, "longer than")):
        f.write_text(f"ai:\n  prompts:\n    {bad}\n")
        with pytest.raises(config.FormatError, match=match):
            config.load_format(f)
    f.write_text("ai:\n")
    assert config.load_format(f).prompts == {}


def test_the_format_wins_over_settings_and_a_new_instruction_asks_for_the_order_again(tmp_path, prepared_guest):
    ep, ed = split_editor(tmp_path, prepared_guest)
    ids, seen = sorted(ed.sources), []

    def ask(p):
        seen.append(p)
        return json.dumps(ids)
    for _ in range(2):
        finish(ed, ed.check_order(ask=ask))
    assert len(seen) == 1
    settings.save({"ai_prompts": {"order": "FROM SETTINGS"}})
    finish(ed, ed.check_order(ask=ask))
    assert len(seen) == 2 and "FROM SETTINGS" in seen[-1]
    ep.fmt.prompts["order"] = "FROM THE SHOW"
    finish(ed, ed.check_order(ask=ask))
    assert len(seen) == 3 and "FROM THE SHOW" in seen[-1] and "FROM SETTINGS" not in seen[-1]


def test_a_long_instruction_leaves_less_room_for_the_transcript():
    assert contentorder.prompt_limit("ab " * 100) == contentorder.prompt_limit() - 100


def test_retakes_stop_at_a_dead_server_and_the_page_has_the_form(tmp_path, prepared_guest):
    ep, ed = split_editor(tmp_path, prepared_guest)
    n = []

    def ask(p):
        n.append(0)
        raise contentorder.NoAnswer("llm: the local model took too long to answer")
    j = finish(ed, ed.retakes(ed._selection(ed._text()), ask=ask))
    assert len(n) == 1 and "took too long" in j["result"]["notes"][0]
    page = webui.PAGE.with_name("projects.html").read_text()
    assert "function promptsForm" in page and "data-prompt-reset" in page
