"""detail-rooms: draft → self-critique for both the vocabulary and every view."""
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.core.project import Project
from lib.core.schemas import (
    ROOM_DETAIL_CRITIQUE_SCHEMA, ROOM_DETAIL_SCHEMA,
    ROOM_VOCABULARY_CRITIQUE_SCHEMA, ROOM_VOCABULARY_SCHEMA,
)
from lib.studio.artist import _ROOM_VIEWS, detail_room_refs
from lib.studio.room_geometry import BEHIND_CAMERA

DRAFT_VOCAB = [
    {'id': 'server-rack-row', 'description': 'Racks along the left wall.'},
    {'id': 'side-door', 'description': 'A second door on the left wall.'},  # invented
]
CLEAN_VOCAB = DRAFT_VOCAB[:1]


class FakeLLM:
    def __init__(self, critic_ok=True):
        self.critic_ok = critic_ok
        self.calls = []

    def make_json(self, prompt, schema):
        self.calls.append((schema, prompt))
        if schema is ROOM_VOCABULARY_SCHEMA:
            return {'named_positions': DRAFT_VOCAB}
        if schema is ROOM_VOCABULARY_CRITIQUE_SCHEMA:
            if not self.critic_ok:
                return None
            return {'issues': ['side-door: not in story; remove'], 'named_positions': CLEAN_VOCAB}
        if schema is ROOM_DETAIL_SCHEMA:
            return {'enriched_visual_desc': 'Draft without ids.'}
        if schema is ROOM_DETAIL_CRITIQUE_SCHEMA:
            if not self.critic_ok:
                return None
            return {'issues': ['missing server-rack-row'],
                    'revised_visual_desc': 'Racks `server-rack-row` image-left. Empty room.'}
        raise AssertionError(schema)


class DetailRoomsCritiqueTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Project()
        self.project.ref_dir = Path(tmp.name)
        self.project.max_workers = 1
        self.vfe = self.project.ref_dir / 'hold-view-from-entrance.json'
        self.vfe.write_text(json.dumps({
            'name': 'Hold-View-From-Entrance', 'type': 'Room',
            'visual_desc': 'Steel hold, one entrance hatch.', 'style_reference': '',
        }))

    def _saved(self):
        return json.loads(self.vfe.read_text())

    def test_critique_corrects_vocabulary_and_view(self):
        llm = FakeLLM()
        detail_room_refs('Story text.', llm, self.project)
        data = self._saved()
        self.assertEqual(data['room_vocabulary'], CLEAN_VOCAB)
        self.assertEqual(data['visual_desc'], 'Racks `server-rack-row` image-left. Empty room.')
        # The view drafts use the critiqued vocabulary, not the invented door.
        view_prompt = next(p for s, p in llm.calls if s is ROOM_DETAIL_SCHEMA)
        self.assertNotIn('side-door', view_prompt)
        # The view critic is told which ids the draft dropped.
        critique_prompt = next(p for s, p in llm.calls if s is ROOM_DETAIL_CRITIQUE_SCHEMA)
        self.assertIn('missing from the draft: server-rack-row', critique_prompt)
        self.assertIn('Steel hold, one entrance hatch.', critique_prompt)

    def test_every_room_view_declares_what_is_behind_its_camera(self):
        self.assertLessEqual({suffix for suffix, _ in _ROOM_VIEWS}, set(BEHIND_CAMERA))  # outdoor views too

    def test_view_draft_and_critique_know_what_is_behind_the_camera(self):
        self.vfe.with_name('hold-view-to-entrance.json').write_text(json.dumps({
            'name': 'Hold-View-To-Entrance', 'type': 'Room',
            'visual_desc': 'Looking back at the hatch.', 'style_reference': '',
        }))
        llm = FakeLLM()
        detail_room_refs('Story text.', llm, self.project)
        for schema in (ROOM_DETAIL_SCHEMA, ROOM_DETAIL_CRITIQUE_SCHEMA):
            prompts = [p for s, p in llm.calls if s is schema]
            self.assertTrue(any('NOT VISIBLE: the entrance wall' in p and 'VIEW: View-From-Entrance' in p
                                for p in prompts))
            self.assertTrue(any('NOT VISIBLE: the far wall' in p and 'VIEW: View-To-Entrance' in p
                                for p in prompts))

    def test_every_room_prompt_carries_door_handedness(self):
        llm = FakeLLM()
        detail_room_refs('Story text.', llm, self.project)
        self.assertEqual(len({id(s) for s, _ in llm.calls}), 4)
        for schema, prompt in llm.calls:
            self.assertIn('fixed mechanism, handedness and state', prompt, schema)

    def test_ids_with_stray_cyrillic_are_made_ascii_before_the_views_use_them(self):
        llm = FakeLLM()
        llm.make_json = lambda prompt, schema, real=llm.make_json: (
            {'issues': [], 'named_positions': [{'id': 'birbanте-Counter spot', 'description': 'd'}]}
            if schema is ROOM_VOCABULARY_CRITIQUE_SCHEMA else real(prompt, schema))
        detail_room_refs('Story text.', llm, self.project)
        self.assertEqual(self._saved()['room_vocabulary'], [{'id': 'birbante-counter-spot', 'description': 'd'}])
        self.assertIn('birbante-counter-spot', next(p for s, p in llm.calls if s is ROOM_DETAIL_SCHEMA))

    def test_views_added_after_detailing_are_written_from_the_saved_vocabulary(self):
        # Runaway S01E01: room-plan added By-Entrance after detail-rooms; it kept a contradictory raw description.
        self.vfe.write_text(json.dumps({**self._saved(), 'visual_desc': 'Detailed.', 'details_applied': True,
                                        'room_vocabulary': CLEAN_VOCAB}))
        added = self.vfe.with_name('hold-view-by-entrance.json')
        added.write_text(json.dumps({'name': 'Hold-View-By-Entrance', 'type': 'Room',
                                     'visual_desc': 'Raw.', 'style_reference': ''}))
        llm = FakeLLM()
        detail_room_refs('Story text.', llm, self.project)
        self.assertEqual({id(s) for s, _ in llm.calls}, {id(ROOM_DETAIL_SCHEMA), id(ROOM_DETAIL_CRITIQUE_SCHEMA)})
        self.assertTrue(all('VIEW: View-By-Entrance' in p for _, p in llm.calls))
        new = json.loads(added.read_text())
        self.assertEqual((new['room_vocabulary'], new['details_applied']), (CLEAN_VOCAB, True))
        self.assertEqual(self._saved()['visual_desc'], 'Detailed.')

    def test_a_fully_detailed_room_makes_no_calls(self):
        self.vfe.write_text(json.dumps({**self._saved(), 'details_applied': True, 'room_vocabulary': CLEAN_VOCAB}))
        llm = FakeLLM()
        detail_room_refs('Story text.', llm, self.project)
        self.assertEqual(llm.calls, [])

    def _views(self, *suffixes):
        for suffix in suffixes:
            self.vfe.with_name(f'hold-{suffix.lower()}.json').write_text(json.dumps(
                {'name': f'Hold-{suffix}', 'type': 'Room', 'visual_desc': 'Raw.', 'style_reference': ''}))

    def _detailed(self):
        return {json.loads(f.read_text())['name'] for f in self.project.ref_dir.glob('hold-*.json')
                if json.loads(f.read_text()).get('details_applied')}

    def test_truth_scope_details_only_the_entrance_views(self):
        # 6 calls a room instead of 18: room-plan and the screenplay need the vocabulary and the truth views only
        self._views('View-To-Entrance', 'View-From-Left-Wall', 'View-By-Far-Wall')
        llm = FakeLLM()
        detail_room_refs('Story text.', llm, self.project, views='truth')
        self.assertEqual(self._detailed(), {'Hold-View-From-Entrance', 'Hold-View-To-Entrance'})
        self.assertEqual(len(llm.calls), 6)

    def test_used_scope_adds_the_views_panels_name_from_the_saved_vocabulary(self):
        self._views('View-To-Entrance', 'View-From-Left-Wall', 'View-By-Far-Wall')
        detail_room_refs('Story text.', FakeLLM(), self.project, views='truth')
        self.project.output_dir = self.project.ref_dir / 'render'
        self.project.output_dir.mkdir()
        (self.project.output_dir / 'animation_metadata.json').write_text(json.dumps({'scenes': [
            {'panels': [{'location_references': ['Hold-View-From-Left-Wall']}]}]}))
        llm = FakeLLM()
        detail_room_refs('Story text.', llm, self.project, views='used')
        self.assertNotIn(id(ROOM_VOCABULARY_SCHEMA), {id(sc) for sc, _ in llm.calls})
        self.assertEqual(self._detailed(), {'Hold-View-From-Entrance', 'Hold-View-To-Entrance',
                                            'Hold-View-From-Left-Wall'})

    def test_forced_scope_unmarks_views_that_kept_the_old_vocabulary(self):
        self._views('View-To-Entrance', 'View-By-Far-Wall')
        detail_room_refs('Story text.', FakeLLM(), self.project)
        detail_room_refs('Story text.', FakeLLM(), self.project, force=True, views='truth')
        self.assertEqual(self._detailed(), {'Hold-View-From-Entrance', 'Hold-View-To-Entrance'})

    def test_failed_critic_keeps_drafts(self):
        detail_room_refs('Story text.', FakeLLM(critic_ok=False), self.project)
        data = self._saved()
        self.assertEqual(data['room_vocabulary'], DRAFT_VOCAB)
        self.assertEqual(data['visual_desc'], 'Draft without ids.')


    def test_rooms_run_in_parallel_and_one_failure_spares_the_others(self):
        """Rooms run AI_CONCURRENCY at a time; a room whose call raises is returned failed, the others are saved."""
        self.project.max_workers = 4
        (self.project.ref_dir / 'vault-view-from-entrance.json').write_text(json.dumps({
            'name': 'Vault-View-From-Entrance', 'type': 'Room', 'visual_desc': 'VAULT', 'style_reference': ''}))
        release = threading.Barrier(2, timeout=5)

        class TwoRoomLLM(FakeLLM):
            def make_json(self, prompt, schema):
                if schema is ROOM_VOCABULARY_SCHEMA:
                    release.wait()  # both rooms in flight at once, or the barrier times out
                    if 'VAULT' in prompt:
                        raise RuntimeError('provider error')
                return super().make_json(prompt, schema)

        with self.assertLogs('lib.studio.artist.room_detail', 'ERROR'):
            failed = detail_room_refs('Story text.', TwoRoomLLM(), self.project)
        self.assertEqual(failed, ['Vault'])
        self.assertEqual(self._saved()['room_vocabulary'], CLEAN_VOCAB)



