"""Render3d: PyVista rendering and scene sidecars."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
import pytest
from PIL import Image
from lib.studio.geometry.vehicles import vehicle_geometry as vg, car_body, car_people, car_shots
from lib.studio.geometry.render3d import shapes
from lib.studio.geometry.render3d.engines.pyvista import PyVistaEngine
from lib.studio.geometry.rooms.room_sketch import build_sketch_spec


ANCHORS = {'room_m': [6, 5], 'objects': [
    {'id': 'dining-table', 'label': 'Dining table', 'x': 0.5, 'y': 0.6, 'z': 0.2, 'width_x': 0.3, 'depth_y': 0.2},
    {'id': 'tall-cabinet', 'label': 'Tall cabinet', 'x': 0.1, 'y': 0.9, 'z': 0.5, 'width_x': 0.1, 'depth_y': 0.1},
]}


def view(position, target, **extra):
    return {'name': 'v', 'suffix': 'View-From-Entrance', 'position_m': position, 'target_m': target,
            'forward': [0, 1], 'hfov_degrees': 60, 'width_px': 576, 'height_px': 1024, **extra}


def car_job(shot='front-center-back'):
    body = car_body.BODIES['suv']
    occ = (car_people.Occupant('Kid', 'rear-left', 'red', '#d62828', 'rear-right'), car_people.Occupant('Girl', 'rear-right', 'blue', '#1d6fd6'))
    cam = car_shots.build_camera(shot, body, 'lhd', 'WS', (9, 16), 'rear-left')
    return vg.sketch_spec(vg.Blocking('SUV', 'suv', 'lhd', shot, 't', cam, occ, (9, 16)))


class PyVistaEngineTests(unittest.TestCase):
    def test_empty_batch_is_a_no_op(self):
        with mock.patch.dict(sys.modules, {'pyvista': None}):  # importing it would raise
            PyVistaEngine().render([])

    def test_lights_follow_the_outdoor_flag(self):
        from lib.studio.geometry.render3d.engines import pyvista as eng
        self.assertEqual(len(eng.LIGHTS['outdoor'][1]), 2)  # key + fill sun, unshadowed
        self.assertEqual(len(eng.LIGHTS['enclosed'][1]), 1)  # walls shadow the key sun
        self.assertGreater(eng.LIGHTS['enclosed'][0], eng.LIGHTS['outdoor'][0])

    @pytest.mark.render3d
    def test_renders_headless_at_the_view_size(self):
        scene = shapes.car_scene(car_job())
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {'DISPLAY': '', 'WAYLAND_DISPLAY': ''}):
            out = Path(tmp) / 'car.png'
            PyVistaEngine().render([(scene, out)])
            with Image.open(out) as img:
                self.assertEqual(img.size, (scene.view.width_px, scene.view.height_px))
                self.assertGreater(len(set(img.convert('L').getdata())), 20)  # drawn, not a blank frame

    def test_sketch_cache_key_names_the_engine(self):
        from lib.studio.geometry.blocking.blocking_sketch import sketch_path
        b = vg.Blocking('SUV', 'suv', 'lhd', 'mirror-back', 't',
                        car_shots.build_camera('mirror-back', car_body.BODIES['suv'], 'lhd', 'WS', (9, 16)),
                        (car_people.Occupant('A', 'driver'),), (9, 16))
        path = sketch_path(Path('/x'), b)
        with mock.patch.object(PyVistaEngine, 'name', 'other'):
            self.assertNotEqual(sketch_path(Path('/x'), b), path)


class SceneJsonSidecarTest(unittest.TestCase):
    """The viewer's .scene.json must reach the committed PNG's folder, not die in the renderer's temp dir."""

    def setUp(self):
        self.staged, self.final = (Path(tempfile.mkdtemp()) for _ in range(2))
        self.inner = mock.Mock(name='engine')
        self.inner.name = 'fake'
        spec = build_sketch_spec(ANCHORS, [], {})
        spec['views'] = [view([3, 0.3, 1.5], [3, 5, 1.5])]
        self.scene = shapes.room_scenes(spec)[0]

    def test_sidecar_follows_png_from_staging_to_final(self):
        from lib.studio.geometry.render3d.factory import _SceneJsonExport, commit_sidecar
        png = self.staged / 'room-view-from-entrance.sketch.png'
        _SceneJsonExport(self.inner).render([(self.scene, png)])
        self.inner.render.assert_called_once()
        commit_sidecar(png, self.final / png.name)
        data = json.loads((self.final / 'room-view-from-entrance.sketch.scene.json').read_text())
        self.assertEqual(len(data['meshes']), len(self.scene.meshes))
        self.assertEqual(data['view']['hfov'], 60)
        self.assertFalse(png.with_suffix('.scene.json').exists())

    def test_scene_without_camera_writes_nothing(self):
        from lib.studio.geometry.render3d.factory import _SceneJsonExport
        self.scene.view = None
        png = self.staged / 'x.png'
        _SceneJsonExport(self.inner).render([(self.scene, png)])
        self.assertFalse(png.with_suffix('.scene.json').exists())
        self.inner.render.assert_called_once()

    def test_commit_without_staged_sidecar_is_a_no_op(self):
        from lib.studio.geometry.render3d.factory import commit_sidecar
        commit_sidecar(self.staged / 'x.png', self.final / 'x.png')
        self.assertEqual(list(self.final.iterdir()), [])
