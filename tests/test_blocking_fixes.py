"""Outdoor blocking on a slope: wide shots stand off, close shots see faces, gaze turns people toward landmarks,
outsized beings and out-of-frame people are never drawn as mannequins."""
import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.studio.positions import resolve
from lib.studio.room_blocking import annotate, blocking_block, outsized, panel_blocking, sketch_spec

PLACE = 'Slope'
ANCHORS = {'room_m': [60, 60], 'station': [0.5, 0.2], 'objects': [], 'zones': [
    {'id': 'station-zone', 'label': 'Station', 'x': 0.5, 'y': 0.2},
    {'id': 'mid-slope-zone', 'label': 'Mid slope', 'x': 0.5, 'y': 0.5},
    {'id': 'east-slope-zone', 'label': 'East slope', 'x': 0.6, 'y': 0.5},
    {'id': 'ridge-crest-zone', 'label': 'Ridge crest', 'x': 0.5, 'y': 0.8}]}
VIEWS = ('View-Primary', 'View-Opposite', 'View-Ortho-Primary', 'View-Ortho-Opposite')
REFS = {f'{PLACE}-{v}': {'type': 'Outdoor', **({'anchor_points': ANCHORS} if v == 'View-Primary' else {})}
        for v in VIEWS}
REFS |= {
    'Kenne': {'visual_desc': 'A monk, 39, lean. A bowl of elixir hovers above the folded palms of the giant figure.'},
    'Amida': {'visual_desc': 'Photorealistic depiction of a colossal supernatural Buddha figure on a lotus.'},
    'Guard': {'visual_desc': 'A warrior-monk.'},
}


def actor(name, at, in_frame=True, gaze=''):
    return {'name': name, 'visual_ref': name, 'in_frame': in_frame, 'gaze_target': gaze, 'vehicle_position': 'none',
            'placement': {'anchor': at, 'relation': 'at', 'posture': 'standing'}}


def panel(*actors, view='View-Primary', scale='WS', **extra):
    return {'panel_index': 1, 'scale': scale, 'location_references': [f'{PLACE}-{view}'],
            'state': {'actors': list(actors)}, **extra}


KENNE = actor('Kenne', 'station-zone', gaze='[ridge-crest-zone]')


class GazeTests(unittest.TestCase):
    def test_a_landmark_in_the_gaze_turns_the_body(self):
        pose = resolve(panel(KENNE), ANCHORS)['Kenne']
        self.assertAlmostEqual(pose.facing_deg, 180, delta=1)  # toward +y: the crest


class StandOffTests(unittest.TestCase):
    def test_a_wide_shot_does_not_start_at_the_shoulder_of_someone_at_its_spot(self):
        b = panel_blocking(panel(KENNE, actor('Guard', 'mid-slope-zone')), None, REFS.get, '16:9')
        # whole body in a ~40° frame height (the view may turn to show the Guard beside Kenne, not behind him)
        self.assertGreater(math.dist(b.poses['Kenne'].metres(b.room_m), b.camera.position[:2]), 2.5)

    def test_a_camera_named_at_their_spot_backs_off_too(self):
        b = panel_blocking(panel(KENNE, actor('Guard', 'mid-slope-zone'), camera_position='near station-zone'),
                           None, REFS.get, '16:9')
        self.assertGreater(math.dist(b.poses['Kenne'].metres(b.room_m), b.camera.position[:2]), 2.5)


class FacingViewTests(unittest.TestCase):
    def test_a_close_shot_turns_to_the_view_that_sees_the_face(self):
        p = panel(KENNE, scale='CU')
        self.assertEqual(panel_blocking(p, None, REFS.get, '16:9').suffix, 'View-Opposite')
        stats = annotate([{'scene_id': 1, 'panels': [p]}], REFS.get, '16:9')
        self.assertEqual(p['location_references'], [f'{PLACE}-View-Opposite'])
        self.assertIn('→ View-Opposite', stats['camera_fixed'][0][2])

    def test_a_close_shot_on_a_face_keeps_its_view(self):
        toward_lens = panel(actor('Guard', 'mid-slope-zone', gaze='[station-zone]'), scale='CU')
        self.assertEqual(panel_blocking(toward_lens, None, REFS.get, '16:9').suffix, 'View-Primary')

    def test_a_wide_shot_keeps_its_view(self):
        self.assertEqual(panel_blocking(panel(KENNE), None, REFS.get, '16:9').suffix, 'View-Primary')


class OutsizedTests(unittest.TestCase):
    def test_a_colossal_being_is_left_to_the_text(self):
        self.assertTrue(outsized(REFS['Amida']))
        self.assertFalse(outsized(REFS['Kenne']))  # the hovering bowl is not what he is
        self.assertFalse(outsized({**REFS['Amida'], 'human_scale': True}))
        b = panel_blocking(panel(KENNE, actor('Amida', 'ridge-crest-zone')), None, REFS.get, '16:9')
        self.assertNotIn('Amida', b.poses)
        self.assertIn('Amida: not one human figure', blocking_block(b))
        self.assertIsNone(panel_blocking(panel(actor('Amida', 'ridge-crest-zone')), None, REFS.get, '16:9'))

    def test_a_crowd_is_left_to_the_text(self):
        self.assertTrue(outsized({'name': 'Crowd', 'visual_desc': 'Guests and press photographers'}))
        self.assertTrue(outsized({'name': 'Press', 'visual_desc': 'A densely packed crowd of roughly thirty adults'}))
        self.assertFalse(outsized({'name': 'Bride', 'visual_desc': 'A young woman standing in a crowd of guests'}))


class OutOfFrameTests(unittest.TestCase):
    def test_someone_the_story_keeps_unseen_is_never_drawn(self):
        hidden = panel(KENNE, actor('Guard', 'mid-slope-zone', in_frame=False))
        self.assertNotIn('Guard', panel_blocking(hidden, None, REFS.get, '16:9').framed)  # behind Kenne's head (S5P2)
        p = panel(KENNE, actor('Guard', 'east-slope-zone', in_frame=False))
        self.assertIn('Guard', panel_blocking(p, None, REFS.get, '16:9').framed)  # the camera shows him: drawn
        p['state']['must_hide'] = ['Guard']
        b = panel_blocking(p, None, REFS.get, '16:9')
        self.assertIn('Guard (standing, at [east-slope-zone]): out of frame in this shot — do not draw', blocking_block(b))
        self.assertEqual([m['id'] for m in sketch_spec(b)['views'][0]['mannequins']], ['kenne'])


if __name__ == '__main__':
    unittest.main()
