"""Ledger places behavior."""
import unittest


class OneWordAnchorTests(unittest.TestCase):
    def test_a_one_word_anchor_is_where_pass_1a_puts_them(self):
        """S7: Pass 1A sat Janet in [armchair]; '[armchair]' read as no anchor, so carrying her over from S6's
        [kitchenette-doorway] cost nothing and she sat on air at the doorway through P1-P5."""
        from lib.studio.continuity import ledger
        panel = {'state': {'actors': [{'name': 'Janet', 'position': 'seated in [armchair] near the far corner'}]}}
        self.assertEqual(ledger.places(panel)['Janet'].anchor, 'armchair')
        self.assertEqual(ledger.ANCHOR.findall('on [couch] toward [couch-side-table], at [P1]'), ['couch', 'couch-side-table'])
