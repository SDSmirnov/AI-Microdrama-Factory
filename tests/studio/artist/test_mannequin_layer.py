"""Mannequin layer (AI_MANNEQUIN_LAYER=1): a panel renders from IMAGE 1 the location view, IMAGE 2 the blocking sketch,
IMAGE 3 the panel's mannequins over a light grey copy of the view, drawn from the location view's own camera."""
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest
from PIL import Image, ImageDraw


from lib.studio.geometry.blocking import blocking_sketch
from lib.studio.artist import panels
from lib.studio.geometry.blocking.blocking import Camera
from lib.studio.geometry.positions.positions import Pose
from lib.studio.geometry.blocking.room_model import RoomBlocking
from lib.studio.geometry.blocking.prompt_block import blocking_block
from lib.studio.geometry.blocking.sketch_specs import layer_spec, sketch_spec
from lib.studio.geometry.rooms.room_sketch import build_sketch_spec

ROOM_M = (6, 8)
DOOR = {'id': 'entrance-door', 'label': 'Door', 'x': 0.5, 'y': 0.0, 'z': 0.35, 'width_x': 0.15, 'depth_y': 0.0}
from tests.support import make_project, write_variant


def _blocking(y=0.75):
    anchors = {'room_m': list(ROOM_M), 'objects': [DOOR]}
    poses = {'Ann': Pose(0.5, y, 0, 'standing', None, 'placement')}
    camera = Camera((3.0, 0.8, 1.6), (3.0, 6.0, 1.5), 50.0, 30.0)
    return RoomBlocking('Hall', 'View-From-Entrance', camera, poses, ROOM_M, 3.0, anchors, None, (16, 9), 0.0)


class LayerSpecTest(unittest.TestCase):
    def test_the_view_camera_and_the_panel_mannequins(self):
        b = _blocking()
        view = layer_spec(b)['views'][0]
        canon = build_sketch_spec(b.anchors, ['Hall-View-From-Entrance'], {})['views'][0]
        self.assertEqual((view['position_m'], view['hfov_degrees']), (canon['position_m'], canon['hfov_degrees']))
        self.assertEqual(view['mannequins'], sketch_spec(b)['views'][0]['mannequins'])

    def test_the_view_png_proportions(self):
        view = layer_spec(_blocking().__class__(**{**_blocking().__dict__, 'view_aspect': 2.0}))['views'][0]
        self.assertEqual((view['width_px'], view['height_px']), (1024, 512))


