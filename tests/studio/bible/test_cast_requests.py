"""The plan stops for casting: a person or place it features with no ref gets a blank card and exit 3; a resumed
run whose names were cast since goes on. Oldie scene 7 staged Akiro and Okinawa with location ''; Eagan's plan
requested "Martin and Daphne's Apartment" (spaces, an apostrophe) and cards that said nothing of what they were."""
import json
import shutil
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from types import SimpleNamespace


from lib.commands.screenplay import NEEDS_CASTING, _cast_gate
from lib.core.utils import REQUESTED_DIR, ref_jsons
from lib.studio.casting.bible_casting import requested_keys
from lib.studio.screenwriter.cast import requested_casting
from lib.studio.screenwriter.episodes import canonical_places

BIBLE = {'entities': {'akiro-kurosava': {'key': 'akiro-kurosava', 'ref_name': 'Akiro-Kurosava', 'type': 'Character',
                                         'aliases': ['Акиро Куросава'], 'chapters': ['s01e001']}}}
REFS = {'Dzhoshua': {'type': 'Character'}, 'Dojo-View-From-Entrance': {'type': 'Room'}}


def _plan(*scenes) -> dict:
    return {'episodes': [{'episode_id': 1, 'chapter_id': 1, 'scenes': [
        {'scene_local_id': i, 'location': 'Dojo', 'environment': {'kind': 'single', 'places': ['Dojo']}, **s}
        for i, s in enumerate(scenes, 1)]}]}


AKIRO = {'name': 'Akiro-Kurosava', 'type': 'Character', 'quote': 'узкие холодные глаза Акиро Куросавы'}
OKINAWA = {'name': 'Okinawa-Coast', 'type': 'Outdoor', 'quote': 'берег Окинавы'}


class RequestedCastingTests(unittest.TestCase):
    def test_a_bible_entity_takes_its_ref_name_and_key(self):
        cards = requested_casting(_plan({'cast_requests': [AKIRO]}, {'cast_requests': [AKIRO]}), BIBLE, REFS,
                                  's01e002')
        self.assertEqual(cards['Akiro-Kurosava'] | {}, {'name': 'Akiro-Kurosava', 'type': 'Character',
                                                         'bible_key': 'akiro-kurosava', 'needs_cast': True,
                                                         'requested_by': ['ep1/s1', 'ep1/s2'], 'chapter': 's01e002'})

    def test_a_name_the_bible_lacks_keeps_the_quote_and_chapter(self):
        card = requested_casting(_plan({'location': 'Okinawa-Coast', 'cast_requests': [OKINAWA]}), BIBLE, REFS,
                                 's01e001')
        self.assertEqual(card['Okinawa-Coast']['source_quote'], 'берег Окинавы')
        self.assertEqual((card['Okinawa-Coast']['type'], card['Okinawa-Coast']['chapter']), ('Outdoor', 's01e001'))

    def test_a_place_with_no_ref_is_requested_without_cast_requests(self):
        cards = requested_casting(_plan({'environment': {'kind': 'area', 'places': ['Dojo', 'Dojo-Roof']}}), BIBLE,
                                  REFS)
        self.assertEqual(list(cards), ['Dojo-Roof'])

    def test_a_street_of_a_route_is_an_outdoor_place_and_its_rooms_are_not(self):
        env = {'kind': 'route', 'places': ['Dojo', 'Elm-Street', 'Oak-Street', 'Drugstore'],
               'turns': [{'from': 'Elm-Street', 'to': 'Oak-Street', 'turn': 'left'}]}
        cards = requested_casting(_plan({'environment': env}), BIBLE, REFS)
        self.assertEqual({n: c['type'] for n, c in cards.items()},
                         {'Elm-Street': 'Outdoor', 'Oak-Street': 'Outdoor', 'Drugstore': 'Room'})

    def test_main_cast_and_carded_places_do_not_stop(self):
        self.assertEqual(requested_casting(_plan({'cast_requests': [{**AKIRO, 'name': 'Dzhoshua'}]}), BIBLE, REFS),
                         {})

    def test_a_garment_or_furniture_is_not_requested(self):
        bible = {'entities': {'couch': {'key': 'couch', 'ref_name': 'Couch', 'type': 'Object', 'aliases': []}}}
        requests = [{'name': n, 'type': 'Object'} for n in ('Couch', 'Protec-Suit-Special', 'Cigarette')]
        self.assertEqual(list(requested_casting(_plan({'cast_requests': requests}), bible, REFS)), ['Cigarette'])


BARISTA = {'name': 'Barista', 'type': 'Character', 'quote': 'I bought a latte for me and an espresso for her.',
           'description': 'Barista in the street coffee shop, male, young',
           'reason': 'implied: buying a latte implies a barista'}


