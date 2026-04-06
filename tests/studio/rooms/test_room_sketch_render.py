"""Room sketch: rendering, prompt injection, commits and wiring."""
import argparse
import base64
import io
import itertools
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock
import pytest
from PIL import Image
import lib.commands.setup as setup
from lib.core.project import Project
from lib.llm.openrouter import OpenRouterLLM
from lib.studio.artist.ref_render import _render_single_ref
from lib.studio.artist.room_views import remake_room_refs
from lib.studio.geometry.render3d.engines.pyvista import PyVistaEngine
from lib.studio.geometry.rooms import room_sketch
from lib.studio.geometry.views.view_geometry import _VIEW_CAMERA, _project_image_x
from lib.studio.geometry.rooms.room_sketch import render_sketches
from tests.support import FIXTURES, ROOT


# Trimmed copies of two real room refs (VFE with anchors + derived view JSONs).
FIXTURE = FIXTURES / 'room_sketch'


def _anchors(objects=None, room_m=(5.0, 8.0), **extra):
    return {
        'room_m': list(room_m),
        'objects': objects if objects is not None else [
            {'id': 'near-table', 'x': 0.2, 'y': 0.3, 'z': 0.4,
             'width_x': 0.3, 'depth_y': 0.2, 'facing_degrees_y': 180},
            {'id': 'wall-panel', 'x': 0.8, 'y': 0.7, 'z': 0.7,
             'width_x': 0.02, 'depth_y': 0.02, 'facing_degrees_y': -1},
        ],
        **extra,
    }


class CreateOnlyTests(unittest.TestCase):
    def test_derived_jsons_get_material_reference_without_pngs(self):
        with tempfile.TemporaryDirectory() as tmp:
            ref_dir = Path(tmp)
            name = 'Test-Room'
            (ref_dir / 'test-room.json').write_text(json.dumps({
                'name': name, 'type': 'Room',
                'visual_desc': 'Steel room, 5m wide by 8m deep.',
                'logline_subject_info': 'A test room',
                'video_visual_desc': '', 'style_reference': '',
            }))
            project = Project()
            project.ref_dir = ref_dir
            remake_room_refs(object(), project)
            created = sorted(ref_dir.glob('test-room-view-*.json'))
            self.assertGreaterEqual(len(created), 6)
            self.assertEqual(list(ref_dir.glob('*.png')), [])
            for path in created:
                data = json.loads(path.read_text())
                expected = '' if data['name'].endswith('View-From-Entrance') else (
                    f'{name}-View-From-Entrance'
                )
                self.assertEqual(data['style_reference'], expected, path.name)


