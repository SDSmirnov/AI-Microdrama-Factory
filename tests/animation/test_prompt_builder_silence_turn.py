"""Prompt builder silence turn behavior."""
import unittest
from lib.animation.prompt_builder import build_video_prompt


class VideoPromptTests(unittest.TestCase):
    SCENE = {'location': 'Post', 'scene_logline': 'Lin watches; the lights die at P4.', 'turn_panel': 4}

    def test_a_silent_clip_is_not_told_to_pause_after_spoken_lines(self):
        silent = build_video_prompt({'motion_intent': 'Lin waits.'}, [], [], 4)
        self.assertNotIn('silence after each spoken line', silent)
        self.assertIn('Silence lock', silent)
        self.assertIn('silence after each spoken line', build_video_prompt({'voiceover': 'Тишина.'}, [], [], 4))

    def test_only_the_turn_panel_is_told_of_the_turn(self):
        p1 = build_video_prompt({'motion_intent': 'Lin waits.', 'panel_index': 1}, [], [], 4, scene=self.SCENE)
        self.assertNotIn('turns at P', p1)
        self.assertNotIn("scene's turn", p1)
        p4 = build_video_prompt({'motion_intent': 'The lights die.', 'panel_index': 4}, [], [], 4, scene=self.SCENE)
        self.assertIn("This shot is the scene's turn.", p4)
