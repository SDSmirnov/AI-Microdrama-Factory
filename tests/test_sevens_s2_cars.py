"""Fixes from the Sevens S2 cab-and-street run: an MS on the riders stood in the cab's trunk and the sketch struck the
cab; the cab was struck for standing between the lens and its own riders; an ECU on Janet's hands on the lighter was
filmed as her face from below for Frelaine's eye at the frame's edge."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.studio.blocking import Camera, part_shot
from lib.studio.render3d.shapes import blocks_lens
from lib.studio.room_blocking import _CAR_SKIN_M, _off_car

ROOM = (18.0, 45.0)
CAB = {'x': 10.8 / 18.0, 'y': 12.78 / 45.0, 'yaw': 180}  # along the street, 4.5 m long


class OffCarTests(unittest.TestCase):
    def test_a_closer_street_lens_never_stands_in_the_car(self):
        """S2P8: an MS from the cab's trunk; the sketch struck the cab and left its riders in the air."""
        shot = (Camera((10.84, 10.94, 1.4), (10.84, 12.62, 1.1), 50.0, 30.0), None, 0.0, None)
        moved = _off_car(shot, CAB, 'sedan car', ROOM, {}, None, _CAR_SKIN_M)[0]
        x, y, _ = moved.position
        self.assertTrue(abs(x - 10.8) > 1.8 / 2 or abs(y - 12.78) > 4.5 / 2, moved.position)
        self.assertEqual(moved.target, shot[0].target)

    def test_a_closer_lens_in_the_car_may_look_out_of_it(self):
        """The over-the-shoulder out of the rear window at Janet at the cafe stands in the cab."""
        shot = (Camera((11.2, 12.4, 1.2), (16.5, 14.8, 1.2), 50.0, 30.0), None, 0.0, None)
        self.assertIs(_off_car(shot, CAB, 'sedan car', ROOM, {}, None, _CAR_SKIN_M), shot)

    def test_a_lens_already_off_the_car_stays(self):
        shot = (Camera((10.8, 9.0, 1.4), (10.8, 12.6, 1.1), 50.0, 30.0), None, 0.0, None)
        self.assertIs(_off_car(shot, CAB, 'sedan car', ROOM, {}, None, _CAR_SKIN_M), shot)


class CarStrikeTests(unittest.TestCase):
    def test_the_riders_car_is_never_struck_past_the_lens_space(self):
        cab = {'id': 'lost-cab-exterior', 'category': 'vehicle', 'center_m': [10.8, 12.78, 0.75],
               'size_m': [1.8, 4.5, 1.5], 'yaw_degrees': 0.0}
        self.assertFalse(blocks_lens(cab, (9.59, 10.69, 1.4), (10.84, 12.62, 1.1), reach=1.3))
        self.assertTrue(blocks_lens(cab, (10.8, 12.0, 1.0), (10.8, 15.0, 1.0)))  # a lens in its body


class HandsInsertTests(unittest.TestCase):
    @staticmethod
    def _panel(primary: str, secondary: str) -> dict:
        return {'scale': 'ECU', 'drama_requirements': {'shot_scale': 'ECU', 'focus_priority': {
            'primary_target': primary, 'secondary_target': secondary}}}

    def test_another_persons_face_at_the_edge_keeps_a_hands_insert(self):
        """S2P6: 'Stanton-Frelaine's eye above the gun sight' made Janet's hands on the lighter a face from below."""
        self.assertEqual(part_shot(self._panel("Janet-Marie Patzig's hands on the cigarette lighter",
                                               "Stanton-Frelaine's eye above the gun sight in the foreground")), 'HANDS')

    def test_the_same_persons_face_is_a_face_shot(self):
        self.assertIsNone(part_shot(self._panel("Martin's hands on the sheet", "Martin's eyes")))


if __name__ == '__main__':
    unittest.main()


class RefImageSizeTests(unittest.TestCase):
    """S2P1/P4: nine 2-4 MB PNG refs and the background passed OpenRouter's 30 MB of images (413)."""

    @staticmethod
    def _png(mode: str, size=(1600, 1600)) -> bytes:
        import random
        from io import BytesIO
        from PIL import Image
        rng = random.Random(1)
        im = Image.frombytes(mode, size, bytes(rng.getrandbits(8) for _ in range(size[0] * size[1] * len(mode))))
        buf = BytesIO()
        im.save(buf, format='PNG')
        return buf.getvalue()

    def test_a_heavy_opaque_reference_goes_as_jpeg(self):
        from lib.llm.openrouter import REF_IMAGE_BYTES, _compact
        data = self._png('RGB')
        self.assertGreater(len(data), REF_IMAGE_BYTES)
        out, mime = _compact(data, 'image/png')
        self.assertEqual(mime, 'image/jpeg')
        self.assertLess(len(out), len(data))

    def test_a_layer_with_transparency_and_a_light_image_stay(self):
        from lib.llm.openrouter import _compact
        layer = self._png('RGBA')
        self.assertEqual(_compact(layer, 'image/png'), (layer, 'image/png'))
        small = self._png('RGB', (64, 64))
        self.assertEqual(_compact(small, 'image/png'), (small, 'image/png'))


class VideoPayloadSizeTests(unittest.TestCase):
    """S2P1 video: an 18 MB submit of five 1-4 MB PNG refs timed out at 60 s, three times."""

    def test_heavy_refs_go_as_jpeg_and_the_start_frame_as_it_is(self):
        from lib.llm.openrouter import build_video_payload
        heavy = RefImageSizeTests._png('RGB')
        body = build_video_payload('x', heavy, reference_images=[heavy])
        start, ref = body['input_references']
        self.assertTrue(start['image_url']['url'].startswith('data:image/png'))
        self.assertTrue(ref['image_url']['url'].startswith('data:image/jpeg'))
