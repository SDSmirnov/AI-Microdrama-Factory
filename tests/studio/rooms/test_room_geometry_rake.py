"""Room geometry rake behavior."""
import unittest


class StandLandingTests(unittest.TestCase):
    def test_a_stand_far_from_the_wall_it_rises_toward_has_no_landing_over_the_arena(self):
        """S5: the arena's rear grandstand, rising toward the field, put its top row's 10.75 m floor under the whole
        arena and sat the couple at the far stands up there."""
        from lib.studio.geometry.rooms.raked_floor import rake_floor_m
        room = (45.0, 65.0)
        stand = {'id': 'rear-grandstand', 'x': 0.5, 'y': 0.0, 'width_x': 0.9, 'depth_y': 0.1, 'facing_degrees_y': 0,
                 'category': 'bench', 'tiers': 6, 'tier_rise_m': 2.15}
        self.assertIsNone(rake_floor_m(stand, 3.2, 31.9, room))
        self.assertEqual(rake_floor_m(stand, 22.5, 3.0, room), 5 * 2.15)  # its own top row stands
