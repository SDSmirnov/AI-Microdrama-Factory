"""Room blocking bed behavior."""
import unittest
from types import SimpleNamespace
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from lib.animation.prompt_builder import _spatial_blocking
from lib.studio.geometry.blocking.annotation import annotate
from lib.studio.geometry.blocking.background_lines import _covers, _in_view, off_frame_fixtures
from lib.studio.geometry.blocking.blocking import Camera
from tests.support import ROOM_VIEWS, on, placement_panel as panel


# Martin's bedroom: the bed's head at the left wall, its foot toward the right; the door at the entrance, the window
# on the far wall
BEDROOM = {'room_m': [3.8, 3.4], 'room_height_m': 2.6, 'objects': [
    {'id': 'martin-bed', 'label': 'Single bed', 'x': 0.23, 'y': 0.79, 'z': 0, 'width_x': 0.46, 'depth_y': 0.27,
     'height_m': 0.55, 'facing_degrees_y': 90},
    {'id': 'entrance-door', 'label': 'Door', 'category': 'door', 'x': 0.8, 'y': 0.0, 'z': 0, 'width_x': 0.22,
     'depth_y': 0.02, 'height_m': 2.0},
    {'id': 'far-wall-window', 'label': 'Window', 'category': 'window', 'x': 0.75, 'y': 1.0, 'z': 0.9,
     'width_x': 0.3, 'depth_y': 0.02, 'height_m': 1.2}],
    'zones': [{'id': 'center-rug', 'x': 0.5, 'y': 0.4}]}


BEDROOM_REFS = {f'Bedroom-{v}': {'type': 'Room', **({'anchor_points': BEDROOM} if v == 'View-From-Entrance' else {})}
                for v in ROOM_VIEWS}


def boy_on_bed(**kw):
    return panel(on('Martin', 'martin-bed', gaze='[center-rug]'), ref='Bedroom-View-From-Right-Wall', scale='CU',
                 drama_requirements={'shot_scale': 'CU', 'focus_priority': {'primary_target': 'Martin'}}, **kw)


class BedEdgeTests(unittest.TestCase):
    def test_one_seated_on_a_bed_sits_on_its_open_edge_facing_the_room(self):
        """S1P3: Martin sat mid-mattress facing the bed's foot; a CU from the foot showed the headboard at his back."""
        pose = panel_blocking(boy_on_bed(), None, BEDROOM_REFS.get, '16:9').poses['Martin']
        x, y = pose.metres(BEDROOM['room_m'])
        self.assertAlmostEqual(y, 0.79 * 3.4 - 0.27 * 3.4 / 2 + 0.2, delta=0.05)  # the entrance-side edge
        self.assertAlmostEqual(x, 0.23 * 3.8, delta=0.05)
        self.assertLess(abs((pose.facing_deg + 180) % 360 - 180), 61)  # toward the room, not the bed's foot


class OffFrameTests(unittest.TestCase):
    def test_a_fixture_the_motion_names_off_frame_is_kept_out_of_the_video_prompt(self):
        """S1P5/P6: an off-frame window and door the motion named were built into the wall by the video model."""
        p = boy_on_bed(motion_prompt='0s→2s: Martin turns his head toward far-wall-window; Mother walks to '
                                     'entrance-door. Martin stays on martin-bed.')
        b = panel_blocking(p, None, BEDROOM_REFS.get, '16:9')
        off = off_frame_fixtures(p, b)
        self.assertEqual(off, ['entrance-door', 'far-wall-window'])  # not the bed he sits on below the frame edge
        annotate([{'scene_id': 1, 'panels': [p]}], BEDROOM_REFS.get)
        self.assertEqual(p['state'].get('off_frame_anchors'), off)
        text = _spatial_blocking({'panel': p, 'vs_clean': '', 'anchor_refs': ['martin-bed', *off]})
        locked = next(line for line in text.splitlines() if line.startswith('Locked'))
        self.assertEqual(locked, 'Locked in place for the entire shot, do not shift: martin-bed.')
        self.assertIn('Outside this shot: entrance-door, far-wall-window.', text)

    def test_a_thing_crossing_the_frame_with_no_corner_in_it_is_in_the_shot(self):
        """Prize-v2 S5P5: the altar across the top of a close-up was listed as outside it."""
        altar = {'id': 'altar', 'label': 'Altar', 'category': 'table', 'placement': 'floor', 'x': 0.5, 'y': 0.5, 'width_x': 1.0,
                 'depth_y': 0.05, 'height_m': 1.0}
        church = SimpleNamespace(anchors={'room_m': [10, 20], 'room_height_m': 5, 'objects': [altar], 'zones': []}, room_m=(10, 20),
                                 poses={}, hidden=set(), camera=Camera((2.5, 2, 1.6), (2.5, 16, 0.6), 20, 11))
        self.assertEqual(_in_view(church, {'altar'}), {'altar'})
        lens = Camera((0, 0, 1), (0, 5, 1), 40, 24)
        self.assertGreater(_covers(lens, [(-9, 5, 1.5), (9, 5, 1.5), (9, 5, 3), (-9, 5, 3)]), 0.1)
        self.assertGreater(_covers(lens, [(-9, -5, 0.9), (9, -5, 0.9), (9, 5, 0.9), (-9, 5, 0.9)]), 0.1)  # runs on behind the lens
        self.assertEqual(_covers(lens, [(-9, -5, 1), (9, -5, 1), (9, -5, 3), (-9, -5, 3)]), 0)

    def test_the_ground_under_him_is_no_fixture_and_an_insert_lists_what_it_does_not_show(self):
        """S2P5: 'never draw' the ravine floor he lies on; S5P3: a close-up of his radio kept its altar and doors."""
        floor = {'id': 'bedroom-floor', 'label': 'Floor', 'category': 'patch', 'x': 0.5, 'y': 0.5, 'width_x': 1, 'depth_y': 1}
        refs = {k: {**v, 'anchor_points': {**BEDROOM, 'objects': [*BEDROOM['objects'], floor]}} if 'anchor_points' in v else v
                for k, v in BEDROOM_REFS.items()}
        p = boy_on_bed(motion_prompt='Martin turns the radio toward entrance-door above bedroom-floor.')
        p['state']['props'] = [{'name': 'Radio', 'position': "in Martin's hands", 'state': 'held'}]
        p['drama_requirements']['focus_priority'] = {'primary_target': 'Radio'}
        b = panel_blocking(p, None, refs.get, '16:9')
        self.assertTrue(b.screen)
        self.assertEqual(off_frame_fixtures(p, b), ['entrance-door'])
