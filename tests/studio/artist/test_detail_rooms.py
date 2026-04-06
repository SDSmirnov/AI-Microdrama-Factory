"""detail-rooms: draft → self-critique for both the vocabulary and every view."""
import json
import tempfile
import threading
import unittest
from pathlib import Path


from lib.core.project import Project
from lib.core.schemas import (
    ROOM_DETAIL_CRITIQUE_SCHEMA, ROOM_DETAIL_SCHEMA,
    ROOM_VOCABULARY_CRITIQUE_SCHEMA, ROOM_VOCABULARY_SCHEMA,
)
from lib.studio.geometry.views.view_catalog import _ROOM_VIEWS
from lib.studio.artist.room_detail import _build_street_vocabulary_prompt, detail_room_refs
from lib.studio.geometry.rooms.street_rules import (
    OPEN_GROUND, STREET_FRONTAGE, frontage_issues, open_ground, open_ground_issues, place_said, street_ground_issues,
)
from lib.studio.geometry.rooms.view_rules import BEHIND_CAMERA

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
        from lib.studio.geometry.rooms.furnishing_rules import dressing_issues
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
    {'id': 'cafe-railing-spot', 'kind': 'zone', 'side': 'right', 'description': 'by the railing'},
    {'id': 'left-sidewalk', 'kind': 'object', 'side': 'left', 'width_m': 4, 'height_m': 0.15,
     'description': 'Paved sidewalk along the left facades.'},
    {'id': 'left-curb', 'kind': 'object', 'side': 'left', 'width_m': 0.3, 'height_m': 0.15,
     'description': 'Granite curb between the left sidewalk and the roadway.'},
    {'id': 'roadway', 'kind': 'object', 'side': 'middle', 'width_m': 10, 'height_m': 0.05,
     'description': 'Cobblestone roadway, full width of the carriageway.'},
    {'id': 'right-curb', 'kind': 'object', 'side': 'right', 'width_m': 0.3, 'height_m': 0.15,
     'description': 'Granite curb between the right sidewalk and the roadway.'},
    {'id': 'right-sidewalk', 'kind': 'object', 'side': 'right', 'width_m': 4, 'height_m': 0.15,
     'description': 'Paved sidewalk along the right facades.'}]}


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
        self.assertIn('STREET GROUND', vocab_prompts[0])
        self.assertIn('id crossroad', vocab_prompts[0])
        self.assertIn("the left side's facades cover 20 of 50 m", vocab_prompts[1])
        self.assertIn("the right side's facades cover 12 of 50 m", vocab_prompts[1])
        view_prompts = [p for s, p in calls if s is ROOM_DETAIL_SCHEMA]
        self.assertEqual(2, len(view_prompts))
        self.assertIn('[right-bar-facade] (right, 20 m frontage, 15 m tall)', view_prompts[0])
        self.assertIn('[roadway] (middle, 10 m wide, 0.05 m tall)', view_prompts[0])
        saved = json.loads((self.project.ref_dir / 'side-street-view-primary.json').read_text())
        self.assertTrue(saved['details_applied'])
        self.assertEqual([p['id'] for p in FULL['named_positions']], [p['id'] for p in saved['room_vocabulary']])

    def test_frontage_issues(self):
        from lib.studio.geometry.rooms.street_rules import frontage_issues
        self.assertEqual([], frontage_issues(FULL['named_positions'], 50))
        self.assertIn("the left side's facades run 48 m along a 30 m place", ' '.join(
            frontage_issues(FULL['named_positions'], 30)))
        self.assertIn('give frontage_m and height_m for left-x-facade',
                      frontage_issues([{'id': 'left-x-facade', 'side': 'left', 'frontage_m': 50}], 50)[0])
        self.assertEqual([], frontage_issues([{'id': 'pier-lamp', 'side': 'left'}], 50))  # nothing built: no check
        crossing = {'id': 'crossroad', 'side': 'middle', 'frontage_m': 12, 'height_m': 0.05}
        self.assertEqual([], frontage_issues([*FULL['named_positions'], crossing], 62))  # facades stop at the crossroad
        self.assertTrue(frontage_issues([*FULL['named_positions'], crossing], 50))
        self.assertIn('for crossroad', frontage_issues([*FULL['named_positions'], {**crossing, 'frontage_m': 0}], 50)[0])

    def test_street_ground_issues(self):
        from lib.studio.geometry.rooms.street_rules import street_ground_issues
        vocab = FULL['named_positions']
        self.assertEqual([], street_ground_issues(vocab, 'Side-Street'))
        without_roadway = [p for p in vocab if p['id'] != 'roadway']
        self.assertIn('no roadway', ' '.join(street_ground_issues(without_roadway, 'Side-Street')))
        without_sidewalk = [p for p in vocab if p['id'] != 'left-sidewalk']
        self.assertIn('left side has no sidewalk: add object entry id left-sidewalk',
                      ' '.join(street_ground_issues(without_sidewalk, 'Side-Street')))
        without_curb = [p for p in vocab if p['id'] != 'right-curb']
        self.assertIn('right side has no curb: add object entry id right-curb',
                      ' '.join(street_ground_issues(without_curb, 'Side-Street')))
        unsized = [{**p, **({'width_m': 0} if p['id'] == 'roadway' else
                            {'height_m': None} if p['id'] == 'left-curb' else {})} for p in vocab]
        self.assertIn('give width_m and height_m for left-curb, roadway',
                      ' '.join(street_ground_issues(unsized, 'Side-Street')))
        wide = [{'id': 'street-ground', 'kind': 'room-wide',
                 'description': 'The ground, the roadway, the light and the era.'}]
        issues = ' '.join(street_ground_issues(wide, 'Side-Street'))
        self.assertIn('room-wide entry [street-ground] is the ground', issues)
        # a non-street venue has no street ground to mark, though its stands are planned as facades
        arena = [{'id': 'sand-arena-floor', 'kind': 'object', 'description': 'sand'},
                 {'id': 'left-stands-facade', 'kind': 'object', 'description': '12 tiered rows of seats'},
                 {'id': 'arena', 'kind': 'room-wide', 'description': 'the ground and the light'}]
        self.assertEqual([], street_ground_issues(arena, 'Gladiatorials-Arena'))
        self.assertEqual([], street_ground_issues([{'id': 'park-lawn', 'kind': 'object'}], 'Park'))
        self.assertEqual([], street_ground_issues([{'id': 'park-path', 'kind': 'object'}], 'Park'))

    def test_an_unpaved_street_has_no_curb_and_a_sidewalk_only_where_listed(self):
        road = {'id': 'roadway', 'kind': 'object', 'side': 'middle', 'width_m': 9, 'height_m': 0.05}
        saloon = {'id': 'saloon-facade', 'kind': 'object', 'side': 'left', 'description': 'plank front', 'frontage_m': 9, 'height_m': 6}
        walk = {'id': 'left-boardwalk', 'kind': 'object', 'side': 'left', 'width_m': 2, 'height_m': 0.3}
        mud = {**road, 'description': 'rutted mud, unpaved'}
        for vocab in ([mud], [mud, saloon], [mud, saloon, walk]):
            self.assertEqual([], street_ground_issues(vocab, 'Main-Street'))
        self.assertIn('give width_m', street_ground_issues([mud, {**walk, 'width_m': 0}], 'Main-Street')[0])
        for paved in ('mud over asphalt', 'blacktop with gravel shoulders', 'earth-toned brick'):
            [curb] = street_ground_issues([{**road, 'description': paved}, saloon, walk], 'Main-Street')
            self.assertIn('no curb', curb)
            self.assertIn("say 'unpaved'", curb)

    def test_roadway_variants_classify_as_patch(self):
        from lib.studio.geometry.rooms.room_models import classify_object
        for name in ('roadway', 'central-cobblestone-roadway', 'asphalt-road', 'tarmac-carriageway', 'cobbled-street',
                     'macadam-surface'):
            self.assertEqual('patch', classify_object({'id': name}), name)
        self.assertEqual('sidewalk', classify_object({'id': 'left-sidewalk'}))
        self.assertEqual('curb', classify_object({'id': 'right-curb'}))

    def test_the_outdoor_anchors_place_the_vocabulary_and_room_plan_lists_what_they_left_out(self):
        from lib.studio.artist.room_anchors import _street_positions
        from lib.studio.geometry.rooms.room_plan import _unplaced
        block = _street_positions(FULL['named_positions'])
        self.assertIn('back to back', block)
        self.assertIn('[left-pharmacy-facade] (left, 18 m frontage, 15 m tall)', block)
        self.assertIn('[roadway] (middle, 10 m wide, 0.05 m tall)', block)
        self.assertIn('y = 0.5, depth_y = 1.0, width_x = width_m / room_m width', block)
        self.assertIn('edge to edge across the street', block)
        self.assertIn('roadway is centred at x = 0.5', block)
        self.assertEqual('', _street_positions(None))
        anchors = {'objects': [{'id': p['id']} for p in FULL['named_positions'][:5]], 'zones': []}
        self.assertEqual(['named positions missing from objects and zones: right-limestone-facade, cafe-railing-spot, '
                          'left-sidewalk, left-curb, roadway, right-curb, right-sidewalk'],
                         _unplaced(anchors, FULL['named_positions']))


