"""Positions seat rules behavior."""
import math
import unittest


class SketchReviewSeatingTests(unittest.TestCase):
    """The Sevens sketch review: a pair floating over the arena's stands, a couple sat into one spot of a couch,
    Frelaine sat inside the cafe table, the lighter in Janet's hand filmed from behind her shoulder."""

    def test_a_stepped_shape_is_rows_of_seats(self):
        """S5: 'folding seats on concrete tiers', six 1.8 m steps and no count, sat its pair inside the concrete."""
        from lib.studio.geometry.rooms.room_models import tiers
        steps = {'operations': [{'type': 'box', 'h': 1.8, 'w': 13.0, 'd': 0.75, 'dy': 0.75, 'dz': 1.8, 'count': 6}]}
        stands = {'id': 'stands', 'label': 'Dark-green folding seats on concrete tiers', 'category': 'bench',
                  'custom_shape': steps}
        self.assertEqual(tiers(stands), (6, 1.8))
        moulding = {**stands, 'custom_shape': {'operations': [{**steps['operations'][0], 'dz': 0.02}]}}
        self.assertEqual(tiers(moulding), (0, 0.0))

    def test_the_far_and_entrance_ends_of_a_couch_are_apart(self):
        """S6P2: 'at its entrance end' and 'at the far end of the couch' sat both at its centre."""
        from tests.support import LIVING, on, placement_panel as panel
        from lib.studio.geometry.positions.positions import resolve
        poses = resolve(panel(on('Martin', 'oatmeal-sofa', position='seated on [oatmeal-sofa] at its entrance end'),
                              on('Eva', 'oatmeal-sofa', position='seated on [oatmeal-sofa] at the far end'),
                              ref='Living-View-From-Entrance'), LIVING)
        self.assertGreater((poses['Eva'].y - poses['Martin'].y) * 5.5, 0.8)

    def test_across_the_table_sits_on_its_other_side(self):
        """S3P4: 'on the street side of [janets-table], 0.8m from Zhanet across the table' sat inside its top."""
        from tests.support import CAFE, placement_actor as actor, placement_panel as panel
        from lib.studio.geometry.positions.positions import resolve
        poses = resolve(panel(
            actor('Zhanet', 'janets-table', relation='at', posture='seated', position='seated at [janets-table]'),
            actor('Stenton', relation='in-front-of', target='Zhanet', distance=0.8, posture='seated',
                  position='seated on the street side of [janets-table], 0.8m from Zhanet across the table')), CAFE)
        table = next(o for o in CAFE['objects'] if o['id'] == 'janets-table')
        t = (table['x'] * 20, table['y'] * 40)
        s, z = (poses['Stenton'].x * 20, poses['Stenton'].y * 40), (poses['Zhanet'].x * 20, poses['Zhanet'].y * 40)
        self.assertGreater(math.dist(s, t), table['width_x'] * 20 / 2)  # not in the table's top
        self.assertLess((s[0] - t[0]) * (z[0] - t[0]) + (s[1] - t[1]) * (z[1] - t[1]), 0)

    def test_a_prop_in_someones_extended_right_hand_is_held(self):
        """S7P14: 'in Janet's extended right hand' was held by nobody; the insert came over her shoulder."""
        from lib.studio.geometry.positions.prop_holders import prop_holder
        state = {'actors': [{'name': 'Janet-Marie-Patzig'}],
                 'props': [{'name': 'Lighter', 'position': "in Janet's extended right hand, base pointed at him"}]}
        self.assertEqual(prop_holder(state, 'Lighter'), 'Janet-Marie-Patzig')
