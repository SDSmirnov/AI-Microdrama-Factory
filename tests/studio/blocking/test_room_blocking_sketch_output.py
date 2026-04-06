"""Room blocking sketch output behavior."""
import unittest
import unittest.mock
from lib.studio.geometry.blocking.annotation import annotate
from lib.studio.geometry.blocking.prompt_block import blocking_block
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from lib.studio.geometry.blocking.sketch_specs import sketch_spec


ROOM = 'Living-View-From-Entrance'


ANCHORS = {'room_m': [8, 10], 'objects': [
    {'id': 'leather-sofa', 'label': 'Leather Sofa', 'x': 0.75, 'y': 0.6, 'width_x': 0.1, 'depth_y': 0.25,
     'facing_degrees_y': 270},
    {'id': 'full-length-mirror', 'label': 'Full-Length Mirror', 'x': 0.05, 'y': 0.5, 'width_x': 0.02,
     'depth_y': 0.1, 'height_m': 2.0, 'facing_degrees_y': 90}],
    'zones': [{'id': 'step-zone', 'x': 0.5, 'y': 0.5}, {'id': 'fallen-green-dress-zone', 'x': 0.5, 'y': 0.65},
              {'id': 'discarded-photographs-zone', 'x': 0.4, 'y': 0.7}, {'id': 'bride-standing-zone', 'x': 0.5,
                                                                         'y': 0.15}]}


REFS = {ROOM: {'type': 'Room', 'anchor_points': ANCHORS}}


def actor(name, anchor, relation='at', gaze='', posture='standing', in_frame=True, motion=''):
    return {'name': name, 'visual_ref': name, 'in_frame': in_frame, 'gaze_target': gaze, 'vehicle_position': 'none',
            'position': f'{relation} [{anchor}]', 'motion_action': motion,
            'placement': {'anchor': anchor, 'relation': relation, 'target': '', 'distance_m': 0, 'posture': posture}}


def panel(*actors, scale='MS', props=(), **extra):
    return {'panel_index': 1, 'location_references': [ROOM], 'drama_requirements': {'shot_scale': scale},
            'state': {'actors': list(actors), 'props': list(props)}, **extra}


class DutchTests(unittest.TestCase):
    def test_a_dutch_angle_rolls_the_sketch_and_says_so(self):
        p = panel(actor('Man', 'step-zone'))
        p['drama_requirements']['camera_angle'] = 'Dutch-angle'
        b = panel_blocking(p, None, REFS.get)
        self.assertEqual(sketch_spec(b)['views'][0]['roll_degrees'], b.roll)
        self.assertIn('dutch tilt', blocking_block(b))
        level = panel_blocking(panel(actor('Man', 'step-zone')), None, REFS.get)
        self.assertEqual(level.roll, 0)
        self.assertNotIn('dutch tilt', blocking_block(level))


class FloorPropTests(unittest.TestCase):
    PROPS = [{'name': 'Green-Dress', 'position': 'heaped in folds on [carpet] at [fallen-green-dress-zone]'},
             {'name': 'Photos', 'position': 'scattered flat on [carpet] at [discarded-photographs-zone]'},
             {'name': 'Cane', 'position': "planted on [carpet] at [step-zone] under Man's right hand"},
             {'name': 'Knife', 'position': "in Man's right fist"}]

    def test_props_lying_in_frame_are_named_held_ones_are_not(self):
        b = panel_blocking(panel(actor('Man', 'bride-standing-zone'), scale='WS', props=self.PROPS), None, REFS.get)
        self.assertEqual(b.props, (('Green-Dress', 'fallen-green-dress-zone'),
                                   ('Photos', 'discarded-photographs-zone')))
        self.assertIn('Green-Dress: lies at [fallen-green-dress-zone]', blocking_block(b))


class InFrameSyncTests(unittest.TestCase):
    """S2 P3: Evelin in_frame behind the lens; her ref went to the render."""

    def test_an_actor_the_camera_cannot_see_is_out_of_frame(self):
        p = panel(actor('Bride', 'step-zone', gaze='Man'), actor('Man', 'bride-standing-zone', gaze='Bride'),
                  scale='CU', drama_requirements={'shot_scale': 'CU',
                                                  'focus_priority': {'primary_target': 'Bride'}})
        scenes = [{'scene_id': 1, 'panels': [p]}]
        annotate(scenes, REFS.get)
        frame = {a['name']: a['in_frame'] for a in p['state']['actors']}
        self.assertEqual(frame, {'Bride': True, 'Man': False})
        p['drama_requirements']['shot_scale'] = 'WS'  # a later re-placement that frames him gives him back
        annotate(scenes, REFS.get)
        self.assertTrue(all(a['in_frame'] for a in p['state']['actors']))

    def test_a_camera_that_misses_everyone_changes_no_flag(self):
        p = panel(actor('Man', 'bride-standing-zone'), scale='ECU')
        with unittest.mock.patch('lib.studio.geometry.blocking.room_blocking._shown', return_value=0), \
                unittest.mock.patch('lib.studio.geometry.blocking.in_frame._shown', return_value=0):
            annotate([{'scene_id': 1, 'panels': [p]}], REFS.get)
        self.assertTrue(p['state']['actors'][0]['in_frame'])


class TwoShotScaleTests(unittest.TestCase):
    """S2 P6: a side-by-side MS in 9:16 frames them head to toe; 'head to the waist' made the judge fail it as WS."""

    def test_the_shot_size_names_what_the_camera_frames(self):
        side = {ROOM: {'type': 'Room', 'anchor_points': {
            **ANCHORS, 'zones': [*ANCHORS['zones'], {'id': 'side-zone', 'x': 0.625, 'y': 0.5}]}}}
        two = panel(actor('Man', 'step-zone', gaze='Eve'), actor('Eve', 'side-zone', gaze='Man'))
        self.assertIn('head to toe', blocking_block(panel_blocking(two, None, side.get)))
        one = panel(actor('Man', 'step-zone'))
        self.assertIn('head to the waist', blocking_block(panel_blocking(one, None, side.get)))
