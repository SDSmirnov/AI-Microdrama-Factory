"""Panel lint lighting behavior."""
import unittest
from lib.studio.qa import panel_lint
from lib.studio.screenwriter.episodes import _episode_narrative_block


class LightTests(unittest.TestCase):
    RULES = 'ACTIVE LIGHTING: Pitch-black night; no streetlights.\nSTATE CHANGES THIS EPISODE:\n• Swarm landed.'

    def test_a_streetlight_the_episode_keeps_dark_is_flagged(self):
        p2 = {'lighting_master': 'faint inland sodium streetlight back-scatter', 'panels': [
            {'panel_index': 1, 'visual_start': 'LIGHT: dead streetlamps along the promenade'}]}
        issues = panel_lint.light_issues(p2, 'Pitch-black night; no streetlights.', 3)
        self.assertEqual([i.panel_index for i in issues], ['scene'])

    def test_a_blackout_during_the_episode_lets_them_burn_before_it(self):
        p2 = {'lighting_master': 'sodium-vapor pools on the promenade that extinguish in waves', 'panels': []}
        self.assertEqual(panel_lint.light_issues(p2, 'Total coastal blackout', 1,
                                                 '• Village streetlights extinguished in waves.'), [])

    def test_passes_after_pass_1_get_the_light_state(self):
        block = _episode_narrative_block({'visual_continuity_rules': self.RULES})
        self.assertIn('ACTIVE LIGHTING', block)
        self.assertIn('no streetlights', block)
