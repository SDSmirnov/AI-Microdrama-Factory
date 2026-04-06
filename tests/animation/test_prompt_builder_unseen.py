"""Prompt builder unseen behavior."""
import unittest


class UnseenWatchersTests(unittest.TestCase):
    def panel(self, **extra):
        watcher = {'name': 'Janet', 'in_frame': False, 'pos': {'x_m': 3.2, 'y_m': 32.5}}
        return {'state': {'actors': [{'name': 'Netman', 'in_frame': True}, watcher]},
                'visual_start': 'MS 36mm eye-level\nNetman: standing\nJanet: seated, gaze:sand-floor',
                'visual_end': 'Netman: falling\nJanet: seated, chin lifted',
                'motion_prompt': '0s Janet: seated.\n2.0s→2.8s: Netman folds; CONCURRENT: Janet chin lifts 5°\n'
                                 '2.8s→4.0s: Netman collapses; Janet chest rises.', **extra}

    def test_a_watcher_the_blocking_leaves_out_stays_out_of_the_clip(self):
        """S5P2: the couple in the stands acted in Pass 3's motion, so the clip took their refs and drew them by the
        fighters the frame held."""
        from lib.animation.prompt_builder import off_screen, without_unseen
        p = self.panel()
        self.assertEqual(off_screen(p), ['Janet'])
        shot = without_unseen(p)
        self.assertNotIn('Janet', shot['visual_start'] + shot['visual_end'] + shot['motion_prompt'])
        self.assertEqual(shot['motion_prompt'], '2.0s→2.8s: Netman folds.\n2.8s→4.0s: Netman collapses.')

    def test_the_blocking_lets_them_walk_in(self):
        from lib.animation.prompt_builder import off_screen
        self.assertEqual(off_screen(self.panel(screen_directions=['Janet enters from the left'])), [])

    def test_walking_into_the_end_frame_still_enters(self):
        from lib.animation.prompt_builder import off_screen
        p = self.panel()
        p['visual_start'] = 'MS 36mm eye-level\nNetman: standing'
        self.assertEqual(off_screen(p), [])