class InjectionTests(unittest.TestCase):
    class CapturingLLM:
        def __init__(self):
            self.prompt = ''
            self.refs = []
            self.image_bytes = []
            self.kwargs = {}

        def make_image(self, prompt, refs=None, **kwargs):
            self.prompt = prompt
            self.refs = refs or []
            self.kwargs = kwargs
            # _render_single_ref closes PIL images in finally; snapshot their
            # bytes now so later API-payload checks do not touch closed files.
            for ref in self.refs:
                if hasattr(ref, 'save'):
                    buf = io.BytesIO()
                    ref.save(buf, format='PNG')
                    self.image_bytes.append(buf.getvalue())
            return b'image-bytes'

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ref_dir = Path(self.tmp.name)
        self.project = Project()
        self.project.ref_dir = self.ref_dir
        self.base = 'Test-Room'
        self.entrance = f'{self.base}-View-From-Entrance'
        self.to_entrance = f'{self.base}-View-To-Entrance'
        self.derived = f'{self.base}-View-From-Left-Wall'
        grays = {
            self.entrance: 30,
            self.to_entrance: 60,
            self.derived: 90,
        }
        for name, gray in grays.items():
            # remake-room-refs --json-only leaves style_reference empty for
            # most derived views; injection must supply the truth PNGs itself.
            data = {'name': name, 'type': 'Room', 'visual_desc': 'Steel room.',
                    'style_reference': ''}
            (self.ref_dir / f'{name.lower()}.json').write_text(json.dumps(data))
            Image.new('RGB', (4, 4), (gray, gray, gray)).save(
                self.ref_dir / f'{name.lower()}.png'
            )
        Image.new('RGB', (4, 4), (200, 200, 200)).save(
            room_sketch.sketch_path(self.ref_dir, self.derived)
        )

    def _render(self, name, llm):
        info = json.loads((self.ref_dir / f'{name.lower()}.json').read_text())
        _render_single_ref(info, {}, self.project, llm, force=True)

    def test_sketch_leads_refs_and_prompt_names_all_truths(self):
        llm = self.CapturingLLM()
        self._render(self.derived, llm)
        # 3 images + 3 labels: sketch, VFE, VTE.
        self.assertEqual(len(llm.refs), 6)
        self.assertEqual(llm.refs[0].filename, str(room_sketch.sketch_path(self.ref_dir, self.derived)))
        self.assertIn('IMAGE 1 — GEOMETRY & FRAMING LOCK', llm.refs[1])
        self.assertEqual(llm.refs[2].filename, str(self.ref_dir / f'{self.entrance.lower()}.png'))
        self.assertIn('IMAGE 2 — BASE TRUTH', llm.refs[3])
        self.assertEqual(llm.refs[4].filename, str(self.ref_dir / f'{self.to_entrance.lower()}.png'))
        self.assertIn('IMAGE 3 — SECOND TRUTH', llm.refs[5])
        self.assertIn('TRUTH & FRAMING CONTRACT', llm.prompt)

    def test_vte_uses_vfe_alone_even_when_sketch_exists(self):
        llm = self.CapturingLLM()
        self._render(self.to_entrance, llm)
        self.assertEqual(len(llm.refs), 2)
        self.assertEqual(llm.refs[0].filename, str(self.ref_dir / f'{self.entrance.lower()}.png'))
        self.assertIn('IMAGE 1 — BASE TRUTH', llm.refs[1])
        self.assertNotIn('LAYOUT SKETCH', llm.prompt)
        self.assertIn('180-degree turn', llm.prompt)

    def test_render_prompt_hides_what_is_behind_the_camera(self):
        llm = self.CapturingLLM()
        self._render(self.to_entrance, llm)
        self.assertIn('BEHIND THE CAMERA, NOT VISIBLE: the far wall with its windows', llm.prompt)
        self.assertIn('never print them', llm.prompt)

    def test_room_view_aspect_uses_physical_dimensions(self):
        json_path = self.ref_dir / f'{self.to_entrance.lower()}.json'
        data = json.loads(json_path.read_text())
        data['room_dims'] = [5.0, 8.0]
        data['visual_desc'] = 'Steel room, 2.6 m ceiling.'
        json_path.write_text(json.dumps(data))
        llm = self.CapturingLLM()
        self._render(self.to_entrance, llm)
        # Facing the 5 m entrance wall in a 2.6 m room -> 5:2.6 -> nearest supported 16:9.
        self.assertEqual(llm.kwargs.get('aspect_ratio'), '16:9')
        self.assertIn('FRAMING: this view faces a 5.0 m wide, 2.6 m high wall', llm.prompt)
        self.assertIn('16:9 frame', llm.prompt)

    def test_existing_style_reference_is_not_duplicated(self):
        json_path = self.ref_dir / f'{self.derived.lower()}.json'
        data = json.loads(json_path.read_text())
        data['style_reference'] = self.entrance
        json_path.write_text(json.dumps(data))
        llm = self.CapturingLLM()
        self._render(self.derived, llm)
        self.assertEqual(len(llm.refs), 6)
        self.assertEqual(len(llm.image_bytes), 3)
        self.assertEqual(llm.refs[0].filename, str(room_sketch.sketch_path(self.ref_dir, self.derived)))
        self.assertEqual(llm.refs[2].filename, str(self.ref_dir / f'{self.entrance.lower()}.png'))
        self.assertEqual(llm.refs[4].filename, str(self.ref_dir / f'{self.to_entrance.lower()}.png'))

    def test_no_sketch_still_uses_both_truth_views(self):
        room_sketch.sketch_path(self.ref_dir, self.derived).unlink()
        json_path = self.ref_dir / f'{self.derived.lower()}.json'
        data = json.loads(json_path.read_text())
        data['style_reference'] = self.entrance
        json_path.write_text(json.dumps(data))
        llm = self.CapturingLLM()
        self._render(self.derived, llm)
        self.assertEqual(len(llm.refs), 4)
        self.assertEqual(llm.refs[0].filename, str(self.ref_dir / f'{self.entrance.lower()}.png'))
        self.assertEqual(llm.refs[2].filename, str(self.ref_dir / f'{self.to_entrance.lower()}.png'))
        self.assertNotIn('IMAGE 1 — LAYOUT SKETCH', llm.prompt)

    def test_canonical_entrance_never_gets_sketch_injection(self):
        Image.new('RGB', (4, 4), (200, 200, 200)).save(
            room_sketch.sketch_path(self.ref_dir, self.entrance)
        )
        llm = self.CapturingLLM()
        self._render(self.entrance, llm)
        self.assertEqual(llm.refs, [])
        self.assertNotIn('IMAGE 1', llm.prompt)

    def test_image_api_keeps_sketch_first(self):
        llm = self.CapturingLLM()
        self._render(self.derived, llm)
        # Use the snapshotted image bytes (sketch, VFE, VTE) because the PIL
        # objects in llm.refs are closed after _render_single_ref returns.
        self.assertEqual(len(llm.image_bytes), 3)
        backend = OpenRouterLLM(api_key='k', text_model='text', image_model='image')
        with mock.patch.object(backend, '_post_image_api', return_value={
                'data': [{'b64_json': 'aGk='}]}):
            backend._make_image_via_api('PROMPT', refs=llm.image_bytes)
        parts = backend._refs_to_image_api(llm.image_bytes)[0]
        self.assertEqual(len(parts), 3)
        images = []
        for part in parts:
            encoded = part['image_url']['url'].split(',', 1)[1]
            with Image.open(io.BytesIO(base64.b64decode(encoded))) as img:
                images.append(sum(img.convert('L').getdata()) / (img.width * img.height))
        # Sketch (200 gray) precedes entrance reference (30 gray).
        self.assertGreater(images[0], images[1])


