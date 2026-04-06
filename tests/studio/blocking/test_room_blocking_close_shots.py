"""Room blocking close shots behavior."""
import math
import unittest
from lib.studio.geometry.blocking.prompt_block import blocking_block
from lib.studio.geometry.blocking.room_blocking import panel_blocking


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


class CameraTests(unittest.TestCase):
    def test_a_close_up_in_the_doorway_keeps_its_distance_behind_the_wall(self):
        """S2P5 turned to View-From-Entrance and clamped the lens 0.1 m from the Groom's face."""
        p = panel(actor('Groom', 'doorway-threshold', gaze='[exit-doorway]'),
                  actor('Evelin', 'carpet-center', in_frame=False), scale='CU', focus={'primary_target': 'Groom'})
        b = panel_blocking(p, None, REFS.get)
        self.assertEqual(b.suffix, 'View-From-Entrance')
        self.assertGreater(math.dist(b.camera.position, b.camera.target), 0.5)
        self.assertGreater(b.cut_back, 0)

    def test_a_far_shallow_over_the_shoulder_close_up_keeps_the_close_up(self):
        """S2P5 as written: a CU over Evelin's shoulder 4 m off drew the Groom full height with the scale's 35 mm."""
        p = panel(actor('Groom', 'doorway-threshold', gaze='Evelin'), actor('Evelin', 'carpet-center', gaze='Groom'),
                  view='View-To-Entrance', scale='CU',
                  focus={'primary_target': 'Groom', 'secondary_target': 'Evelin', 'focus_depth': 'Shallow'})
        b = panel_blocking(p, None, REFS.get)
        self.assertEqual(b.ots, 'Evelin')
        c = b.camera
        self.assertLess(2 * math.dist(c.position, c.target) * math.tan(math.radians(c.hfov) / 2), 0.8)

    def test_a_close_shot_names_where_its_frame_ends_on_the_body(self):
        """S1P9: a 9:16 OTS CU frame runs to the upper chest; its line said 'nothing below the collarbones' and the
        judge demanded crops the frame cannot give."""
        ots = panel(actor('Evelin', 'carpet-center', gaze='Groom'),
                    actor('Groom', 'carpet-center', relation='in-front-of', distance=0.6, gaze='Evelin'),
                    scale='CU', focus={'primary_target': 'Evelin'})
        b = panel_blocking(ots, None, REFS.get)
        self.assertTrue(b.ots)
        self.assertIn('Bottom edge: the frame crosses Evelin at the upper chest; this 9:16 frame', blocking_block(b))
        self.assertNotIn('nothing below the collarbones', blocking_block(b))
        alone = panel(actor('Evelin', 'carpet-center'), scale='CU', focus={'primary_target': 'Evelin'})
        self.assertIn('crosses Evelin at the collarbones', blocking_block(panel_blocking(alone, None, REFS.get)))

    def test_a_tight_camera_stepped_back_past_someone_keeps_its_scale(self):
        """S1P7: an ECU camera stepped back past the Groom to 0.9 m kept the ECU lens and framed a CU."""
        p = panel(actor('Evelin', 'carpet-center', gaze='Groom'),
                  actor('Groom', 'carpet-center', relation='in-front-of', distance=0.35, gaze='Evelin', in_frame=False),
                  view='View-From-Right-Wall', scale='ECU', focus={'primary_target': 'Evelin'})
        b = panel_blocking(p, None, REFS.get)
        self.assertIn('crosses Evelin at the chin', blocking_block(b))
