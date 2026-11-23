"""Screenplay notes in motion_prompt never reach the video model (Match.In.Hell run 2 review)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.animation.prompt_builder import _action_timing, clean_motion, off_screen

MOTION = ("0s GROOM: steps over the threshold. 1s→3s: Groom lowers Bride 20 cm.\n"
          "MATCH CUT: the vertical gold strip between the leaves → next panel's hand's-width gold strip at frame-right.\n"
          "OFF-FRAME: Reporter is off-frame.\n\n"
          "AMBIENT: guests off-frame behind the camera — only their flash bursts on the door leaves. "
          "Corporal-Yuan and Lin-Wei-ming are off-frame.")


class EditNoteTests(unittest.TestCase):
    def test_match_cut_and_off_frame_notes_are_cut(self):
        text = clean_motion(MOTION)
        for gone in ('MATCH CUT', 'OFF-FRAME', 'next panel', 'Reporter', 'Corporal-Yuan'):
            self.assertNotIn(gone, text)
        self.assertIn('Groom lowers Bride 20 cm.', text)
        self.assertIn('guests off-frame behind the camera', text)  # a description, not a note

    def test_action_timing_carries_the_clean_motion(self):
        self.assertNotIn('MATCH CUT', _action_timing({'motion_prompt': MOTION}, 5))

    def test_an_off_frame_note_does_not_cancel_the_off_screen_lock(self):
        panel = {'motion_prompt': MOTION, 'state': {'actors': [{'name': 'Reporter', 'in_frame': False}]}}
        self.assertEqual(off_screen(panel), ['Reporter'])


if __name__ == '__main__':
    unittest.main()
