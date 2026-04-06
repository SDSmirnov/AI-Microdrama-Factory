"""Room plan: planning calls and planned-room pipeline."""
import copy
import io
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock
from PIL import Image
from lib.core.project import Project
from lib.studio.artist.ref_render import _render_single_ref
from lib.studio.geometry.rooms import room_qa
from lib.studio.geometry.rooms.room_plan import run_room_plans


W, D = 3.0, 3.5  # the Chiomonte grocery: crates left, counter right with the shopkeeper's aisle behind it


def obj(id, label, x0, x1, y0, y1, h=None, z=0.1, facing=-1, **kw):
    o = dict(id=id, label=label, x=(x0 + x1) / 2 / W, y=(y0 + y1) / 2 / D, z=z,
             width_x=(x1 - x0) / W, depth_y=(y1 - y0) / D, facing_degrees_y=facing, **kw)
    return {**o, 'height_m': h} if h else o


def grocery(shelf_end=1.65):
    return {'room_m': [W, D], 'room_height_m': 2.6, 'objects': [
        obj('shop-entrance-doorway', 'Entrance doorway', 1.05, 1.95, 0, 0, h=2.0, z=0.38, hinge_side='x0', opens='inward'),
        obj('frosted-side-window', 'Frosted window', 0.05, 0.65, 0, 0, h=0.6, z=0.58),
        obj('produce-crates-stack', 'Produce crates', 0.0, 0.5, 0.5, 2.3, h=0.7, facing=90),
        obj('grocery-counter', 'Grocery counter', 1.7, 2.3, 1.5, 3.3, h=0.95, facing=270),
        obj('far-wall-shelving', 'Far wall shelving', 0.0, shelf_end, 3.15, 3.5, h=2.6, facing=0),
        obj('back-room-curtained-doorway', 'Curtained doorway', 2.2, 2.95, 3.5, 3.5, h=1.9, z=0.37),
    ], 'zones': [
        {'id': 'birbante-doorway-watch-spot', 'label': 'watch spot', 'x': 1.5 / W, 'y': 0.5 / D},
        {'id': 'shopkeeper-behind-counter', 'label': 'shopkeeper', 'x': 2.65 / W, 'y': 2.4 / D},
        {'id': 'shop-centre-floor', 'label': 'centre', 'x': 1.1 / W, 'y': 1.6 / D},
    ]}


VOCABULARY = [{'id': i, 'description': ''} for i in (
    'shop-entrance-doorway', 'grocery-counter', 'shopkeeper-behind-counter', 'far-wall-shelving')]


VFE = 'Grocery-View-From-Entrance'


class PlanLLM:
    def __init__(self, plans):
        self.plans, self.prompts = list(plans), []

    def make_json(self, prompt, schema=None):
        self.prompts.append(prompt)
        return self.plans.pop(0)


class RunPlansTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ref_dir = Path(self.tmp.name)
        self.project = Project()
        self.project.ref_dir = self.ref_dir
        self.json = self.ref_dir / 'grocery-view-from-entrance.json'
        self.json.write_text(json.dumps({'name': VFE, 'type': 'Room', 'room_vocabulary': VOCABULARY,
                                         'visual_desc': 'ROOM SIZE: 3 m wide x 3.5 m deep, 2.6 m ceiling.'}))
        (self.ref_dir / 'grocery-view-from-entrance.png').write_bytes(b'old')
        classifier = mock.patch('lib.studio.geometry.rooms.room_plan.classify_anchor_shapes', side_effect=lambda a, *_, **__: a)
        classifier.start()
        self.addCleanup(classifier.stop)

    def plan(self, plans, **kw):
        llm = PlanLLM([{**p, 'zones': p['zones'] or [{}]} for p in plans])
        return run_room_plans(self.project, llm, {}, **kw), llm

    def test_a_failed_check_is_fed_back_and_the_fixed_plan_saved(self):
        summary, llm = self.plan([grocery(2.15), grocery()])
        self.assertEqual(summary['planned'], ['Grocery'])
        self.assertIn('[shopkeeper-behind-counter]', llm.prompts[0])
        self.assertNotIn('FAILED THESE CHECKS', llm.prompts[0])
        self.assertIn('FAILED THESE CHECKS', llm.prompts[1])
        previous = llm.prompts[1].split('YOUR PREVIOUS LAYOUT:\n', 1)[1].split('\n', 1)[0]
        self.assertEqual(json.loads(previous)['objects'], grocery(2.15)['objects'])  # the model edits what it sent
        self.assertIn('grocery-counter and far-wall-shelving occupy the same floor', llm.prompts[1])
        data = json.loads(self.json.read_text())
        self.assertEqual(data['anchor_points']['objects'], grocery()['objects'])
        self.assertEqual(data['floor_plan']['issues'], [])
        self.assertTrue(data['needs_regenerate'])  # the old image predates its layout
        self.assertTrue((self.ref_dir / 'grocery-view-from-entrance.plan.png').exists())

    def test_the_least_broken_plan_is_kept_with_its_issues(self):
        closed = grocery()
        closed['objects'].append(obj('flour-sacks', 'Sack pile', 2.3, 3.0, 1.0, 1.4, h=0.8))
        both = copy.deepcopy(closed)
        both['objects'][4] = grocery(2.15)['objects'][4]
        summary, _ = self.plan([closed, both])  # the retry is worse: keep the first
        self.assertEqual(json.loads(self.json.read_text())['anchor_points']['objects'], closed['objects'])
        self.assertEqual(len(summary['with_issues']['Grocery']), 1)

    def test_anchored_rooms_are_kept_unless_forced(self):
        data = json.loads(self.json.read_text())
        self.json.write_text(json.dumps({**data, 'anchor_points': {'room_m': [1, 1]}}))
        summary, llm = self.plan([])
        self.assertEqual((summary['skipped'], llm.prompts), (['Grocery'], []))
        summary, llm = self.plan([grocery()], force=True)
        self.assertEqual(summary['planned'], ['Grocery'])


    def test_rooms_are_planned_in_parallel_and_one_failure_spares_the_others(self):
        """Each room takes several calls of up to 2 minutes: rooms run AI_CONCURRENCY at a time, and a room whose
        call raises is reported failed while the others' plans are saved."""
        data = json.loads(self.json.read_text())
        (self.ref_dir / 'vault-view-from-entrance.json').write_text(json.dumps(
            {**data, 'name': 'Vault-View-From-Entrance', 'visual_desc': 'VAULT'}))
        release = threading.Barrier(2, timeout=5)

        class TwoRoomLLM:
            def make_json(self, prompt, schema=None):
                if 'FAILED THESE CHECKS' not in prompt:
                    release.wait()  # both rooms' first calls in flight at once, or the barrier times out
                if 'VAULT' in prompt:
                    raise RuntimeError('provider error')
                return {**grocery(), 'zones': grocery()['zones'] or [{}]}

        with self.assertLogs('lib.studio.geometry.rooms.room_plan', 'WARNING') as logs:
            summary = run_room_plans(self.project, TwoRoomLLM(), {})
        self.assertIn('Vault: no usable plan', '\n'.join(logs.output))
        self.assertEqual((summary['planned'], summary['failed']), (['Grocery'], ['Vault']))
        self.assertIn('anchor_points', json.loads(self.json.read_text()))


