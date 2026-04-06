"""Room blocking frame text behavior."""
import unittest
from lib.studio.geometry.blocking.blocking import Camera, placement, project
from lib.studio.geometry.blocking.prompt_block import blocking_block
from lib.studio.geometry.blocking.people_lines import order_line
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from lib.studio.geometry.blocking.panel_props import resting_props


# The run's loft living room, cut down: the mirror on the left wall, the door in the entrance wall.
LOFT = {'room_m': [7, 9], 'room_height_m': 3, 'objects': [
    {'id': 'exit-doorway', 'label': 'Exit Doorway', 'x': 0.5, 'y': 0.0, 'width_x': 0.157, 'depth_y': 0.05,
     'height_m': 2.1, 'facing_degrees_y': 180},
    {'id': 'full-length-mirror', 'label': 'Full-Length Mirror', 'x': 0.01, 'y': 0.444, 'width_x': 0.02,
     'depth_y': 0.111, 'height_m': 1.9, 'facing_degrees_y': 90},
    {'id': 'floor-carpet', 'label': 'Floor Carpet', 'x': 0.536, 'y': 0.5, 'width_x': 0.5, 'depth_y': 0.556,
     'height_m': 0.01}],
    'zones': [{'id': 'carpet-center', 'x': 0.536, 'y': 0.5}, {'id': 'mirror-front', 'x': 0.107, 'y': 0.444},
              {'id': 'doorway-threshold', 'x': 0.5, 'y': 0.03}, {'id': 'window-side', 'x': 0.55, 'y': 0.3}]}


VIEWS = ('View-From-Entrance', 'View-To-Entrance', 'View-From-Left-Wall', 'View-From-Right-Wall')


REFS = {f'Loft-{v}': {'type': 'Room', **({'anchor_points': LOFT} if v == 'View-From-Entrance' else {})}
        for v in VIEWS}


def actor(name, anchor, gaze='', in_frame=True, relation='at', distance=0, position='', pose=''):
    return {'name': name, 'visual_ref': name, 'in_frame': in_frame, 'gaze_target': gaze, 'vehicle_position': 'none',
            'position': position or f'at [{anchor}]', 'pose': pose,
            'placement': {'anchor': anchor, 'relation': relation, 'target': '', 'distance_m': distance,
                          'posture': 'standing'}}


def panel(*actors, view='View-From-Entrance', scale='MS', focus=None, props=()):
    return {'panel_index': 1, 'scale': scale, 'location_references': [f'Loft-{view}'],
            'drama_requirements': {'focus_priority': focus or {}},
            'state': {'actors': list(actors), 'props': list(props)}}


class FrameTextTests(unittest.TestCase):
    def test_people_in_one_third_get_their_left_to_right_order(self):
        """S1P8: Groom and Evelin both read 'frame-right'; the render swapped them."""
        p = panel(actor('Evelin', 'carpet-center', gaze='Groom'),
                  actor('Groom', 'carpet-center', relation='left-of', distance=0.5, gaze='Evelin'),
                  actor('Bride', 'window-side', gaze='Evelin'), view='View-To-Entrance')
        b = panel_blocking(p, None, REFS.get)
        xs = sorted((project(b.camera, (*pose.metres(b.room_m), pose.head_z))[0], n) for n, pose in b.poses.items())
        self.assertEqual(order_line(b), f"Left to right in frame: {', '.join(n for _, n in xs)}.")
        self.assertIn(order_line(b), blocking_block(b))

    def test_one_printed_distance_gets_one_depth_word(self):
        cam = Camera((0.0, 0.0, 1.6), (0.0, 1.0, 1.6), 40.0, 60.0)
        words = {placement(cam, (0.0, y, 1.6), (0.0, y, 1.2), (1.5, 4.0))[0] for y in (3.96, 4.04)}
        self.assertEqual(words, {'frame-center, mid-ground, 4.0 m from the lens'})

    def test_a_prop_gripped_by_someone_is_not_lying_on_the_floor(self):
        """S2P5: the cane 'planted on [floor-carpet] at [carpet-center]', 'gripped tightly by Evelin', was drawn
        lying there."""
        state = {'actors': [actor('Evelin', 'carpet-center')], 'props': [
            {'name': 'black-cane', 'position': 'planted on [floor-carpet] at [carpet-center]',
             'prop_change': 'unchanged — gripped tightly by Evelin'},
            {'name': 'photos', 'position': 'scattered across [floor-carpet] at [carpet-center]', 'prop_change': ''}]}
        self.assertEqual(resting_props(state, LOFT), (('photos', 'carpet-center'),))
