"""Room blocking head hold behavior."""
import unittest

from lib.studio.geometry.blocking import camera_rig
from lib.studio.geometry.blocking.blocking import Camera, project
from lib.studio.geometry.blocking.camera_rig import _hold_heads
from lib.studio.geometry.positions.positions import Pose


class HeadHoldTests(unittest.TestCase):
    def test_a_standing_head_beside_a_lying_body_is_kept_in_frame(self):
        """S7P2/P4: an MS aimed between a patient on a gurney and the anaesthetist standing at it cut his head."""
        camera = Camera((2.45, 0.1, 0.98), (2.45, 2.1, 0.68), 61.5, 37.0)
        crown, low = (3.3, 2.0, 1.72), (2.0, 2.0, 0.35)
        self.assertLess(project(camera, crown)[1], 0)
        held = _hold_heads(camera, low, [crown], (16, 9))
        self.assertGreaterEqual(project(held, crown)[1], 0)
        self.assertLessEqual(project(held, low)[1], 1)

    def test_heads_already_in_frame_leave_the_camera_alone(self):
        camera = Camera((0.0, 0.0, 1.6), (0.0, 4.0, 1.5), 60.0, 36.0)
        self.assertIs(_hold_heads(camera, (0.0, 4.0, 1.2), [(0.3, 4.0, 1.72)], (16, 9)), camera)


class LowInAWideShotTests(unittest.TestCase):
    def test_a_man_on_the_floor_beside_a_high_lens_stays_in_frame(self):
        """Prize S7P10: he crawled by the altar under the camera, the killers 14 m off at the door; he fell out of it."""
        crawler, killer = (Pose(x / 8, y / 16, 0, posture, None, 'placement')
                           for x, y, posture in ((4.0, 15.0, 'crawling'), (4.0, 0.43, 'standing')))
        wide = camera_rig._fit_wide(Camera((6.25, 15.04, 2.4), (0.48, 10.0, 0.95), *camera_rig.frame_fovs(70, (16, 9), 'h')),
                                    [crawler, killer], (8, 16), (16, 9))
        for pose in (crawler, killer):
            u, v, depth = project(wide, (*pose.metres((8, 16)), pose.head_z))
            self.assertTrue(0 < u < 1 and 0 < v < 1 and depth > 0, (pose.posture, u, v))