class DressedSetTests(unittest.TestCase):
    """Shekley, a weak vocabulary model: a 12 m² kitchen of a table, a stove and a counter, no chairs."""
    BARE = [{'id': 'kitchen', 'kind': 'room-wide', 'description': '3 m wide, 4 m deep kitchen.'},
            {'id': 'kitchen-table', 'kind': 'object'}, {'id': 'stove', 'kind': 'object'},
            {'id': 'cocktail-counter', 'kind': 'object'}, {'id': 'doorway-to-living-room', 'kind': 'object'}]

    def test_a_bare_room_and_a_table_without_seats_are_flagged(self):
        from lib.studio.room_geometry import dressing_issues
        issues = dressing_issues(self.BARE, (3.0, 4.0))
        self.assertEqual(len(issues), 2)
        self.assertIn('3 pieces', issues[0])
        dressed = [*self.BARE, *({'id': i, 'kind': 'object'} for i in ('kitchen-chair-1', 'kitchen-chair-2', 'sink',
                                                                        'refrigerator', 'wall-cupboards'))]
        self.assertEqual(dressing_issues(dressed, (3.0, 4.0)), [])

    def test_a_short_vocabulary_gets_one_more_critique_told_what_is_short(self):
        from lib.studio.artist import room_detail as rd
        prompts = []

        class LLM:
            def make_json(self, prompt, schema):
                prompts.append(prompt)
                return {'named_positions': DressedSetTests.BARE}

        views = {'View-From-Entrance': {'visual_desc': 'A kitchen 3 m wide and 4 m deep.'}}
        rd._build_vocabulary(LLM(), 'Kitchen', 'text', views, None, set(), set())
        self.assertEqual(len(prompts), 3)  # draft, critique, critique told the count
        self.assertIn('DETERMINISTIC CHECK: 3 pieces', prompts[2])
        self.assertIn(rd.DRESSED_SET, prompts[0])

if __name__ == '__main__':
    unittest.main()


class HandPropTests(unittest.TestCase):
    """Match.In.Hell run 2: every view showed the bouquet on the floor before it was thrown."""

    def test_a_handled_prop_with_a_ref_is_no_object(self):
        from lib.studio.artist.room_detail import _drop_hand_props, _prop_keys
        props = _prop_keys({'Wedding-Bouquet': {'type': 'Object'}, 'Double-Doors': {'type': 'Object'},
                            'Bride': {'type': 'Character'}})
        self.assertEqual(props, {'wedding-bouquet', 'double-doors'})
        vocabulary = [
            {'id': 'wedding-bouquet', 'kind': 'object', 'description': 'Start state held in both hands of the bride.'},
            {'id': 'double-doors', 'kind': 'object', 'description': 'Heavy leaves, closed flush.'},
            {'id': 'bouquet-drop-zone', 'kind': 'zone', 'description': 'Where the bouquet is thrown.'},
            {'id': 'vase', 'kind': 'object', 'description': 'A vase she carries in.'}]  # no ref: set dressing
        self.assertEqual([p['id'] for p in _drop_hand_props('Hall', vocabulary, props)],
                         ['double-doors', 'bouquet-drop-zone', 'vase'])


