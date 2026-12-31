from dataclasses import dataclass
import unittest

from podcastificator.split_remap import PieceTranscript, UnmappedEdit, remap_edits


@dataclass
class Word:
    start: float
    end: float
    text: str


class RemapTest(unittest.TestCase):
    def test_transfer_cut_keep_and_correction(self):
        old = [Word(1, 1.4, "hello"), Word(2, 2.4, "um"), Word(6, 6.4, "world")]
        parts = [PieceTranscript("a", 0, 5, [Word(1.02, 1.42, "Hello"), Word(2, 2.4, "um")]),
                 PieceTranscript("b", 5, 10, [Word(1.02, 1.42, "world")])]
        defaults = {"a": {1}, "b": set()}
        cut, text = remap_edits(old, parts, {2}, {1}, {0: "Olá"}, defaults)
        self.assertEqual(cut, {"a": set(), "b": {0}})
        self.assertEqual(text, {"a": {0: "Olá"}})
        self.assertEqual(defaults, {"a": {1}, "b": set()})

    def test_reject_edited_word_crossing_boundary(self):
        with self.assertRaises(UnmappedEdit):
            remap_edits([Word(4.8, 5.2, "word")],
                        [PieceTranscript("a", 0, 5, []), PieceTranscript("b", 5, 10, [])],
                        {0}, set(), {}, {"a": set(), "b": set()})

    def test_reject_ambiguous_repeated_new_word(self):
        with self.assertRaises(UnmappedEdit):
            remap_edits([Word(1, 1.4, "word")],
                        [PieceTranscript("a", 0, 5, [Word(1, 1.3, "word"), Word(1.1, 1.4, "word")])],
                        {0}, set(), {}, {"a": set()})

    def test_reject_ambiguous_old_word(self):
        with self.assertRaises(UnmappedEdit):
            remap_edits([Word(1, 1.3, "word"), Word(1.1, 1.4, "word")],
                        [PieceTranscript("a", 0, 5, [Word(1, 1.4, "word")])],
                        {0}, set(), {}, {"a": set()})

    def test_reject_different_token(self):
        with self.assertRaises(UnmappedEdit):
            remap_edits([Word(1, 1.4, "word")],
                        [PieceTranscript("a", 0, 5, [Word(1, 1.4, "different")])],
                        {0}, set(), {}, {"a": set()})


if __name__ == "__main__":
    unittest.main()
