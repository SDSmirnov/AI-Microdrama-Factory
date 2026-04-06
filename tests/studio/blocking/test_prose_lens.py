"""The scale and lens of lights_and_camera follow the computed header."""
import unittest

from lib.studio.geometry.blocking.annotation import with_lens


class ProseLensTests(unittest.TestCase):
    def test_the_prose_takes_the_headers_scale_and_lens(self):
        """Billionaire S3P4: 'MS … 35mm' beside a computed 'CU 107mm' gave the video prompt two lenses."""
        self.assertEqual(with_lens('MS, eye-level, 35mm from behind; warm key.', 'CU 107mm eye-level cam@rear'),
                         'CU, eye-level, 107mm from behind; warm key.')

    def test_a_film_gauge_and_other_words_stay(self):
        text = 'Medium two-shot, grain of 35mm film, soft key.'
        self.assertEqual(with_lens(text, 'MS 36mm eye-level'), text)
