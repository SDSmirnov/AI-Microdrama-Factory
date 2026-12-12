"""The plan stops for casting: a person or place it features with no ref gets a blank card and exit 3; a resumed
run whose names were cast since goes on. Oldie scene 7 staged Akiro and Okinawa with location ''."""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.commands.screenplay import NEEDS_CASTING, _cast_gate
from lib.core.utils import REQUESTED_DIR, ref_jsons
from lib.studio.screenwriter.cast import requested_casting

BIBLE = {'entities': {'akiro-kurosava': {'key': 'akiro-kurosava', 'ref_name': 'Akiro-Kurosava', 'type': 'Character',
                                         'aliases': ['Акиро Куросава'], 'chapters': ['s01e001']}}}
REFS = {'Dzhoshua': {'type': 'Character'}, 'Dojo-View-From-Entrance': {'type': 'Room'}}


def _plan(*scenes) -> dict:
    return {'episodes': [{'episode_id': 1, 'chapter_id': 's01e001', 'scenes': [
        {'scene_local_id': i, 'location': 'Dojo', 'environment': {'kind': 'single', 'places': ['Dojo']}, **s}
        for i, s in enumerate(scenes, 1)]}]}


AKIRO = {'name': 'Akiro-Kurosava', 'type': 'Character', 'quote': 'узкие холодные глаза Акиро Куросавы'}
OKINAWA = {'name': 'Okinawa-Coast', 'type': 'Outdoor', 'quote': 'берег Окинавы'}


class RequestedCastingTests(unittest.TestCase):
    def test_a_bible_entity_takes_its_ref_name_and_key(self):
        cards = requested_casting(_plan({'cast_requests': [AKIRO]}, {'cast_requests': [AKIRO]}), BIBLE, REFS)
        self.assertEqual(cards['Akiro-Kurosava'] | {}, {'name': 'Akiro-Kurosava', 'type': 'Character',
                                                         'bible_key': 'akiro-kurosava', 'needs_cast': True,
                                                         'requested_by': ['ep1/s1', 'ep1/s2']})

    def test_a_name_the_bible_lacks_keeps_the_quote_and_chapter(self):
        card = requested_casting(_plan({'location': 'Okinawa-Coast', 'cast_requests': [OKINAWA]}), BIBLE, REFS)
        self.assertEqual(card['Okinawa-Coast']['source_quote'], 'берег Окинавы')
        self.assertEqual((card['Okinawa-Coast']['type'], card['Okinawa-Coast']['chapter']), ('Outdoor', 's01e001'))

    def test_a_place_with_no_ref_is_requested_without_cast_requests(self):
        cards = requested_casting(_plan({'environment': {'kind': 'area', 'places': ['Dojo', 'Dojo-Roof']}}), BIBLE,
                                  REFS)
        self.assertEqual(list(cards), ['Dojo-Roof'])

    def test_main_cast_and_carded_places_do_not_stop(self):
        self.assertEqual(requested_casting(_plan({'cast_requests': [{**AKIRO, 'name': 'Dzhoshua'}]}), BIBLE, REFS),
                         {})


class GateTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.project = SimpleNamespace(ref_dir=self.dir, character_info=dict(REFS))

    def test_a_request_writes_its_card_out_of_the_ref_glob_and_exits_3(self):
        with self.assertRaises(SystemExit) as stop:
            _cast_gate(self.project, BIBLE)(_plan({'cast_requests': [AKIRO]}))
        self.assertEqual(stop.exception.code, NEEDS_CASTING)
        card = json.loads((self.dir / REQUESTED_DIR / 'akiro-kurosava.json').read_text())
        self.assertTrue(card['needs_cast'])
        self.assertEqual(ref_jsons(self.dir), [])

    def test_a_resumed_run_with_the_name_cast_goes_on(self):
        self.project.character_info['Akiro-Kurosava'] = {'type': 'Character', 'bible_key': 'akiro-kurosava'}
        self.assertIsNone(_cast_gate(self.project, BIBLE)(_plan({'cast_requests': [AKIRO]})))


if __name__ == '__main__':
    unittest.main()
