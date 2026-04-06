"""Positions ungrounded behavior."""
import math
import unittest
from lib.studio.geometry.positions.positions import resolve
from lib.studio.geometry.positions.spatial_claims import ungrounded
from tests.support import CAFE, placement_actor as actor, placement_panel as panel


class UngroundedPlacementTests(unittest.TestCase):
    """A placement that reaches no anchor (an id from before a re-plan, a ring of people placed on each other) falls
    back to the anchor the position text sets the actor at (Shekley S1P3, S8P4-P13 had no blocking sketch)."""

    def test_a_ring_is_ungrounded_until_one_stands_on_an_anchor(self):
        ring = {'Stenton': {'relation': 'in-front-of', 'target': 'Zhanet'},
                'Zhanet': {'relation': 'in-front-of', 'target': 'Stenton'}}
        self.assertEqual(sorted(ungrounded(ring, CAFE)), ['Stenton', 'Zhanet'])
        self.assertEqual(ungrounded({**ring, 'Zhanet': {'anchor': 'janets-table'}}, CAFE), [])
        self.assertEqual(ungrounded({'Stenton': {'relation': 'at', 'target': 'Nobody'}}, CAFE), ['Stenton'])

    def test_the_ring_is_grounded_by_whoever_the_text_seats_at_the_table(self):
        poses = resolve(panel(
            actor('Stenton', relation='in-front-of', target='Zhanet', distance=0.58, posture='seated',
                  position='seated on a [bentwood-chairs] chair opposite Zhanet at [janets-table]'),
            actor('Zhanet', relation='in-front-of', target='Stenton', distance=0.48, posture='seated',
                  position='seated at [janets-table] nearest the roadway, opposite Stenton')), CAFE)
        self.assertEqual((poses['Zhanet'].anchor, poses['Zhanet'].source), ('janets-table', 'text'))
        self.assertEqual(poses['Stenton'].source, 'placement')  # still across the table from her
        s, z = (poses['Stenton'].x * 20, poses['Stenton'].y * 40), (poses['Zhanet'].x * 20, poses['Zhanet'].y * 40)
        self.assertLess(math.dist(s, z), 1.8)  # across a 0.8 m table, each seated past its edge
        table = next(o for o in CAFE['objects'] if o['id'] == 'janets-table')
        t = (table['x'] * 20, table['y'] * 40)
        self.assertLess((s[0] - t[0]) * (z[0] - t[0]) + (s[1] - t[1]) * (z[1] - t[1]), 0)  # the table between them

    def test_two_actors_of_one_name_never_loop_the_fallback(self):
        """Sevens.07 S5: two 'Arena-Attendant's with stale anchors spun the screenplay at 100% CPU for an hour."""
        import threading
        twin = actor('Arena-Attendant', 'gone-anchor', position='standing at [janets-table]')
        done = threading.Event()
        threading.Thread(target=lambda: (resolve(panel(twin, dict(twin)), CAFE), done.set()), daemon=True).start()
        self.assertTrue(done.wait(5))

    def test_an_anchor_the_place_lacks_falls_back_to_the_text(self):
        poses = resolve(panel(actor('Zhanet', 'bentwood-chairs', relation='on', posture='seated',
                                    position='seated at [janets-table] under the canopy')), CAFE)
        self.assertEqual((poses['Zhanet'].anchor, poses['Zhanet'].posture), ('janets-table', 'seated'))

    def test_an_anchor_the_text_only_aims_at_places_nobody(self):
        """S1P5: 'at [far-street-corner], toward [cafe-passage-opening]': the corner is gone, the opening is a heading."""
        self.assertEqual(resolve(panel(actor('Stenton', 'far-street-corner', position=(
            'stopped against the facade at [far-street-corner], toward [cafe-passage-opening]'))), CAFE), {})
