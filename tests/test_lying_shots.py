"""Shekley S3: a man lying on his back in a corner bed. The CUs looked past his crown, the MSs up his legs."""
import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.studio.room_blocking import _mannequin, _model_yaw, blocking_block, panel_blocking

ANCHORS = {'room_m': [5, 7], 'objects': [
    {'id': 'bed', 'label': 'Bed', 'x': 0.1, 'y': 0.857, 'z': 0.09, 'height_m': 0.6, 'width_x': 0.2, 'depth_y': 0.286,
     'facing_degrees_y': 0, 'category': 'bed'},
    {'id': 'door', 'label': 'Door', 'x': 0.5, 'y': 0.0, 'z': 0.4, 'width_x': 0.18, 'depth_y': 0.0},
]}
VIEWS = ('View-From-Entrance', 'View-To-Entrance', 'View-From-Left-Wall', 'View-From-Right-Wall', 'View-By-Far-Wall')
REFS = {f'Hotel-{s}': {'name': f'Hotel-{s}', 'type': 'Room', **({'anchor_points': ANCHORS} if s == VIEWS[0] else {})}
        for s in VIEWS}


def shot(scale):
    p = {'panel_index': 1, 'scale': scale, 'location_references': ['Hotel-View-By-Far-Wall'],
         'state': {'actors': [{'name': 'Stenton', 'visual_ref': 'Stenton', 'in_frame': True,
                               'position': 'lying on his back on the [bed]'}]},
         'drama_requirements': {'focus_priority': {'primary_target': 'Stenton'}}}
    return panel_blocking(p, None, REFS.get, '9:16')


class LyingShotTests(unittest.TestCase):
    def test_close_shots_look_across_the_body_from_above_on_the_rooms_side(self):
        for scale in ('ECU', 'CU', 'MS'):
            b = shot(scale)
            pose, (cx, cy, cz) = b.poses['Stenton'], b.camera.position
            hx, hy = pose.metres(ANCHORS['room_m'])
            rad = math.radians(pose.axis_deg)
            along = ((cx - hx) * math.sin(rad) - (cy - hy) * math.cos(rad)) / math.hypot(cx - hx, cy - hy)
            self.assertLess(abs(along), 0.2, scale)  # neither past the crown nor between the feet
            self.assertGreater(cx, hx, scale)  # the bed's other side is the wall
            self.assertEqual(b.suffix, 'View-From-Right-Wall', scale)
            self.assertAlmostEqual(b.camera.target[2], pose.head_z, 2, scale)  # a lying chest is level with the head
            # from ~45° above, over a nightstand at the bed's head: the face is to the sky
            self.assertGreaterEqual(cz - b.camera.target[2], 0.8 * math.hypot(cx - hx, cy - hy), scale)

    def test_the_block_and_the_mannequin_put_the_face_to_the_sky(self):
        b = shot('CU')
        pose = b.poses['Stenton']
        self.assertIn('face up, seen from above', blocking_block(b))
        self.assertNotIn('back of the head', blocking_block(b))
        yaw, pitch = _mannequin('Stenton', pose, b.poses, b.room_m)['yaw_pitch']
        self.assertEqual(pitch, 90.0)
        self.assertAlmostEqual(yaw, _model_yaw(pose.facing_deg + 180))  # the crown to the pillow, not the feet


if __name__ == '__main__':
    unittest.main()
