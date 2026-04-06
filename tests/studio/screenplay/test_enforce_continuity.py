"""Enforce continuity behavior."""
import unittest
from lib.studio.continuity.ledger import Issue
from lib.studio.screenwriter.enforce import _carry_over


class ContinuityTests(unittest.TestCase):
    def test_a_move_across_a_continuous_cut_keeps_the_previous_placement_while_it_lasts(self):
        """S2P1: the Groom and Evelin slid 1.1 m toward the Bride through two Pass 1B answers."""
        prev = {'state': {'actors': [{'name': 'Evelin', 'placement': {
            'anchor': 'carpet-center', 'relation': 'in-front-of', 'target': '', 'distance_m': 1.1,
            'posture': 'standing'}}]}}
        at_centre = {'character': 'Evelin', 'anchor': 'carpet-center', 'relation': 'at', 'target': '',
                     'distance_m': 0, 'posture': 'standing'}
        p1b = {'panels': [{'panel_index': i, 'placements': [dict(at_centre, **extra)]}
                          for i, extra in ((1, {}), (2, {}), (3, {'anchor': 'mirror-front'}), (4, {}))]}
        carried = _carry_over(p1b, [Issue(2, 1, 'Evelin', 'moves 1.1 m across a continuous cut')], {'panel': prev}, {})
        spots = [(p['placements'][0]['anchor'], p['placements'][0]['relation']) for p in carried['panels']]
        self.assertEqual(spots, [('carpet-center', 'in-front-of')] * 2 + [('mirror-front', 'at'), ('carpet-center', 'at')])
        self.assertEqual(p1b['panels'][0]['placements'][0]['relation'], 'at')  # the original is untouched
        self.assertIsNone(_carry_over(p1b, [Issue(2, 1, 'Evelin', 'placement off')], {'panel': prev}, {}))