class ZoneNameTests(unittest.TestCase):
    """WWIMF fresh run: zones named after people ('evelyn-step-zone') sent Evelin back to hers when The-Man stood there."""

    def test_people_leave_zone_ids_and_descriptions(self):
        from lib.studio.artist.room_detail import _impersonal_zones, _name_words
        names = _name_words({'The-Man': {'type': 'Character'}, 'Evelin': {'type': 'Character', 'bible_key': 'evelin'},
                             'Evelin-Dress-Look': {'type': 'Character', 'character_ref': 'Evelin'},
                             'Cane': {'type': 'Object'}})
        self.assertEqual(names, {'man', 'evelin'})
        vocabulary = [
            {'id': 'evelyn-mirror-zone', 'kind': 'zone', 'description': 'In front of [full-length-mirror].'},
            {'id': 'man-behind-evelyn-zone', 'kind': 'zone', 'description': 'Behind evelyn-mirror-zone.'},
            {'id': 'fallen-green-dress-zone', 'kind': 'zone', 'description': 'Where the dress lies.'},
            {'id': 'mirror-zone', 'kind': 'zone', 'description': 'Taken.'},
            {'id': 'evelin-armchair', 'kind': 'object', 'description': 'Her chair.'},
            {'id': 'man-zone', 'kind': 'zone', 'description': 'Nothing left but "zone".'}]
        out = _impersonal_zones('Loft', vocabulary, names)
        self.assertEqual([p['id'] for p in out], ['evelyn-mirror-zone', 'behind-zone', 'fallen-green-dress-zone',
                                                  'mirror-zone', 'evelin-armchair', 'man-zone'])
        self.assertEqual(out[1]['description'], 'Behind evelyn-mirror-zone.')
        renamed = _impersonal_zones('Loft', vocabulary[:3], names)
        self.assertEqual(renamed[0]['id'], 'mirror-zone')
        self.assertEqual(renamed[1]['description'], 'Behind mirror-zone.')


class SeatRowTests(unittest.TestCase):
    """Lincor control room: one 'operator-chairs' entry for three chairs became one 3.2 m box, drawn as a bench."""

    def test_counted_chair_row_splits_into_seats(self):
        from lib.studio.artist.room_detail import _split_seat_rows
        vocabulary = [
            {'id': 'operator-chairs', 'kind': 'object',
             'description': 'Three heavy olive-drab padded vinyl swivel operator chairs, 1.6 m apart.'},
            {'id': 'aft-floor', 'kind': 'zone', 'description': 'Behind the operator-chairs.'},
            {'id': 'crew-sofa', 'kind': 'object', 'description': 'Two crewmen share this sofa.'},
            {'id': 'bar-stools', 'kind': 'object', 'description': 'A row of 0.6 m wide bar stools.'},  # no count
            {'id': 'pilot-seats', 'kind': 'object', 'description': 'Two pilot seats; three screens.'},
            {'id': 'pilot-seat-left', 'kind': 'object', 'description': 'Taken.'}]
        out = _split_seat_rows('Bridge', vocabulary)
        self.assertEqual([p['id'] for p in out],
                         ['operator-chair-left', 'operator-chair-center', 'operator-chair-right', 'aft-floor',
                          'crew-sofa', 'bar-stools', 'pilot-seats', 'pilot-seat-left'])
        self.assertTrue(out[0]['description'].startswith('The left-wall one of the 3 operator chairs'))
        self.assertEqual({p.get('row') for p in out[:3]}, {'operator-chairs'})
        self.assertEqual(out[3]['description'],
                         'Behind the operator-chair-left, operator-chair-center, operator-chair-right.')
        rest = vocabulary[2:]
        self.assertIs(_split_seat_rows('Bridge', rest), rest)


class CabinRowTests(unittest.TestCase):
    def test_cabin_rows_rule_reaches_both_vocabulary_prompts(self):
        """An airliner of 30 rows: the story's seats one by one, the other rows one block."""
        from lib.studio.artist import room_detail as rd
        for prompt in (rd._build_vocabulary_prompt('Boeing-777-Economy-Cabin', 'text', {}),
                       rd._build_vocabulary_critique_prompt('Boeing-777-Economy-Cabin', 'text', 'desc', [])):
            self.assertIn(rd.SEAT_ROWS_RULE, prompt)