class LayerImageTest(unittest.TestCase):
    def test_keeps_the_mannequin_and_drops_lines_redrawn_elsewhere(self):
        with tempfile.TemporaryDirectory() as tmp:
            bare, full = Path(tmp) / 'bare.png', Path(tmp) / 'full.png'
            Image.new('RGB', (100, 60), (180, 180, 180)).save(bare)
            img = Image.new('RGB', (100, 60), (180, 180, 180))
            draw = ImageDraw.Draw(img)
            draw.rectangle((10, 10, 30, 50), fill=(29, 111, 214), outline=(10, 10, 12))  # a blue mannequin, outlined
            draw.line((60, 55, 95, 55), fill=(10, 10, 12))                               # a curb line, redrawn
            img.save(full)
            blocking_sketch._layer(full, bare)
            layer = Image.open(full)
            self.assertEqual(layer.mode, 'RGBA')
            self.assertEqual(layer.getpixel((20, 30)), (29, 111, 214, 255))
            self.assertEqual(layer.getpixel((10, 30))[3], 255)       # its outline stays
            self.assertEqual(layer.getpixel((80, 55)), (0, 0, 0, 0))  # the line does not
            self.assertEqual(layer.getpixel((50, 5)), (0, 0, 0, 0))

    def test_none_for_a_car_or_an_empty_layer(self):
        self.assertIsNone(blocking_sketch.mannequin_layer(object(), Path('.')))
        with tempfile.TemporaryDirectory() as tmp:
            empty = Path(tmp) / 'e.png'
            Image.new('RGBA', (8, 8), (0, 0, 0, 0)).save(empty)
            with mock.patch.object(blocking_sketch, 'panel_sketch', return_value=empty) as render:
                self.assertIsNone(blocking_sketch.mannequin_layer(_blocking(), Path(tmp)))
            self.assertEqual(render.call_args.args[0], blocking_sketch.Layer(_blocking()))

    def test_cached_apart_from_the_blocking_sketch(self):
        b = _blocking()
        self.assertNotEqual(blocking_sketch.sketch_path(Path('/r'), b),
                            blocking_sketch.sketch_path(Path('/r'), blocking_sketch.Layer(b)))

    @pytest.mark.render3d
    def test_engine_renders_a_transparent_layer(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = blocking_sketch.mannequin_layer(_blocking(), Path(tmp))
            alpha = Image.open(path).getchannel('A')
            self.assertIsNotNone(alpha.getbbox())
            self.assertEqual(alpha.getpixel((0, 0)), 0)


class OnViewTest(unittest.TestCase):
    def test_mannequins_in_colour_over_a_light_grey_view(self):
        with tempfile.TemporaryDirectory() as tmp:
            view, layer = Path(tmp) / 'view.png', Path(tmp) / 'layer.png'
            Image.new('RGB', (8, 4), (0, 0, 0)).save(view)
            shape = Image.new('RGBA', (4, 2), (0, 0, 0, 0))
            shape.putpixel((0, 0), (255, 0, 0, 255))
            shape.save(layer)
            out = blocking_sketch.on_view(view, layer)
        self.assertEqual(out.size, (8, 4))  # the layer is scaled onto the view, not the view onto the layer
        grey = 255 - round(255 * blocking_sketch.LAYER_GROUND_KEEP)
        self.assertEqual(out.getpixel((7, 3)), (grey, grey, grey))  # black view: light grey, no colour
        self.assertEqual(out.getpixel((0, 0)), (255, 0, 0))


class PromptTest(unittest.TestCase):
    def test_the_sketch_is_image_2_after_the_background(self):
        self.assertIn('IMAGE 1 is a 3D blocking sketch', blocking_block(_blocking(), True))
        self.assertIn('IMAGE 2 is a 3D blocking sketch', blocking_block(_blocking(), True, image=2))

    def test_order_background_sketch_layer_then_refs_without_the_background(self):
        b = _blocking()
        with tempfile.TemporaryDirectory() as tmp:
            pngs = {}
            for name, colour in (('sketch', 'red'), ('layer', 'blue'), ('view', 'green')):
                pngs[name] = Path(tmp) / f'{name}.png'
                Image.new('RGB', (4, 4), colour).save(pngs[name])
            view = 'Hall-View-From-Entrance'
            project = SimpleNamespace(character_info={view: {'type': 'Room', 'visual_desc': 'hall'}},
                                      character_images={view: pngs['view']}, ref_dir=Path(tmp))
            with mock.patch('lib.studio.artist.panels.panel_blocking', return_value=b), \
                    mock.patch('lib.studio.artist.panels.panel_sketch', return_value=pngs['sketch']), \
                    mock.patch('lib.studio.artist.panels.mannequin_layer', return_value=pngs['layer']), \
                    mock.patch.object(panels, '_panel_anchor_context', return_value=''), \
                    mock.patch.dict(os.environ, {'AI_MANNEQUIN_LAYER': '1', 'AI_BLOCKING': 'sketch'}):
                text, parts, _ = panels._panel_blocking_context({}, {'panel_index': 1}, project, '16:9')
            ref_label = panels._ref_label(view, 'Room', 'hall')
            face, view_copy = object(), object()
            refs = panels._with_sketch(['# library', face, 'FACE', view_copy, ref_label], parts)
        colours = [p.getpixel((0, 0)) for p in refs if isinstance(p, Image.Image)]
        self.assertEqual(colours, [(0, 128, 0), (255, 0, 0), (0, 0, 255)])  # background, sketch, layer
        self.assertEqual(refs[-3:], ['# library', face, 'FACE'])           # the view's own copy left the refs
        self.assertIn('IMAGE 2 is a 3D blocking sketch', text)
        self.assertIn(panels.LAYER_LABEL, refs)
        self.assertEqual(refs[refs.index(panels.LAYER_LABEL) + 1], panels.LAYER_STEPS)  # place first, then frame

    def test_the_background_is_the_panels_variant_never_the_base(self):
        with tempfile.TemporaryDirectory() as tmp:
            view = 'Yard-View-Primary'
            project = make_project(tmp, [(view, 'Outdoor', None)])
            base = Path(project.character_images[view])
            write_variant(project.ref_dir, view, base, 'winter')
            p = {'panel_index': 1, 'location_references': [view], 'location_variations': [{'place': 'Yard', 'variation': 'winter'}]}
            png, text = panels._background_view(view, p, None, project)
            self.assertIn('.variations', str(png))
            self.assertIn('VARIANT', text)
            self.assertIsNone(panels._background_view('Yard-View-Opposite', p, None, project)[0])
            self.assertEqual(panels._background_view(view, {'panel_index': 1}, None, project)[0], str(base))

    def test_flag_off_keeps_the_single_sketch(self):
        sketch = Image.new('RGB', (2, 2))
        self.assertEqual(panels._with_sketch(['r'], sketch), [sketch, panels.SKETCH_LABEL, 'r'])
        self.assertEqual(panels._with_sketch(['r'], None), ['r'])


