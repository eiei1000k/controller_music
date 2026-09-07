import unittest

from piano_roll import (RollNote, notes_to_roll, percussion_preview_pattern,
                        roll_to_notes, tempo_map_to_steps, tempo_steps_to_map)


class PianoRollConversionTests(unittest.TestCase):
    def test_notes_to_roll_keeps_rests_as_positions(self):
        source = [
            {"note": "C4", "length": 2},
            {"note": "R", "length": 1},
            {"note": "E4", "length": 1},
        ]
        self.assertEqual(notes_to_roll(source), [RollNote("C4", 0, 2), RollNote("E4", 3, 1)])

    def test_notes_are_scaled_to_finer_grid(self):
        source = [{"note": "C4", "length": 1}, {"note": "D4", "length": 2}]
        self.assertEqual(notes_to_roll(source, scale=4), [
            RollNote("C4", 0, 4), RollNote("D4", 4, 8)
        ])

    def test_roll_to_notes_inserts_rests(self):
        roll = [RollNote("G4", 4, 2), RollNote("C4", 0, 1)]
        self.assertEqual(roll_to_notes(roll), [
            {"note": "C4", "length": 1},
            {"note": "R", "length": 3},
            {"note": "G4", "length": 2},
        ])

    def test_overlapping_note_is_skipped_for_monophonic_format(self):
        roll = [RollNote("C4", 0, 4), RollNote("E4", 2, 1)]
        self.assertEqual(roll_to_notes(roll), [{"note": "C4", "length": 4}])

    def test_percussion_round_trip(self):
        source = [{"note": "K", "length": 4}, {"note": "H", "length": 2}]
        self.assertEqual(roll_to_notes(notes_to_roll(source)), source)

    def test_every_percussion_symbol_has_preview_sound(self):
        for symbol in "KSHT":
            self.assertTrue(percussion_preview_pattern(symbol))

    def test_tempo_map_uses_64th_note_grid(self):
        changes = tempo_map_to_steps([{"at": 0, "bpm": 120}, {"at": 2.5, "bpm": 175}], 120)
        self.assertEqual(changes, [{"step": 0, "bpm": 120.0}, {"step": 40, "bpm": 175.0}])
        self.assertEqual(tempo_steps_to_map(changes), [{"at": 0.0, "bpm": 120.0},
                                                       {"at": 2.5, "bpm": 175.0}])


if __name__ == "__main__":
    unittest.main()
