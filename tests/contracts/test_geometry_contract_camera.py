"""Geometry contract: code-owned cameras, parallel action and frame inventory."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from PIL import Image
from lib.animation.prompt_builder import background_motion
from lib.studio.qa.panel_lint import state_issues
from lib.studio.qa.critic import _blocking_qa_block, analyze_panel, load_ref_catalog
from lib.studio.qa.qa_gate import CRITICAL_TAGGING
from lib.studio.geometry.blocking.annotation import annotate
from lib.studio.geometry.blocking.background_lines import background_line, inventory_line
from lib.studio.geometry.blocking.prompt_block import blocking_block
from lib.studio.geometry.blocking.room_blocking import panel_blocking


ROOM = 'Hall-View-From-Entrance'


DOOR = {'id': 'entrance-door', 'label': 'Door', 'x': 0.5, 'y': 0.0, 'z': 0.4, 'width_x': 0.1, 'depth_y': 0.0}


ANCHORS = {'room_m': [10, 8], 'room_height_m': 3.0, 'objects': [
    DOOR,
    # a long table with a spot in its middle nobody can walk to
    {'id': 'banquet-table', 'label': 'Banquet table', 'x': 0.5, 'y': 0.75, 'z': 0.12, 'width_x': 0.4, 'depth_y': 0.3,
     'height_m': 0.75},
], 'zones': [{'id': 'near-spot', 'label': 'Near spot', 'x': 0.5, 'y': 0.25},
             {'id': 'far-spot', 'label': 'Far spot', 'x': 0.5, 'y': 0.5},
             {'id': 'table-middle', 'label': 'Table middle', 'x': 0.5, 'y': 0.75},
             # in the entrance camera's frame, beside and behind the far-wall camera
             {'id': 'corner-spot', 'label': 'Corner spot', 'x': 0.1, 'y': 0.9}]}


REFS = {ROOM: {'name': ROOM, 'type': 'Room', 'anchor_points': ANCHORS}, 'Ann': {'name': 'Ann'}, 'Max': {'name': 'Max'}}


def at(zone, posture='standing'):
    return {'anchor': zone, 'relation': 'at', 'target': '', 'distance_m': 0, 'posture': posture}


def actor(name, zone, **extra):
    return {'name': name, 'position': f'at [{zone}]', 'in_frame': True, 'visual_ref': name, 'placement': at(zone),
            'gaze_target': None, **extra}


def panel(*actors, focus='Ann', scale='WS', index=1, **extra):
    return {'panel_index': index, 'location_references': [ROOM], 'state': {'actors': list(actors)},
            'drama_requirements': {'shot_scale': scale, 'focus_priority': {'primary_target': focus}}, **extra}


VIEWS = {**REFS, 'Hall-View-To-Entrance': {'name': 'Hall-View-To-Entrance', 'type': 'Room'}}


class CodeOwnedCameraTests(unittest.TestCase):
    def test_camera_position_requests_the_view_that_looks_from_its_anchor(self):
        """Pass 1B names where the camera stands; code picks the view looking from there at the subject."""
        # a wide shot: no turn toward a face, so the request alone decides
        p = panel(actor('Ann', 'far-spot'), scale='WS', camera_position='near banquet-table, Ann from the table side')
        b = panel_blocking(p, None, VIEWS.get)
        self.assertEqual(b.suffix, 'View-To-Entrance')
        annotate([{'scene_id': 1, 'panels': [p]}], VIEWS.get)
        self.assertEqual(p['location_references'], ['Hall-View-To-Entrance'])
        p2 = panel(actor('Ann', 'far-spot'), scale='WS', camera_position='near entrance-door')
        self.assertEqual(panel_blocking(p2, None, VIEWS.get).suffix, 'View-From-Entrance')

    def test_an_anchor_at_the_subject_requests_nothing(self):
        p = panel(actor('Ann', 'far-spot'), scale='WS', camera_position='at far-spot')
        self.assertEqual(panel_blocking(p, None, VIEWS.get).suffix, 'View-From-Entrance')

    def test_camera_height_follows_the_angle(self):
        low, high = (panel(actor('Ann', 'far-spot'), drama_requirements={'shot_scale': 'WS', 'camera_angle': a,
                                                                          'focus_priority': {'primary_target': 'Ann'}})
                     for a in ('Low-angle', 'High-angle'))
        self.assertLess(panel_blocking(low, None, REFS.get).camera.position[2], 1.0)
        self.assertGreater(panel_blocking(high, None, REFS.get).camera.position[2], 2.0)

    def test_annotate_writes_anchor_refs_from_the_placements(self):
        p = panel(actor('Ann', 'far-spot'), actor('Max', 'near-spot'))
        p['state']['complete_disposition'] = 'Ann at [far-spot], Max by [banquet-table] and [no-such-anchor]'
        annotate([{'scene_id': 1, 'panels': [p]}], REFS.get)
        self.assertEqual(p['state']['anchor_refs'], ['banquet-table', 'far-spot', 'near-spot'])

    def test_pass_1b_and_pass_2_write_no_coordinates(self):
        from lib.core.schemas import PASS1B_SCHEMA, PASS2_SCHEMA, PANEL_STATE_SCHEMA
        p1b = PASS1B_SCHEMA['properties']['panels']['items']
        self.assertEqual(set(p1b['properties']),
                         {'panel_index', 'camera_position', 'camera_side', 'camera_anchor', 'placements'})
        self.assertNotIn('camera_x', PASS2_SCHEMA['properties']['panels']['items']['required'])
        self.assertNotIn('anchor_refs', PANEL_STATE_SCHEMA['properties'])


class ParallelActionTests(unittest.TestCase):

    def scene(self, max_act='keeps both hands on the lever', screen_at='far-spot'):
        p = panel(actor('Max', 'corner-spot', parallel_action=max_act),
                  actor('Ann', 'far-spot', parallel_action='never drawn: she is the focus'))
        p['state']['props'] = [{'name': 'Radar', 'position': f'on [{screen_at}]', 'prop_change': 'unchanged',
                                'parallel_action': 'the battleship silhouette, range 200 km'}]
        return p

    def test_the_block_draws_each_framed_non_focus_entity_doing_its_line(self):
        text = blocking_block(panel_blocking(self.scene(), None, REFS.get))
        self.assertIn('keeps both hands on the lever', text)
        self.assertIn('in frame: draw it; meanwhile: the battleship silhouette', text)
        self.assertEqual(text.count('battleship'), 1)
        self.assertNotIn('never drawn', text)
        p = self.scene()
        p['drama_requirements']['focus_priority']['primary_target'] = 'Radar'
        self.assertEqual(panel_blocking(p, None, REFS.get).prop_actions, ())  # the focus screen is the shot itself

    def test_a_person_or_screen_out_of_frame_gets_no_line(self):
        p = self.scene(screen_at='near-spot')
        p['drama_requirements']['shot_scale'] = 'ECU'
        b = panel_blocking(p, None, REFS.get)
        self.assertNotIn('Max', b.framed)
        self.assertEqual((b.actions, b.prop_actions), ((), ()))
        text = blocking_block(b)
        self.assertNotIn('lever', text)
        self.assertNotIn('battleship', text)

    def test_the_video_prompt_moves_what_annotate_put_in_frame(self):
        p = self.scene()
        annotate([{'scene_id': 1, 'panels': [p]}], REFS.get)
        self.assertEqual(background_motion(p).splitlines(), [
            '- Max: keeps both hands on the lever', '- Radar: the battleship silhouette, range 200 km'])
        p['state']['actors'][0]['in_frame'] = False
        p['state']['props'][0]['in_frame'] = False
        self.assertEqual(background_motion(p), '')

    def test_lint_flags_a_parallel_move_its_motion_action_does_not_make(self):
        p1a = {'panels': [panel(actor('Max', 'near-spot', parallel_action='stands up from the console',
                                      motion_action='tightens his grip'))]}
        self.assertEqual([i.character for i in state_issues(p1a, 1)], ['Max'])
        p1a['panels'][0]['state']['actors'][0]['motion_action'] = 'stands up and turns to Ann'
        self.assertEqual(state_issues(p1a, 1), [])
        p1a['panels'][0]['state']['actors'][0]['motion_action'] = 'tightens his grip'
        for held in ('keeps typing', 'stands braced, grip tightening on the spear', 'sit cross-legged beneath the pine, '
                     'fingers plucking the strings', 'watches Ann, fingers drumming on the console',
                     'still gripping the spear, knuckles whitening'):
            p1a['panels'][0]['state']['actors'][0]['parallel_action'] = held
            self.assertEqual(state_issues(p1a, 1), [], held)
        for move in ('sits down on the bench', 'walks to the door', 'crosses the room', 'rises from the chair'):
            p1a['panels'][0]['state']['actors'][0]['parallel_action'] = move
            self.assertEqual([i.character for i in state_issues(p1a, 1)], ['Max'], move)

    def test_lint_flags_a_still_parallel_action(self):
        for still in ('sits motionless atop the lotus', 'stand like stone statues, gripping spears', 'watches Ann',
                      'gazes steadily down at Ann from the ridge', 'stands still by the door', 'sat perfectly still'):
            p1a = {'panels': [panel(actor('Max', 'near-spot', parallel_action=still, motion_action=''))]}
            self.assertEqual([('Max', 'is still') for i in state_issues(p1a, 1) if 'is still' in i.message],
                             [('Max', 'is still')], still)


class FrameInventoryTests(unittest.TestCase):
    STAIRS = {'id': 'stage-stairs', 'label': 'Stairs', 'x': 0.8, 'y': 0.75, 'width_x': 0.1, 'depth_y': 0.2,
              'height_m': 1.0, 'facing_degrees_y': 180}
    CHAIR = {'id': 'side-chair', 'label': 'Chair', 'x': 0.3, 'y': 0.7, 'width_x': 0.05, 'depth_y': 0.06,
             'height_m': 0.9, 'facing_degrees_y': 0}

    def refs(self):
        anchors = copy.deepcopy(ANCHORS)
        anchors['objects'] += [self.STAIRS, self.CHAIR]
        return {**REFS, ROOM: {'name': ROOM, 'type': 'Room', 'anchor_points': anchors}}

    def blocking(self, *actors, scale='WS'):
        return panel_blocking(panel(*actors, scale=scale), None, self.refs().get, '16:9')

    def test_it_lists_standing_objects_on_the_frame_but_not_the_ground(self):
        b = self.blocking(actor('Ann', 'near-spot'))
        line = inventory_line(b)
        self.assertIn('Frame inventory: 1 person (the lines below)', line)
        self.assertIn('[banquet-table] frame-', line)
        self.assertIn('[side-chair] frame-left', line)
        self.assertIn(', empty', line)
        self.assertNotIn('stage-stairs', line)  # stairs are ground a person stands on, not an object
        self.assertNotIn('banquet-table', background_line(b) or '')  # one line per object
        self.assertIn(line, blocking_block(b))

    def test_a_seat_someone_sits_in_is_not_empty_and_nothing_off_frame_is_listed(self):
        ann = actor('Ann', 'near-spot', placement={'anchor': 'side-chair', 'relation': 'on', 'target': '',
                                                    'distance_m': 0, 'posture': 'seated'})
        self.assertNotIn(', empty', inventory_line(self.blocking(ann)))
        tight = inventory_line(self.blocking(actor('Ann', 'near-spot'), scale='ECU')) or ''
        self.assertNotIn('side-chair', tight)

    def test_the_panel_judge_gets_the_sketch_and_the_inventory_rule(self):
        p = panel(actor('Ann', 'near-spot'))
        catalog = {ROOM: {'json': self.refs()[ROOM], 'json_path': Path('/refs') / f'{ROOM}.json'}}
        sketch = Image.new('RGB', (16, 9), 'red')
        with mock.patch('lib.studio.qa.critic.panel_sketch', return_value=Path('/refs/s.png')) as render, \
                mock.patch('lib.studio.qa.critic.Image.open', return_value=sketch), \
                mock.patch.dict('os.environ', {'AI_BLOCKING': 'sketch'}):
            text, car, got, _ = _blocking_qa_block(p, {}, catalog, (16, 9))
        self.assertEqual(render.call_args[0][1], Path('/refs'))  # the cache beside the location ref
        self.assertEqual(got.getpixel((0, 0)), (255, 0, 0))
        self.assertIn('BLOCKING SKETCH image', text)
        self.assertIn('Frame inventory', text)
        with mock.patch.dict('os.environ', {'AI_BLOCKING': 'text'}):
            self.assertIsNone(_blocking_qa_block(p, {}, catalog, (16, 9))[2])
        self.assertIn('FRAME INVENTORY', CRITICAL_TAGGING)

    def test_analyze_panel_shows_the_sketch_before_the_panel(self):
        seen = {}

        class Judge:
            def analyze_image(self, image=None, prompt=None, schema=None):
                seen['colours'] = [i.getpixel((0, 0)) for i in image if not isinstance(i, str)]  # refs close after
                return {'fidelity': 9, 'character_consistency': 9, 'composition_match': 9, 'dramatic_intensity': 9,
                        'artifacts': [], 'needs_refinement': False}

        sketch, shot = Image.new('RGB', (4, 4), 'red'), Image.new('RGB', (16, 9), 'blue')
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, 'Ann.json').write_text(json.dumps({'name': 'Ann', 'type': 'Character'}), encoding='utf-8')
            Image.new('RGB', (4, 4), 'green').save(Path(tmp, 'Ann.png'))
            catalog = load_ref_catalog(Path(tmp))
            self.assertEqual(catalog['Ann']['json_path'], Path(tmp, 'Ann.json'))  # _qa_sketch finds the cache by it
            with mock.patch('lib.studio.qa.critic._blocking_qa_block', return_value=('', False, sketch, {})):
                analyze_panel(llm=Judge(), panel_img=shot, panel_meta={'panel_index': 1, 'visual_start': 'v',
                                                                       'references': ['Ann']},
                              scene_meta={'scene_id': 1, 'panels': []}, ref_catalog=catalog, scene_id=1, panel_id=1,
                              threshold=5)
        self.assertEqual(seen['colours'], [(0, 128, 0), (255, 0, 0), (0, 0, 255)])  # refs, then the sketch, then the panel
