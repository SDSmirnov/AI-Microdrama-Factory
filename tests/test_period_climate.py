"""A period's time of day and climate reach casting: Sniper's June night had no 'night', Oldie's night shore no
period fields at all, and the casting prompt never saw a period's season or weather."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.studio import archivist
from lib.studio.bible_casting import Slot, _slot_line, climate, plan

TEXT = 'Ночь. Он ждал. Утром он вспомнил: днём на берегу было жарко. И снова ночь.'


def _times(chunk_times: dict, detour_time: str = '', assign: dict | None = None) -> dict:
    chunks = [archivist.Chunk(f'c#{i:03d}', 'c', 0, TEXT) for i in range(1, len(chunk_times) + 1)]
    extracted = {c.id: {'time': {'time_of_day': chunk_times[c.id]}} for c in chunks}
    if detour_time:
        extracted[chunks[0].id]['detours'] = [{'starts_at': 'днём', 'ends_at': 'жарко', 'time_of_day': detour_time}]
    periods = {'T01': {'id': 'T01'}, 'T02': {'id': 'T02'}}
    archivist._times_of_day(periods, assign or {c.id: 'T01' for c in chunks}, chunks, extracted)
    return {pid: p['time_of_day'] for pid, p in periods.items()}


class TimeOfDayTests(unittest.TestCase):
    def test_fragments_that_agree_give_the_period_its_time(self):
        self.assertEqual(_times({'c#001': 'night', 'c#002': 'Night'})['T01'], 'night')

    def test_fragments_that_differ_leave_it_empty(self):
        self.assertEqual(_times({'c#001': 'night', 'c#002': 'morning'})['T01'], '')

    def test_an_unstated_fragment_does_not_count_against_the_others(self):
        self.assertEqual(_times({'c#001': 'night', 'c#002': ''})['T01'], 'night')

    def test_a_detour_passage_counts_for_its_own_period(self):
        times = _times({'c#001': 'night'}, 'afternoon', {'c#001': 'T01', 'c#001~1': 'T02'})
        self.assertEqual(times, {'T01': 'night', 'T02': 'afternoon'})


BIBLE = {'periods': [{'id': 'T01', 'label': 'Carnival night', 'season': 'winter', 'month': 'February', 'time_of_day': 'evening',
                      'weather': 'rain'},
                     {'id': 'T02', 'label': 'Later', 'season': '', 'month': '', 'weather': ''}],
         'entities': {}}
FORTUNATO = {'key': 'fortunato', 'ref_name': 'Fortunato', 'type': 'Character', 'periods': ['T02', 'T01'],
             'variants': [{'label': 'drunk', 'time_context': {'from': 'T02', 'to': 'T02'}, 'context': 'later',
                           'variance': 'reeling', 'description': 'drunk'}]}


class CastingClimateTests(unittest.TestCase):
    def test_the_base_look_takes_its_first_period_s_climate(self):
        base, drunk = plan(BIBLE, FORTUNATO, None)
        self.assertIn('CLIMATE: winter, February, evening, rain.', _slot_line(FORTUNATO, base))
        self.assertNotIn('CLIMATE', _slot_line(FORTUNATO, drunk))

    def test_a_place_s_views_carry_it(self):
        street = {'key': 'street', 'ref_name': 'Street', 'type': 'Outdoor', 'periods': ['T01']}
        self.assertTrue(all(s.climate == 'winter, February, evening, rain' for s in plan(BIBLE, street, None)))

    def test_no_known_climate_adds_nothing(self):
        self.assertEqual(climate(BIBLE, 'T02'), '')
        self.assertNotIn('CLIMATE', _slot_line(FORTUNATO, Slot('fortunato', '', '', 'Fortunato')))


if __name__ == '__main__':
    unittest.main()