class CardNameAndWordTests(unittest.TestCase):
    def test_a_place_takes_ref_form_in_the_plan_and_its_card(self):
        plan = canonical_places(_plan({'location': "Martin and Daphne's Apartment", 'environment': {
            'kind': 'single', 'places': ["Martin and Daphne's Apartment", 'Dojo']}, 'cast_requests': [
            {**OKINAWA, 'name': 'Okinawa coast'}, BARISTA]}), REFS)
        scene = plan['episodes'][0]['scenes'][0]
        self.assertEqual((scene['location'], scene['environment']['places'], scene['cast_requests'][0]['name']),
                         ('Martin-And-Daphnes-Apartment', ['Martin-And-Daphnes-Apartment', 'Dojo'], 'Okinawa-Coast'))
        self.assertEqual(sorted(requested_casting(plan, BIBLE, REFS)),
                         ['Barista', 'Martin-And-Daphnes-Apartment', 'Okinawa-Coast'])

    def test_a_card_the_bible_lacks_says_what_it_is_and_why(self):
        card = requested_casting(_plan({'cast_requests': [BARISTA]}), BIBLE, REFS)['Barista']
        self.assertEqual((card['description'], card['reason']), (BARISTA['description'], BARISTA['reason']))
        with tempfile.TemporaryDirectory() as tmp:
            bible = {'entities': {}, 'chapters': [], 'periods': []}
            requested_keys(bible, {Path(tmp) / 'barista.json': card}, {}, SimpleNamespace(bible_dir=Path(tmp)))
        self.assertEqual(bible['entities']['barista']['role'],
                         'Barista in the street coffee shop, male, young; implied: buying a latte implies a barista; '
                         'requested by the screenplay (ep1/s1)')


class ChapterTests(unittest.TestCase):
    """Learning E02: the plan's chapter_id 2 went into each requested entity, its refs left out of the next plan of
    s01e002, and every room was requested again under a new name."""
    def _keys(self, bible, card):
        with tempfile.TemporaryDirectory() as tmp, patch('lib.studio.casting.bible_casting.render_markdown', return_value=''):
            requested_keys(bible, {Path(tmp) / 'card.json': card}, {}, SimpleNamespace(bible_dir=Path(tmp)))

    def test_a_requested_entity_belongs_to_the_bible_chapter_asking(self):
        bible = {'entities': {}, 'chapters': [{'id': 's01e002', 'periods': ['T04']}], 'periods': []}
        self._keys(bible, requested_casting(_plan({'cast_requests': [BARISTA]}), bible, REFS, 's01e002')['Barista'])
        self.assertEqual((bible['entities']['barista']['chapters'], bible['entities']['barista']['periods']),
                         (['s01e002'], ['T04']))

    def test_a_place_requested_in_a_flashback_is_of_its_period(self):
        bible = {'entities': {}, 'chapters': [{'id': 's01e002', 'periods': ['T05', 'T03']}], 'periods': [],
                 'detours': [{'id': 's01e002#001~1', 'period': 'T03', 'where': [], 'who': []}]}
        card = requested_casting(_plan({'cast_requests': [OKINAWA], 'detour_id': 's01e002#001~1'}), bible, REFS,
                                 's01e002')['Okinawa-Coast']
        self._keys(bible, card)
        self.assertEqual(bible['entities']['okinawa-coast']['periods'], ['T03'])

    def test_a_known_entity_requested_by_another_chapter_joins_it(self):
        bible = json.loads(json.dumps(BIBLE)) | {'chapters': [{'id': c, 'periods': []} for c in ('s01e001', 's01e002')],
                                                'periods': []}
        self._keys(bible, requested_casting(_plan({'cast_requests': [AKIRO]}), bible, REFS, 's01e002')['Akiro-Kurosava'])
        self.assertEqual(bible['entities']['akiro-kurosava']['chapters'], ['s01e001', 's01e002'])
        self._keys(bible, {'name': 'Akiro-Kurosava', 'chapter': 2})  # no bible chapter: nothing joined
        self.assertEqual(bible['entities']['akiro-kurosava']['chapters'], ['s01e001', 's01e002'])


class GateTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.project = SimpleNamespace(ref_dir=self.dir, character_info=dict(REFS))

    def test_a_request_writes_its_card_out_of_the_ref_glob_and_exits_3(self):
        with self.assertRaises(SystemExit) as stop:
            _cast_gate(self.project, BIBLE, 's01e001')(_plan({'cast_requests': [AKIRO]}))
        self.assertEqual(stop.exception.code, NEEDS_CASTING)
        card = json.loads((self.dir / REQUESTED_DIR / 'akiro-kurosava.json').read_text())
        self.assertTrue(card['needs_cast'])
        self.assertEqual(ref_jsons(self.dir), [])

    def test_a_resumed_run_with_the_name_cast_goes_on(self):
        self.project.character_info['Akiro-Kurosava'] = {'type': 'Character', 'bible_key': 'akiro-kurosava'}
        self.assertIsNone(_cast_gate(self.project, BIBLE, 's01e001')(_plan({'cast_requests': [AKIRO]})))


