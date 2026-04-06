"""Prompt builder headers behavior."""
import unittest
from lib.animation.prompt_builder import _parse_header, _spatial_blocking


class HeaderTests(unittest.TestCase):
    def test_bracketed_lens_and_angle_parse_and_near_is_no_anchor(self):
        m = _parse_header('[MS] [53]mm [low-angle] cam@near exit-door\nLIGHT: key left')
        self.assertEqual((m['scale'], m['lens'], m['angle'], m['anchor']), ('MS', '53', 'low-angle', 'exit-door'))
        self.assertEqual(_parse_header('[SCALE] WS 24mm eye-level cam@[center]')['anchor'], 'center')

    def test_light_lines_stay_out_of_spatial_blocking_even_without_a_header(self):
        vs = 'free prose\nLIGHT: key left'
        text = _spatial_blocking({'visual_start': vs, 'vs_clean': 'free prose', 'header': None, 'panel': {}})
        self.assertNotIn('LIGHT:', text)
