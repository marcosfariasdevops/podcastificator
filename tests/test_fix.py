"""Auto fix moves cut edges off speech and shortens pauses Whisper hid, measured from the audio."""

from pathlib import Path

import numpy as np
import pytest

from podcastificator import audio, check, fix
from podcastificator.cutlist import CutList, Piece

SR = 8000
A = Path("001_Host.wav")


@pytest.fixture(autouse=True)
def rate(monkeypatch):
    monkeypatch.setattr(audio, "SR", SR)


def tone(s: float) -> np.ndarray:
    return np.random.default_rng(0).uniform(-0.3, 0.3, int(s * SR)).astype(np.float32)


def gap(s: float) -> np.ndarray:
    return np.zeros(int(s * SR), np.float32)


def tidy(spans, x, max_pause=0.9):
    return fix.tidy(CutList((Piece(A, tuple(spans)),), 0.35, ()), max_pause, load=lambda p: x).pieces[0].spans


def test_an_end_edge_on_a_word_tail_moves_into_the_pause_after_it():
    x = np.concatenate([tone(1.0), gap(0.5), tone(1.0)])           # word ends at 1.0, next starts at 1.5
    (a, b), (c, d) = tidy([(0.0, 0.9), (1.5, 2.5)], x)            # Whisper said the word ended at 0.84
    assert a == 0.0 and b == pytest.approx(1.0 + fix.SETTLE, abs=0.011)
    assert (c, d) == (1.5, 2.5)                                    # starts on silence already
    fixed = CutList((Piece(A, ((a, b), (c, d))),), 0.35, ())
    assert check.hard_cuts(fixed, load=lambda p: x)[1] == []     # the check agrees


def test_a_start_edge_moves_back_to_the_word_onset_but_not_into_the_span_before():
    x = np.concatenate([tone(1.0), gap(0.1), tone(1.0)])
    (_, b), (c, _) = tidy([(0.0, 1.05), (1.2, 2.1)], x)           # second span starts 0.1 s late
    assert c == pytest.approx(1.1 - fix.SETTLE, abs=0.011) and c >= b


def test_edges_already_quiet_and_the_recordings_own_edges_stay():
    x = np.concatenate([gap(0.3), tone(1.0), gap(0.5)])
    assert tidy([(0.0, 1.8)], x) == ((0.0, 1.8),)
    assert tidy([(0.2, 1.5)], x) == ((0.2, 1.5),)


def test_connected_speech_cuts_at_the_quietest_moment():
    x = np.concatenate([tone(1.0), tone(0.05) * 0.1, tone(1.0)])   # a dip, never silent
    (_, b), = tidy([(0.0, 0.95)], x)
    assert 1.0 <= b <= 1.05


def test_a_tiny_cut_in_connected_speech_whose_edges_meet_is_dropped():
    x = np.concatenate([tone(1.0), tone(0.05) * 0.1, tone(1.0)])   # Whisper saw a pause here; there is none
    spans = tidy([(0.0, 1.01), (1.03, 2.05)], x)
    assert spans == ((0.0, 2.05),)
    assert check.hard_cuts(CutList((Piece(A, spans),), 0.35, ()), load=lambda p: x) == (0, [])


def test_a_long_pause_inside_a_span_is_cut_to_max_pause():
    x = np.concatenate([tone(1.0), gap(3.0), tone(1.0)])
    spans = tidy([(0.0, 5.0)], x, max_pause=0.8)
    assert spans == ((0.0, pytest.approx(1.4)), (pytest.approx(3.6), 5.0))
    assert sum(b - a for a, b in spans) == pytest.approx(2.8)
