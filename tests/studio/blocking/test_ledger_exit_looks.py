"""Ledger exit looks behavior."""
import unittest
import unittest.mock
from lib.studio.continuity import ledger


ROOM = 'Living-View-From-Entrance'


def look(name, ref, motion=''):
    return {'name': name, 'visual_ref': ref, 'motion_action': motion, 'in_frame': True, 'vehicle_position': None}


class ExitLookTests(unittest.TestCase):
    """S1 P9 opened on the corset the cut in that very panel makes."""

    def test_the_last_panel_opens_on_the_look_its_action_changes(self):
        spec = {'scene_local_id': 1, 'location': 'Living',
                'exit_state': [{'character': 'Eve', 'visual_ref': 'Eve-Corset'}]}
        cut = [{'panel_index': 9, 'location_references': [ROOM], 'state': {'actors': [
            look('Eve', 'Eve-Gown', 'he slices both straps')]}}]
        self.assertEqual(ledger.declared_issues(cut, spec), [])
        cut[0]['state']['actors'][0]['motion_action'] = 'stands still'
        self.assertIn('wardrobe', str(ledger.declared_issues(cut, spec)[0]))

    def test_the_next_scene_opens_on_the_changed_look(self):
        s1 = {'scene_id': 1, 'panels': [{'panel_index': 9, 'location_references': [ROOM], 'state': {'actors': [
            look('Eve', 'Eve-Gown', 'he slices both straps')]}}]}
        s2 = {'scene_id': 2, 'panels': [{'panel_index': 1, 'location_references': [ROOM], 'state': {'actors': [
            look('Eve', 'Eve-Corset')]}}]}
        self.assertEqual(ledger.check([s1, s2]), [])
        s1['panels'][0]['state']['actors'][0]['motion_action'] = ''
        self.assertIn('wardrobe', str(ledger.check([s1, s2])[0]))