class OpenGroundTests(unittest.TestCase):
    HOUSES = [facade('left-house-facade', 'left', 12), facade('right-shed-facade', 'right', 6)]

    def test_a_wood_is_not_built_up_like_a_street(self):
        self.assertTrue(frontage_issues(self.HOUSES, 96, 'Side-Street'))
        self.assertEqual([], frontage_issues(self.HOUSES, 96, 'Birch-And-Pine-Woods'))
        self.assertIn('give frontage_m', frontage_issues([{'id': 'hut-facade', 'side': 'left'}], 96, 'Dark-Forest')[0])

    def test_open_ground_by_name(self):
        for name in ('Birch-And-Pine-Woods', 'Graveyard', 'Tree-House', 'Washed-Out-Ravine'):
            self.assertTrue(open_ground(name), name)
        for name in ('Side-Street', 'Wood-Street', 'Park-Avenue', 'Church-Steps', 'Split-Level-House', ''):
            self.assertFalse(open_ground(name), name)

    def test_a_name_that_says_neither_is_read_with_its_cards_location_type(self):
        """Prize-v2: a footpath past two houses in a wood got a roadway, curbs and sidewalks."""
        path = 'LOCATION TYPE: short country footpath stretch through birch and pine edge, ~50 m long. STATION: on the road.'
        street = 'LOCATION TYPE: two-lane city street with shopfronts, ~40 m stretch.'
        self.assertTrue(open_ground(place_said('Split-Level-House', path)))
        self.assertFalse(open_ground(place_said('Side-Street', path)))
        self.assertFalse(open_ground(place_said('Split-Level-House', street)))
        self.assertEqual(place_said('Split-Level-House', 'A wood.'), 'Split-Level-House')
        self.assertTrue(street_ground_issues(self.HOUSES, 'Split-Level-House'))
        self.assertEqual(street_ground_issues(self.HOUSES, place_said('Split-Level-House', path)), [])
        self.assertIn(OPEN_GROUND, _build_street_vocabulary_prompt('Split-Level-House', 'text', path))

    def test_its_prompt_and_check_have_no_street(self):
        wood, street = (_build_street_vocabulary_prompt(n, 'text', 'look') for n in ('Graveyard', 'Side-Street'))
        self.assertIn(OPEN_GROUND, wood)
        self.assertNotIn(STREET_FRONTAGE, wood)
        self.assertIn(STREET_FRONTAGE, street)
        self.assertNotIn(OPEN_GROUND, street)
        paved = [{'id': 'left-sidewalk', 'kind': 'object'}, {'id': 'gravel-walkway', 'kind': 'object'}]
        self.assertIn('left-sidewalk: this place is no street', open_ground_issues(paved, 'Graveyard')[0])
        self.assertEqual([], open_ground_issues(paved, 'Side-Street'))
