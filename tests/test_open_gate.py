"""Open gate (AI_SKETCH_CROP): a portrait panel rendered at 4:3 and cropped to its own aspect."""
import dataclasses
import io
import math
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from PIL import Image

from lib.studio import blocking_sketch, room_blocking
from lib.studio.artist import panels
from lib.studio.blocking import gate_fits, gate_width
from tests.test_room_blocking import REFS, actor, panel


def png(width: int, height: int) -> bytes:
    """Left half red, right half blue, a green column at the centre."""
    img = Image.new('RGB', (width, height), 'red')
    img.paste('blue', (width // 2, 0, width, height))
    img.paste('lime', (width // 2 - 2, 0, width // 2 + 2, height))
    out = io.BytesIO()
    img.save(out, format='PNG')
    return out.getvalue()


def mode(value: str):
    return mock.patch.dict(os.environ, {'AI_SKETCH_CROP': value})


class GateGeometryTests(unittest.TestCase):
    def test_gate_spans_four_thirds_of_a_portrait_frame(self):
        self.assertAlmostEqual(gate_width((9, 16)), 64 / 27)

    def test_gate_fits_up_to_53_degrees_of_a_9_16_frame(self):
        self.assertTrue(gate_fits((9, 16), 53.0))
        self.assertFalse(gate_fits((9, 16), 54.0))
        self.assertTrue(gate_fits((9, 16), 37.0 * 1.4))  # the widest close lens: an MS over a shoulder


class GatedTests(unittest.TestCase):
    def test_none_and_unknown_values_never_gate(self):
        for value in ('', 'none', '1', 'yes'):
            with mode(value):
                self.assertFalse(blocking_sketch.gated({'scale': 'CU'}, '9:16'), value)

    def test_close_gates_close_scales_only(self):
        with mode('close'):
            self.assertTrue(blocking_sketch.gated({'scale': 'MS'}, '9:16'))
            self.assertFalse(blocking_sketch.gated({'scale': 'WS'}, '9:16'))

    def test_landscape_frames_never_gate(self):
        with mode('all'):
            self.assertFalse(blocking_sketch.gated({'scale': 'CU'}, '16:9'))

    def test_all_gates_a_wide_shot_only_when_its_lens_fits(self):
        narrow = SimpleNamespace(camera=SimpleNamespace(hfov=45.0))
        wide = SimpleNamespace(camera=SimpleNamespace(hfov=60.0))
        with mode('all'):
            self.assertTrue(blocking_sketch.gated({'scale': 'WS'}, '9:16', narrow))
            self.assertFalse(blocking_sketch.gated({'scale': 'WS'}, '9:16', wide))


class CropTests(unittest.TestCase):
    def test_a_4_3_image_is_cut_to_its_centred_9_16_strip(self):
        with Image.open(io.BytesIO(blocking_sketch.gate_crop(png(1600, 1200), '9:16'))) as out:
            self.assertEqual(out.size, (675, 1200))
            self.assertEqual(out.getpixel((337, 600)), (0, 255, 0))  # the centre stays the centre
            self.assertEqual(out.getpixel((0, 600)), (255, 0, 0))
            self.assertEqual(out.getpixel((674, 600)), (0, 0, 255))

    def test_the_crop_follows_the_returned_size_not_the_asked_one(self):
        with Image.open(io.BytesIO(blocking_sketch.gate_crop(png(1024, 1024), '9:16'))) as out:
            self.assertEqual(out.size, (576, 1024))

    def test_an_image_no_wider_than_the_frame_is_kept(self):
        tall = png(900, 1600)
        self.assertEqual(blocking_sketch.gate_crop(tall, '9:16'), tall)


class GateSketchTests(unittest.TestCase):
    def blocking(self):
        b = room_blocking.panel_blocking(panel(actor('Max', 'at the [long-sofa]'), scale='CU'), None, REFS.get, '9:16')
        return dataclasses.replace(b, view_aspect=16 / 9)

    def test_gate_sketch_spans_the_render_unmarked(self):
        band = room_blocking.sketch_spec(self.blocking())['views'][0]
        gate = room_blocking.sketch_spec(dataclasses.replace(self.blocking(), gate=True))['views'][0]
        self.assertIn('frame_width_px', band)  # the band sketch is dimmed outside its frame
        self.assertNotIn('frame_width_px', gate)
        self.assertAlmostEqual(gate['width_px'] / gate['height_px'], 4 / 3, delta=0.01)
        cam = self.blocking().camera.hfov  # the same camera, widened to the gate at the frame's height
        self.assertAlmostEqual(math.tan(math.radians(gate['hfov_degrees']) / 2),
                               math.tan(math.radians(cam) / 2) * gate_width((9, 16)))

    def test_gate_block_drops_the_band_note(self):
        gate = blocking_sketch.block_text(dataclasses.replace(self.blocking(), gate=True), with_sketch=True)
        self.assertNotIn('undimmed central band', gate)
        self.assertIn('spans the whole image you render', gate)
        self.assertIn('undimmed central band', blocking_sketch.block_text(self.blocking(), with_sketch=True))


class RenderTests(unittest.TestCase):
    def test_gated_render_asks_4_3_and_returns_crop_and_full(self):
        llm = mock.Mock()
        llm.make_image.return_value = png(1600, 1200)
        crop, full = panels.make_panel_image(llm, 'p', [], '9:16', '2K', gate=True)
        self.assertEqual(llm.make_image.call_args.kwargs['aspect_ratio'], '4:3')
        self.assertEqual(full, llm.make_image.return_value)
        with Image.open(io.BytesIO(crop)) as img:
            self.assertEqual(img.size, (675, 1200))

    def test_ungated_render_asks_the_panel_aspect(self):
        llm = mock.Mock()
        llm.make_image.return_value = png(900, 1600)
        crop, full = panels.make_panel_image(llm, 'p', [], '9:16', '2K', gate=False)
        self.assertEqual(llm.make_image.call_args.kwargs['aspect_ratio'], '9:16')
        self.assertIsNone(full)
        self.assertEqual(crop, llm.make_image.return_value)

    def test_failed_gated_render_returns_nothing(self):
        llm = mock.Mock()
        llm.make_image.return_value = None
        self.assertEqual(panels.make_panel_image(llm, 'p', [], '9:16', '2K', gate=True), (None, None))

    def test_an_ungated_render_drops_a_stale_gate_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / '001_01_static.png'
            panels._save_panel(out, b'crop', b'full')
            self.assertEqual(blocking_sketch.gate_path(out).read_bytes(), b'full')
            panels._save_panel(out, b'native', None)
            self.assertFalse(blocking_sketch.gate_path(out).exists())

    def test_gated_prompt_asks_the_gate_and_states_the_strip(self):
        scene = {'scene_id': 1, 'location': 'Cafe', 'panels': []}
        p = {'panel_index': 1, 'visual_start': 'Max sits.', 'state': {'actors': []}}
        gated = panels._build_panel_prompt(scene, p, 'static', {}, '9:16', gate=True)
        native = panels._build_panel_prompt(scene, p, 'static', {}, '9:16')
        self.assertIn('(4:3)', gated)
        self.assertIn('OPEN GATE', gated)
        self.assertNotIn('VERTICAL PORTRAIT', gated)
        self.assertIn('(9:16)', native)
        self.assertNotIn('OPEN GATE', native)


if __name__ == '__main__':
    unittest.main()