def facade(fid, side, frontage):
    return {'id': fid, 'kind': 'object', 'side': side, 'frontage_m': frontage, 'height_m': 15,
            'description': f'{fid}: four storeys.'}


# Sevens' side street off Lexington: four buildings a side named, read as 4 m blocks with bare gaps between them
SHORT = {'length_m': 50, 'named_positions': [facade('left-tan-brick-facade', 'left', 10),
                                             facade('left-brownstone-facade', 'left', 10),
                                             facade('right-cafe-facade', 'right', 12)]}
FULL = {'length_m': 50, 'named_positions': [
    facade('left-tan-brick-facade', 'left', 15), facade('left-brownstone-facade', 'left', 15),
    facade('left-pharmacy-facade', 'left', 18), facade('right-cafe-facade', 'right', 12),
    facade('right-bar-facade', 'right', 20), facade('right-limestone-facade', 'right', 18),
    {'id': 'cafe-railing-spot', 'kind': 'zone', 'side': 'right', 'description': 'by the railing'}]}


class StreetTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Project()
        self.project.ref_dir = Path(tmp.name)
        self.project.max_workers = 1
        for name, extra in (('Side-Street-View-Primary', {}), ('Side-Street-View-Opposite', {}),
                            ('Bar-Roof-View-Primary', {}), ('Open-Sea-View-Primary', {'ground': False})):
            (self.project.ref_dir / f'{name.lower()}.json').write_text(json.dumps({
                'name': name, 'type': 'Outdoor', 'visual_desc': 'A side street, 50 m long.', **extra}))

    def test_facades_short_of_the_street_get_one_more_round_and_the_views_name_them(self):
        from lib.core.schemas import STREET_VOCABULARY_SCHEMA
        calls = []

        class LLM:
            def make_json(self, prompt, schema):
                calls.append((schema, prompt))
                if schema is STREET_VOCABULARY_SCHEMA:
                    return FULL if any('cover 20 of 50 m' in p for _, p in calls) else SHORT
                return {'enriched_visual_desc': ' '.join(f'`{p["id"]}`' for p in FULL['named_positions'])}

        self.assertEqual([], detail_room_refs('Story.', LLM(), self.project))
        vocab_prompts = [p for s, p in calls if s is STREET_VOCABULARY_SCHEMA]
        self.assertEqual(2, len(vocab_prompts))  # the street only: the rooftop and the open sea are no streets
        self.assertIn('FRONTAGE', vocab_prompts[0])
        self.assertIn("the left side's facades cover 20 of 50 m", vocab_prompts[1])
        self.assertIn("the right side's facades cover 12 of 50 m", vocab_prompts[1])
        view_prompts = [p for s, p in calls if s is ROOM_DETAIL_SCHEMA]
        self.assertEqual(2, len(view_prompts))
        self.assertIn('[right-bar-facade] (right, 20 m frontage, 15 m tall)', view_prompts[0])
        saved = json.loads((self.project.ref_dir / 'side-street-view-primary.json').read_text())
        self.assertTrue(saved['details_applied'])
        self.assertEqual([p['id'] for p in FULL['named_positions']], [p['id'] for p in saved['room_vocabulary']])

    def test_frontage_issues(self):
        from lib.studio.room_geometry import frontage_issues
        self.assertEqual([], frontage_issues(FULL['named_positions'], 50))
        self.assertIn("the left side's facades run 48 m along a 30 m place", ' '.join(
            frontage_issues(FULL['named_positions'], 30)))
        self.assertIn('give frontage_m and height_m for left-x-facade',
                      frontage_issues([{'id': 'left-x-facade', 'side': 'left', 'frontage_m': 50}], 50)[0])
        self.assertEqual([], frontage_issues([{'id': 'pier-lamp', 'side': 'left'}], 50))  # nothing built: no check

    def test_the_outdoor_anchors_place_the_vocabulary_and_room_plan_lists_what_they_left_out(self):
        from lib.studio.artist.room_anchors import _street_positions
        from lib.studio.room_plan import _unplaced
        block = _street_positions(FULL['named_positions'])
        self.assertIn('back to back', block)
        self.assertIn('[left-pharmacy-facade] (left, 18 m frontage, 15 m tall)', block)
        self.assertEqual('', _street_positions(None))
        anchors = {'objects': [{'id': p['id']} for p in FULL['named_positions'][:5]], 'zones': []}
        self.assertEqual(['named positions missing from objects and zones: right-limestone-facade, cafe-railing-spot'],
                         _unplaced(anchors, FULL['named_positions']))
