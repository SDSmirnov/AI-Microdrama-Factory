"""Openrouter image size behavior."""
import unittest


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