class CommitTests(unittest.TestCase):
    """Commit and stale-marking behavior, exercised without the engine."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ref_dir = Path(self.tmp.name)
        (self.ref_dir / 'commit-room-view-from-entrance.json').write_text(json.dumps({
            'name': 'Commit-Room-View-From-Entrance', 'type': 'Room',
            'visual_desc': 'Room.', 'anchor_points': _anchors(),
        }))
        self.view_json = self.ref_dir / 'commit-room-view-to-entrance.json'
        self.view_json.write_text(json.dumps({
            'name': 'Commit-Room-View-To-Entrance', 'type': 'Room',
            'visual_desc': 'Room.', 'style_reference': '',
        }))
        self.project = Project()
        self.project.ref_dir = self.ref_dir

    @staticmethod
    def _fake_engine(spec_path, meta_path):
        spec = json.loads(spec_path.read_text())
        for output in spec['outputs']:
            Path(output).write_bytes(b'sketch-bytes')

    def test_unchanged_sketches_do_not_remark_views_stale(self):
        with mock.patch.object(room_sketch, '_render_views', side_effect=self._fake_engine):
            self.assertGreater(len(render_sketches(self.project, {})), 0)
            data = json.loads(self.view_json.read_text())
            data.pop('needs_regenerate', None)
            self.view_json.write_text(json.dumps(data))
            render_sketches(self.project, {})
        self.assertNotIn('needs_regenerate', json.loads(self.view_json.read_text()))

    def test_sketch_change_does_not_mark_vte_stale(self):
        derived = self.ref_dir / 'commit-room-view-from-left-wall.json'
        derived.write_text(json.dumps({
            'name': 'Commit-Room-View-From-Left-Wall', 'type': 'Room',
            'visual_desc': 'Room.', 'style_reference': '',
        }))
        with mock.patch.object(room_sketch, '_render_views', side_effect=self._fake_engine):
            render_sketches(self.project, {})
        self.assertTrue(json.loads(derived.read_text())['needs_regenerate'])
        self.assertNotIn('needs_regenerate', json.loads(self.view_json.read_text()))

    def test_commit_failure_rolls_back_previous_sketches(self):
        with mock.patch.object(room_sketch, '_render_views', side_effect=self._fake_engine):
            render_sketches(self.project, {})
        before = {p.name: p.read_bytes() for p in self.ref_dir.glob('*.sketch.png')}
        original_write = Path.write_bytes
        state = {'failed': False}

        def flaky(self, data):
            if self.name.endswith('.sketch.png.tmp') and not state['failed']:
                state['failed'] = True
                raise OSError('simulated disk failure')
            return original_write(self, data)

        with mock.patch.object(room_sketch, '_render_views', side_effect=self._fake_engine), \
                mock.patch.object(Path, 'write_bytes', flaky):
            with self.assertRaises(RuntimeError):
                render_sketches(self.project, {})
        after = {p.name: p.read_bytes() for p in self.ref_dir.glob('*.sketch.png')}
        self.assertEqual(after, before)
        self.assertEqual(list(self.ref_dir.glob('*.sketch.png.tmp')), [])


    def test_outdoor_view_with_nothing_in_frame_gets_no_sketch(self):
        (self.ref_dir / 'yard-view-primary.json').write_text(json.dumps({
            'name': 'Yard-View-Primary', 'type': 'Outdoor', 'visual_desc': 'Yard.',
            'anchor_points': {'room_m': [30, 40], 'station': [0.5, 0.45], 'objects': [
                {'id': 'main-facade', 'label': 'Facade', 'x': 0.5, 'y': 0.95, 'width_x': 0.9, 'depth_y': 0.1},
                {'id': 'iron-gate', 'label': 'Gate', 'x': 0.5, 'y': 0.05, 'width_x': 0.15, 'depth_y': 0.02}]}}))
        side = self.ref_dir / 'yard-view-ortho-primary.json'
        side.write_text(json.dumps({'name': 'Yard-View-Ortho-Primary', 'type': 'Outdoor', 'visual_desc': 'Side.'}))
        stale = room_sketch.sketch_path(self.ref_dir, 'Yard-View-Ortho-Primary')
        stale.write_bytes(b'old blank sketch')

        def fake(spec_path, meta_path):
            self._fake_engine(spec_path, meta_path)
            meta_path.write_text(json.dumps(room_sketch._view_meta(json.loads(spec_path.read_text()))))

        with mock.patch.object(room_sketch, '_render_views', side_effect=fake):
            rendered = render_sketches(self.project, {}, room_filter={'Yard'})
        self.assertEqual(sorted(rendered), ['Yard-View-Opposite'])  # the gate is in frame
        self.assertFalse(stale.exists())
        self.assertTrue(json.loads(side.read_text())['needs_regenerate'])


class EngineSketchTests(unittest.TestCase):
    def _project(self, fixture_copy, base):
        project = Project()
        project.ref_dir = fixture_copy
        meta_dir = fixture_copy.parent / 'meta'
        rendered = render_sketches(project, {}, meta_dir=meta_dir)
        self.assertGreater(len(rendered), 0)
        for path in rendered.values():
            with Image.open(path) as img:
                self.assertGreater(len(set(img.convert('RGB').getdata())), 1)
        source = json.loads((fixture_copy / f'{base}.json').read_text())
        entrance_name = source['name']
        base_name = entrance_name[: -(len('View-From-Entrance') + 1)]
        # Production names the meta sidecar from the JSON `name`, not the filename.
        meta = json.loads(
            (meta_dir / f'{room_sketch.safe_name(base_name)}.meta.json').read_text()
        )
        return meta, source['anchor_points'], base_name

    def _assert_ordering(self, meta, anchors, base_name, suffix):
        camera = _VIEW_CAMERA[suffix]
        view_meta = meta[f'{base_name}-{suffix}']
        objects = {o['id']: o for o in anchors['objects']}
        checked = 0
        for id_a, id_b in itertools.combinations(objects, 2):
            a, b = objects[id_a], objects[id_b]
            expected_a = _project_image_x(float(a['x']), float(a['y']), suffix)
            expected_b = _project_image_x(float(b['x']), float(b['y']), suffix)
            if abs(expected_a - expected_b) < 0.2:
                continue
            depth_a = float(a['y']) if camera[3] > 0 else 1 - float(a['y'])
            depth_b = float(b['y']) if camera[3] > 0 else 1 - float(b['y'])
            if camera[2] != 0:
                depth_a = float(a['x']) if camera[2] > 0 else 1 - float(a['x'])
                depth_b = float(b['x']) if camera[2] > 0 else 1 - float(b['x'])
            if abs(depth_a - depth_b) > 0.12:
                continue
            pair_a = view_meta.get(id_a)
            pair_b = view_meta.get(id_b)
            # Any lens: order must hold for objects ahead of the camera, in or
            # near the frame. Centres at the lens plane project to huge |img_x|.
            if not all(p and p['in_front'] and -1.0 <= p['img_x'] <= 2.0
                       for p in (pair_a, pair_b)):
                continue
            checked += 1
            self.assertGreater(
                (expected_a - expected_b) * (pair_a['img_x'] - pair_b['img_x']), 0,
                f'{suffix}: {id_a} vs {id_b} reversed',
            )
        return checked

    @pytest.mark.render3d
    def test_real_room_fixtures_render_with_correct_lateral_ordering(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'refs'
            target.mkdir()
            for name in ('heping-7-hold', 'warehouse-breach'):
                for source in FIXTURE.glob(f'{name}-*.json'):
                    shutil.copyfile(source, target / source.name)
            for base in ('heping-7-hold-view-from-entrance',
                         'warehouse-breach-view-from-entrance'):
                meta, anchors, base_name = self._project(target, base)
                checked_total = 0
                for suffix in ('View-To-Entrance', 'View-From-Left-Wall',
                               'View-From-Right-Wall', 'View-Center-To-Entrance'):
                    checked_total += self._assert_ordering(meta, anchors, base_name, suffix)
                self.assertGreater(checked_total, 10,
                                   f'{base_name}: not enough comparable object pairs')

    def test_engine_failure_leaves_no_sketches(self):
        with tempfile.TemporaryDirectory() as tmp:
            ref_dir = Path(tmp)
            name = 'Failure-Room-View-From-Entrance'
            (ref_dir / f'{name.lower()}.json').write_text(json.dumps({
                'name': name, 'type': 'Room', 'visual_desc': 'Room.',
                'anchor_points': _anchors(),
            }))
            project = Project()
            project.ref_dir = ref_dir
            with mock.patch.object(PyVistaEngine, 'render', side_effect=RuntimeError('no image')), \
                    self.assertRaises(RuntimeError):
                render_sketches(project, {})
            self.assertEqual(list(ref_dir.glob('*.sketch.png')), [])


class WiringTests(unittest.TestCase):
    def test_cli_registers_new_flags_and_command(self):
        parser = argparse.ArgumentParser()
        sub = parser.add_subparsers()
        setup.register(sub)
        refs = parser.parse_args(['refs', '--no-rooms'])
        self.assertTrue(refs.no_rooms)
        self.assertEqual(refs.func, setup.cmd_refs)
        for gone in ('remake-room-refs', 'room-anchors', 'room-sketches', 'extra-room-refs-qa'):
            with self.assertRaises(SystemExit), mock.patch('sys.stderr'):
                parser.parse_args([gone])
        views = parser.parse_args(['room-views', '--rooms', 'A,B', '--no-sketches'])
        self.assertEqual(views.func, setup.cmd_room_views)
        self.assertEqual(views.rooms, 'A,B')
        self.assertTrue(views.no_sketches)

    def test_makefile_has_geometry_first_chain(self):
        makefile = (ROOT / 'Makefile').read_text()
        self.assertIn('draft-with-sketches:', makefile)
        self.assertIn('$(MAKE) room-views VIEWS=truth\n', makefile)
        self.assertIn('$(MAKE) room-views VIEWS=used\n', makefile)
        self.assertIn('room-views:', makefile)
        for gone in ('remake-room-refs:', 'refs-entrance:', 'room-anchors:', 'room-sketches:',
                     'extra-room-refs-qa:', '\ndraft:'):
            self.assertNotIn(gone, makefile)
