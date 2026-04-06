"""critic.capped_refs: the judge's ref images are capped, and the location always keeps a slot."""
import unittest


from lib.studio.qa.critic import capped_refs


class CappedRefsTests(unittest.TestCase):
    def test_crowded_panel_keeps_its_location(self):
        chars = [f'C{i}' for i in range(8)]
        with self.assertLogs('lib.studio.qa.critic', 'WARNING'):
            self.assertEqual(capped_refs(chars, ['Ward-VFE'], cap=6), chars[:5] + ['Ward-VFE'])

    def test_free_slots_take_more_locations(self):
        self.assertEqual(capped_refs(['A', 'B'], ['Ward', 'Corridor', 'Ward'], cap=6), ['A', 'B', 'Ward', 'Corridor'])
        self.assertEqual(capped_refs(['A', 'Ward'], ['Ward'], cap=2), ['A', 'Ward'])  # deduped, the location's
        self.assertEqual(capped_refs([], ['L1', 'L2', 'L3'], cap=2), ['L1', 'L2'])


