"""Archivist text cleanup behavior."""
import unittest
from lib.studio.bible.enrichment import _drop_bleed, _undumped, _well_formed
from tests.support import placement_actor as actor


CHAIR = {'anchor': 'operator-chair', 'relation': 'on', 'posture': 'seated'}


def chen(gaze='', **extra):
    a = actor('Chen', gaze=gaze, posture='seated', position='seated on [operator-chair] facing the desk', **extra)
    a['placement'] = {**a['placement'], **CHAIR}
    return a


class BibleTextTests(unittest.TestCase):
    DUMP = ('A two-meter robot crab of burnt clay. Features: body-shell (applies_from: T01, refs: [s01e001#001/52]); '
            'Variants: [{"label":"burning","time_context":{"from":"T01"}}]. Conflicts: [].')

    def test_a_dump_of_the_answer_is_cut_from_the_look(self):
        self.assertEqual(_undumped('Krab', self.DUMP), 'A two-meter robot crab of burnt clay.')
        self.assertEqual(_undumped('x', 'A coat: grey wool, 0.5 m long.'), 'A coat: grey wool, 0.5 m long.')
        self.assertFalse(_well_formed({'visual_desc': self.DUMP}))  # a batch entry like it is described alone

    def test_another_persons_trait_is_cut_from_a_look(self):
        lin = {'type': 'Character', 'ref_name': 'Lin', 'chapters': ['c1'], 'visual_desc': 'Plump man in a uniform.',
               'refs': [{'fact': 'wearing uniform one size too big'}, {'fact': 'wearing boots one size too small'}]}
        chen = {'type': 'Character', 'ref_name': 'Chen', 'chapters': ['c1'], 'refs': [{'fact': 'twenty-six years old'}],
                'visual_desc': 'Twenty-six-year-old robotics engineer wearing a uniform that is one size too big, '
                               'with boots one size too small, carrying a paper checklist and pencil.'}
        far = {**chen, 'ref_name': 'Far', 'chapters': ['c9']}  # shares no chapter with Lin: nothing to copy from
        entities = {'lin': lin, 'chen': chen, 'far': far}
        _drop_bleed(entities)
        self.assertEqual(chen['visual_desc'], 'Twenty-six-year-old robotics engineer, carrying a paper checklist and pencil.')
        self.assertEqual(lin['visual_desc'], 'Plump man in a uniform.')
        self.assertIn('one size too big', far['visual_desc'])
