"""Shared anchor-token parsing: one pattern source in utils, re-exported by ledger."""
import unittest

from lib.core import utils
from lib.studio.continuity import ledger
from lib.studio.geometry.blocking.annotation import _in_cabin
from lib.studio.geometry.blocking.panel_checks import move_targets
from lib.studio.geometry.blocking.panel_props import resting_props


class AnchorPatternTests(unittest.TestCase):
    def test_ledger_reexports_the_shared_anchor_pattern(self):
        self.assertIs(ledger.ANCHOR, utils.ANCHOR)
        self.assertEqual(utils.ANCHOR.findall('on [couch] toward [couch-side-table], at [P1]'),
                         ['couch', 'couch-side-table'])

    def test_bracketed_refs_keep_any_label_inside_brackets(self):
        self.assertEqual(utils.bracketed_refs("seated at [Janet's table] near [couch]"), ["Janet's table", 'couch'])
        self.assertEqual(utils.bracketed_refs(''), [])

    def test_anchor_token_spans_read_bracketed_and_bare_ids_once(self):
        text = 'seated in [armchair] near kitchenette-doorway and [couch]'
        spans = utils.anchor_token_spans(text)
        self.assertEqual([(token, text[s:e]) for token, (s, e) in spans],
                         [('armchair', '[armchair]'), ('kitchenette-doorway', 'kitchenette-doorway'),
                          ('couch', '[couch]')])


class OneWordAnchorTests(unittest.TestCase):
    def test_a_move_to_a_one_word_anchor_is_a_move_target(self):
        self.assertEqual(move_targets('walks to [bar] and turns'), ['bar'])
        self.assertEqual(move_targets('crosses to [bar-counter]'), ['bar-counter'])
        self.assertEqual(move_targets('peers toward [bar]'), [])

    def test_a_one_word_anchor_in_car_text_is_unbracketed(self):
        actor = {'position': 'at [street-curb]', 'gaze_target': 'toward [bar]'}
        _in_cabin(actor)
        self.assertEqual(actor['position'], '')
        self.assertEqual(actor['gaze_target'], 'toward bar')

    def test_resting_props_reads_a_one_word_bracket_id(self):
        anchors = {'room_m': [10, 10], 'objects': [], 'zones': [{'id': 'bar', 'x': 0.5, 'y': 0.5}]}
        state = {'props': [{'name': 'Knife', 'position': 'lying at [bar]'}]}
        self.assertEqual(resting_props(state, anchors), (('Knife', 'bar'),))


