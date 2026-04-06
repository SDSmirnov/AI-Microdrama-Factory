"""Positions seat limits behavior."""
import unittest
import unittest.mock
from lib.studio.geometry.positions.positions import _warn_seat, resolve


ROOM = 'Living-View-From-Entrance'


ANCHORS = {'room_m': [8, 10], 'objects': [
    {'id': 'leather-sofa', 'label': 'Leather Sofa', 'x': 0.75, 'y': 0.6, 'width_x': 0.1, 'depth_y': 0.25,
     'facing_degrees_y': 270},
    {'id': 'full-length-mirror', 'label': 'Full-Length Mirror', 'x': 0.05, 'y': 0.5, 'width_x': 0.02,
     'depth_y': 0.1, 'height_m': 2.0, 'facing_degrees_y': 90}],
    'zones': [{'id': 'step-zone', 'x': 0.5, 'y': 0.5}, {'id': 'fallen-green-dress-zone', 'x': 0.5, 'y': 0.65},
              {'id': 'discarded-photographs-zone', 'x': 0.4, 'y': 0.7}, {'id': 'bride-standing-zone', 'x': 0.5,
                                                                         'y': 0.15}]}


def actor(name, anchor, relation='at', gaze='', posture='standing', in_frame=True, motion=''):
    return {'name': name, 'visual_ref': name, 'in_frame': in_frame, 'gaze_target': gaze, 'vehicle_position': 'none',
            'position': f'{relation} [{anchor}]', 'motion_action': motion,
            'placement': {'anchor': anchor, 'relation': relation, 'target': '', 'distance_m': 0, 'posture': posture}}


def panel(*actors, scale='MS', props=(), **extra):
    return {'panel_index': 1, 'location_references': [ROOM], 'drama_requirements': {'shot_scale': scale},
            'state': {'actors': list(actors), 'props': list(props)}, **extra}


class SeatTests(unittest.TestCase):
    def test_a_sitter_turns_no_more_than_a_seat_allows(self):
        p = panel(actor('Man', 'leather-sofa', 'on', gaze='Eve', posture='seated'),
                  actor('Eve', 'fallen-green-dress-zone'))
        p['state']['actors'][1]['placement'].update(anchor='', target='Man', relation='behind', distance_m=1.0)
        free = resolve(panel(actor('Man', 'leather-sofa', 'on', posture='seated')), ANCHORS)['Man'].facing_deg
        self.assertEqual(round(free), 270)
        man = resolve(p, ANCHORS)['Man']
        self.assertLessEqual(abs((man.facing_deg - 270 + 180) % 360 - 180), 60.001)

    def test_a_sitter_looking_over_the_backrest_flags_the_seat(self):
        p = panel(actor('Man', 'leather-sofa', 'on', gaze='Eve', posture='seated'), actor('Eve', 'window-zone'))
        _warn_seat.cache_clear()
        with self.assertLogs('lib.studio.geometry.positions.positions', 'WARNING') as logs:
            resolve(p, {**ANCHORS, 'zones': [*ANCHORS['zones'], {'id': 'window-zone', 'x': 0.95, 'y': 0.6}]})
        self.assertIn('[leather-sofa]', logs.output[0])


class HeldPropGazeTests(unittest.TestCase):
    def test_a_look_at_a_held_prop_faces_its_holder(self):
        """S2 P1: Evelin eyed the Man's knife with her back to him."""
        p = panel(actor('Man', 'step-zone'), actor('Eve', 'fallen-green-dress-zone', gaze='Folding-Knife'),
                  props=[{'name': 'Folding-Knife', 'position': "in Man's right hand"}])
        eve = resolve(p, ANCHORS)['Eve']
        self.assertEqual(round(eve.facing_deg), 0)
        self.assertEqual(eve.looks_at, 'Man')
