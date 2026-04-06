"""Room blocking over look behavior."""
import math
import unittest
from lib.studio.geometry.blocking.camera_rig import _POV_BACK_M, _over_look


class PovOverParapetTests(unittest.TestCase):
    """Sniper S1P1: a prone man's point of view 0.75 m behind a 1 m parapet framed nothing but brick; S1P4: the lens
    backed off over the parapet he lay against, out over the street."""
    HEAD, TARGET = (20.0, 8.25, 0.35), (20.0, 16.25, 0.3)
    PARAPET = ('front-brick-parapet', 20.0, 8.6, 3.5, 0.3, 1.0)  # (id, x, y, half x, half y, top)

    def test_rises_over_the_parapet_and_backs_off_to_keep_the_head(self):
        bx, by, z = _over_look(self.HEAD, (0.0, 1.0), 0.4, self.TARGET, 36.0, [self.PARAPET])
        self.assertAlmostEqual(z, 1.2)
        self.assertLess(by, -2.0)  # back onto the deck behind him

    def test_a_solid_behind_the_subject_is_no_obstacle_to_the_look(self):
        bx, by, z = _over_look(self.HEAD, (0.0, -1.0), 0.4, (20.0, 4.0, 0.3), 36.0, [self.PARAPET])
        self.assertEqual(z, 0.4)
        self.assertAlmostEqual(math.hypot(bx, by), _POV_BACK_M)

    def test_a_high_lens_slides_along_the_parapet_instead_of_over_it(self):
        u = (-0.82, -0.57)  # toward the far party edge, diagonally away from the parapet he lies against
        bx, by, z = _over_look(self.HEAD, u, 1.1, (16.8, 6.05, 0.3), 36.0, [self.PARAPET])
        self.assertGreater(bx, 2.0)       # back along his body
        self.assertEqual(by, 0.0)         # not through the parapet
        self.assertEqual(z, 1.1)

    def test_a_clear_look_keeps_the_shoulder_camera(self):
        bx, by, z = _over_look(self.HEAD, (0.0, 1.0), 0.4, self.TARGET, 36.0, [])
        self.assertEqual((z, round(math.hypot(bx, by), 3)), (0.4, _POV_BACK_M))