def _png(colour=(90, 90, 90), size=(32, 32)):
    buf = io.BytesIO()
    Image.new('RGB', size, colour).save(buf, format='PNG')
    return buf.getvalue()


class PlannedChainTests(unittest.TestCase):
    """room-views on a planned room: sketch first, VFE rendered from it and judged against it, plan kept."""

    class ChainLLM:
        def __init__(self):
            self.renders, self.judged = [], []

        def make_image(self, prompt, refs=None, **kwargs):
            self.renders.append((prompt, [getattr(r, 'filename', r) for r in refs or []]))
            return _png()

        def analyze_image(self, image, prompt, schema=None):
            self.judged.append((prompt, [type(i).__name__ if not isinstance(i, str) else i for i in image]))
            return {'style_score': 10, 'architecture_score': 10, 'geometry_score': 10, 'issues': [],
                    'regeneration_prompt': '', 'edit_instructions': [], 'edit_prompt': ''}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ref_dir = Path(self.tmp.name)
        self.project = Project()
        self.project.ref_dir = self.ref_dir
        self.plan = grocery()
        for suffix, extra in (('View-From-Entrance', {'anchor_points': self.plan, 'floor_plan': {'issues': []}}),
                              ('View-To-Entrance', {})):
            (self.ref_dir / f'grocery-{suffix.lower()}.json').write_text(json.dumps(
                {'name': f'Grocery-{suffix}', 'type': 'Room', 'visual_desc': 'Grocery.', **extra}))
        (self.ref_dir / 'grocery-view-from-entrance.png').write_bytes(_png((1, 1, 1)))

    def fake_render(self, spec_path, meta_path):
        for out in json.loads(Path(spec_path).read_text())['outputs']:
            Path(out).write_bytes(_png((200, 200, 200)))
        meta_path.write_text('{}')

    def test_vfe_renders_from_its_plan_sketch_and_keeps_the_plan(self):
        llm = self.ChainLLM()
        with mock.patch('lib.studio.geometry.rooms.room_sketch._render_views', self.fake_render), \
                mock.patch('lib.studio.geometry.rooms.room_qa.run_room_anchors') as anchors:
            room_qa.run_room_views(self.project, llm, {}, rooms=['Grocery'], pass_threshold=9, max_attempts=1)
        sketch = str(self.ref_dir / 'grocery-view-from-entrance.sketch.png')
        prompt, refs = llm.renders[0]                       # the new sketch made the old VFE stale
        self.assertEqual(refs[0], sketch)
        self.assertIn('3D PERSPECTIVE GEOMETRY LOCK', refs[1])
        self.assertIn('GEOMETRY CONTRACT', prompt)
        vfe_prompt, vfe_images = llm.judged[0]
        self.assertIn('FLOOR-PLAN SKETCH of the same camera comes first', vfe_prompt)
        self.assertEqual(vfe_images[:2], ['# FLOOR-PLAN SKETCH (geometry truth for this camera)\n', 'Image'])
        data = json.loads((self.ref_dir / 'grocery-view-from-entrance.json').read_text())
        self.assertEqual(data['anchor_points'], self.plan)  # a new VFE image does not void its own plan
        anchors.assert_called()

    def test_unplanned_vfe_gets_no_sketch_and_loses_image_anchors(self):
        path = self.ref_dir / 'grocery-view-from-entrance.json'
        data = json.loads(path.read_text())
        data.pop('floor_plan')
        path.write_text(json.dumps(data))
        (self.ref_dir / 'grocery-view-from-entrance.sketch.png').write_bytes(_png())
        llm = self.ChainLLM()
        _render_single_ref(data, {}, self.project, llm, force=True)
        self.assertEqual(llm.renders[0][1], [])
        room_qa._vfe_changed(self.project, 'Grocery', path)
        self.assertNotIn('anchor_points', json.loads(path.read_text()))
