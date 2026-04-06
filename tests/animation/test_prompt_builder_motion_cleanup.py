"""Prompt builder motion cleanup behavior."""
import unittest
import unittest.mock
from lib.animation.prompt_builder import clean_motion
from lib.studio.screenwriter.passes import _setup


class PromptTextTests(unittest.TestCase):
    def test_off_frame_notes_go_but_actions_stay(self):
        text = "Evelin's body is off-frame at frame-left. He walks off-frame. At 2s he turns while she is off-frame."
        self.assertEqual(clean_motion(text), 'He walks off-frame. At 2s he turns while she is off-frame.')

    def test_setup_is_cut_at_a_word(self):
        self.assertEqual(_setup('facing the fireplace', cap=14), 'facing the…')
        self.assertEqual(_setup('short'), 'short')
