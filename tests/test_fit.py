"""Speed to fit: an episode over max_duration is sped up, slowest-paced clips first, never past max_speedup."""

from pathlib import Path

import numpy as np
import pytest

from podcastificator import audio, check, fix
from podcastificator.editdoc import parse_mmss
from podcastificator.cutlist import CutList, Piece, Source, fit, syllables, word_times
from podcastificator.transcribe import Word

SLOW, BRISK, MUSIC = Path("001_Host.wav"), Path("002_Guest.wav"), Path("intro.mp3")


def cut(*pieces, gap=0.0):
    return CutList(tuple(pieces), gap, ("an edit note",))


def speeds(c):
    return {p.source.stem: p.speed for p in c.pieces}


def test_syllables_count_vowel_groups():
    assert syllables("Cuité") == 2 and syllables("bom") == 1 and syllables("prefeitura") == 4
    assert syllables("…") == 0 and syllables("hmm") == 1


def test_under_max_nothing_changes():
    c = cut(Piece(SLOW, ((0, 10),), 20), Piece(BRISK, ((0, 10),), 50))
    out = fit(c, 30, 1.2)
    assert speeds(out) == {"001_Host": 1.0, "002_Guest": 1.0} and out.notes == ("an edit note",)


def test_the_slowest_clip_is_sped_up_first_and_the_brisk_one_stays():
    c = cut(Piece(SLOW, ((0, 10),), 20), Piece(BRISK, ((0, 10),), 50))   # 2 vs 5 syllables/s
    out = fit(c, 19, 1.2)
    assert out.duration == pytest.approx(19, abs=0.01)
    assert speeds(out)["002_Guest"] == 1.0 and speeds(out)["001_Host"] == pytest.approx(10 / 9, abs=0.002)
    assert out.notes[0] == "an edit note" and "001_Host ×1.11" in out.notes[1]
    assert not any(n.startswith("OVER") for n in out.notes)


def test_paces_level_out_before_the_brisk_clip_is_touched():
    c = cut(Piece(SLOW, ((0, 10),), 40), Piece(BRISK, ((0, 10),), 44))   # 4 vs 4.4 syllables/s
    out = fit(c, 18.5, 1.2)
    s, b = out.pieces
    assert s.speed > b.speed > 1.0                                        # both, the slow one more
    assert s.syllables / s.duration == pytest.approx(b.syllables / b.duration, rel=0.01)   # to one pace


def test_still_over_at_the_limit_says_so_and_music_is_never_sped_up():
    c = cut(Piece(MUSIC, ((0, 10),)), Piece(SLOW, ((0, 10),), 20), gap=1.0)
    out = fit(c, 15, 1.15)
    assert speeds(out) == {"intro": 1.0, "001_Host": 1.15}
    assert any(n.startswith("OVER max duration") and "even at ×1.15" in n for n in out.notes)


def test_off_keeps_the_plain_over_note_and_refitting_redoes_speeds():
    c = cut(Piece(SLOW, ((0, 10),), 20))
    assert [n for n in fit(c, 8, 1.0).notes if n.startswith("OVER")] == ["OVER max duration by 2s (0.2 min > 0 min)"]
    once = fit(c, 9.5, 1.2)
    assert speeds(fit(once, 9.5, 1.2)) == speeds(once) and speeds(fit(once, 20, 1.2))["001_Host"] == 1.0


def test_auto_fix_keeps_the_pace_and_check_maps_sped_up_time_back_to_the_clip(monkeypatch):
    monkeypatch.setattr(audio, "SR", 8000)
    x = np.random.default_rng(0).uniform(-0.3, 0.3, 8000 * 4).astype(np.float32)
    c = fix.tidy(cut(Piece(SLOW, ((0.0, 4.0),), 8)), 0.9, load=lambda p: x)
    assert c.pieces[0].syllables == 8
    sped = fit(c, 2.0, 2.0)
    assert sped.pieces[0].speed == 2.0
    assert check.locate(sped, 1.0) == "001_Host @ 0:02.0"


def test_tempo_shortens_audio_by_the_speed():
    x = np.sin(np.arange(audio.SR * 2) / 20).astype(np.float32)
    assert len(audio.tempo(x, 1.25)) / audio.SR == pytest.approx(1.6, abs=0.05)
    assert audio.tempo(x, 1.0) is x


def test_word_times_follow_spans_gaps_and_speed():
    words = [Word(0.0, 1.0, "a", 0), Word(2.0, 3.0, "b", 0), Word(5.0, 6.0, "c", 0)]
    clips = {"001": Source(Path("1.wav"), 6, words), "002": Source(Path("2.wav"), 6, words)}
    cut = CutList((Piece(Path("intro.wav"), ((0, 4),)), Piece(Path("1.wav"), ((0, 1.5), (5, 6))),
                   Piece(Path("2.wav"), ((2, 3),), speed=2.0)), gap=0.5, notes=())
    assert word_times(cut, clips) == [(4.5, 5.5, "001", 0), (6.0, 7.0, "001", 2), (7.5, 8.0, "002", 1)]


def test_target_below_the_limit_is_the_goal():
    c = cut(Piece(SLOW, ((0, 10),), 20), Piece(BRISK, ((0, 10),), 50))
    out = fit(c, 19, 1.2, target=18)
    assert out.duration == pytest.approx(18, abs=0.01)
    assert fit(c, 19, 1.2).duration == pytest.approx(19, abs=0.01)


def test_target_out_of_reach_says_how_much_is_missing():
    c = cut(Piece(SLOW, ((0, 10),), 20), Piece(BRISK, ((0, 10),), 50))
    out = fit(c, 19, 1.05, target=17)
    assert out.duration == pytest.approx(20 / 1.05, abs=0.01)
    assert any(n.startswith("OVER target 0:17 by ") and "even at ×1.05" in n for n in out.notes)


def test_target_not_positive_is_refused():
    c = cut(Piece(SLOW, ((0, 10),), 20))
    for bad in (0, -3):
        with pytest.raises(ValueError):
            fit(c, 20, 1.2, target=bad)


def test_target_above_the_limit_speeds_up_less_and_one_past_the_length_not_at_all():
    c = cut(Piece(SLOW, ((0, 10),), 20), Piece(BRISK, ((0, 10),), 50))   # 20 s as recorded
    out = fit(c, 18, 1.2, target=19)
    assert out.duration == pytest.approx(19, abs=0.01) and not any(n.startswith("OVER") for n in out.notes)
    assert speeds(fit(c, 18, 1.2, target=25)) == {"001_Host": 1.0, "002_Guest": 1.0}
    assert any(n.startswith("OVER target 0:19 by ") for n in fit(c, 18, 1.02, target=19).notes)


def test_parse_mmss():
    assert parse_mmss("12:10") == 730 and parse_mmss(" 0:05 ") == 5 and parse_mmss("90") == 90
    for bad in ("", "12:", "1:75", "abc", "-1:00"):
        with pytest.raises(ValueError):
            parse_mmss(bad)
