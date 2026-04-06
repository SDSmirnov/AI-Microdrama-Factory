"""The screenwriter's REFS block and scoping: each person, place and thing with its ref name, the names the text uses
and its story role, scoped to the chapter and the scene, so a model maps 'Рэйден', 'чайная' or 'катана' to their refs
instead of inventing names or taking another chapter's refs."""
import json
import unittest


from lib.studio.screenwriter import cast
from lib.studio.screenwriter.enforce import (
    _apply_placements, canonical_contract, canonical_focus, canonical_panel_refs, canonical_refs,
)
from lib.studio.screenwriter.episodes import canonical_people, episodes_brief, plan_anchors, scene_anchors


def entity(key, ref_name, etype, aliases, chapters, role=''):
    return {key: {'key': key, 'ref_name': ref_name, 'type': etype, 'role': role, 'aliases': aliases,
                  'chapters': chapters}}


BIBLE = {'chapters': [{'id': 's01e001', 'sha': 'abc'}, {'id': 's01e002', 'sha': 'def'}], 'entities': {
    **entity('toryumon-reyden', 'Toryumon-Reyden', 'Character', ['Рэйден', 'Торюмон Рэйден', 'молодой господин'],
             ['s01e001', 's01e002'], 'heir of the Toryumon house'),
    **entity('hideo', 'Hideo', 'Character', ['Хидео'], ['s01e002']),
    **entity('tea-house', 'Tea-House', 'Room', ['Чайная', 'чайный домик'], ['s01e001']),
    **entity('bank-hall', 'Bank-Hall', 'Room', ['Банк'], ['s01e002']),
    **entity('muramasa-sword', 'Muramasa-Sword', 'Object', ['катана', 'меч Мурамасы'], ['s01e001']),
}}


def refs():
    return {
        'Toryumon-Reyden': {'type': 'Character', 'bible_key': 'toryumon-reyden', 'logline_subject_info': 'the hero',
                            'variations': ['Toryumon-Reyden-Wounded'], 'behavioral_signature': 'goes quiet'},
        'Toryumon-Reyden-Wounded': {'type': 'Character', 'character_ref': 'Toryumon-Reyden', 'context': 'after the duel',
                                    'bible_key': 'toryumon-reyden'},
        'Hideo': {'type': 'Character', 'bible_key': 'hideo'},
        'Waiter': {'type': 'character', 'logline_subject_info': 'serves tea'},
        'Tea-House-View-To-Entrance': {'type': 'Room', 'bible_key': 'tea-house'},
        'Tea-House-View-From-Entrance': {'type': 'Room', 'bible_key': 'tea-house'},
        'Bank-Hall-View-From-Entrance': {'type': 'Room', 'bible_key': 'bank-hall'},
        'Muramasa-Sword': {'type': 'Object', 'bible_key': 'muramasa-sword'},
    }


def people(r):
    return {n for n, i in r.items() if cast.is_person(i)}


class RosterTests(unittest.TestCase):
    def setUp(self):
        self.refs = refs()
        cast.annotate(self.refs, BIBLE)

    def test_bible_gives_native_name_aliases_and_role(self):
        hero = self.refs['Toryumon-Reyden']
        self.assertEqual((hero['display_name'], hero['aliases'], hero['role']),
                         ('Торюмон Рэйден', ['Рэйден', 'молодой господин'], 'heir of the Toryumon house'))
        self.assertEqual(self.refs['Tea-House-View-To-Entrance']['display_name'], '')  # no alias spells Tea-House
        self.assertEqual(self.refs['Tea-House-View-To-Entrance']['aliases'], ['Чайная', 'чайный домик'])
        self.assertNotIn('display_name', self.refs['Waiter'])

    def test_entries_group_units_by_kind(self):
        got = cast.entries(self.refs, behaviour=True)
        hero = got['person'][0]
        self.assertEqual(hero['variations'], [{'ref_name': 'Toryumon-Reyden-Wounded', 'when': 'after the duel'}])
        self.assertEqual(hero['behaviour'], 'goes quiet')
        tea = next(p for p in got['place'] if p['place'] == 'Tea-House')
        self.assertNotIn('views', tea)  # code picks them
        self.assertEqual(got['thing'], [{'ref_name': 'Muramasa-Sword', 'aliases': ['катана', 'меч Мурамасы']}])

    def test_block_is_rules_plus_json(self):
        block = cast.block(self.refs)
        self.assertIn('never an invented name', block)
        self.assertEqual(set(json.loads(block[block.index('{'):])), {'person', 'place', 'thing'})
        self.assertEqual(cast.block({}), '')

    def test_text_names_resolve_to_refs(self):
        for name, ref in [('Рэйден', 'Toryumon-Reyden'), ('Toryumon Reyden', 'Toryumon-Reyden'),
                          ('Toryumon-Reyden-Wounded', 'Toryumon-Reyden-Wounded'),
                          ('чайная', 'Tea-House-View-From-Entrance'), ('катана', 'Muramasa-Sword')]:
            self.assertEqual(cast.resolve(name, self.refs), ref, name)
        self.assertIsNone(cast.resolve('Акира', self.refs))
        self.assertIsNone(cast.resolve('', self.refs))

    def test_mentions_follow_russian_inflection(self):
        for text in ('в чайной', 'Чайную', 'у Рэйдена', 'меча Мурамасы', 'Toryumon Reyden'):
            self.assertTrue(cast.named_in(text, self.refs), text)
        self.assertFalse(cast.named_in('Рэй пришёл в чай', self.refs))
        self.assertEqual(cast.person('Toryumon-Reyden-Wounded', self.refs), 'Toryumon-Reyden')
        self.assertIsNone(cast.person('катана', self.refs))
        self.assertEqual(cast.thing('меч Мурамасы', self.refs), 'Muramasa-Sword')

    def test_short_and_fleeting_vowel_names_inflect(self):
        for name, forms in {'Анна': 'Анны Анне Анну Анной', 'Мария': 'Марии Марию Марией', 'Даша': 'Дашу Дашей',
                            'Илья': 'Ильи Илью Ильёй', 'Павел': 'Павла Павлу Павлом', 'Лев': 'Льва Львом',
                            'Пётр': 'Петра Петру Петр'}.items():
            for form in [name, *forms.split()]:
                self.assertRegex(f'у {form}.', f'(?i){cast._mention(name)}')
        for name, other in [('Олег', 'Ольга'), ('Анна', 'Аннинский'), ('Хидео', 'Хидэки'), ('Лев', 'левый'),
                            ('Люба', 'любой'), ('Рая', 'в раю')]:
            self.assertNotRegex(other, f'(?i){cast._mention(name)}')


class CanonicalTests(unittest.TestCase):
    def setUp(self):
        self.refs = refs()
        cast.annotate(self.refs, BIBLE)

    def test_names_props_and_gaze_become_refs_extras_keep_theirs(self):
        p1a = {'panels': [{'panel_index': 1, 'state': {'actors': [
            {'name': 'Рэйден', 'visual_ref': 'Toryumon-Reyden-Wounded'},
            {'name': 'Waiter', 'visual_ref': '', 'gaze_target': 'на Рэйдена'},
            {'name': 'Прохожий', 'visual_ref': ''}],
            'props': [{'name': 'катана'}, {'name': 'чашка'}]}}]}
        st = canonical_refs(p1a, self.refs)['panels'][0]['state']
        self.assertEqual([a['name'] for a in st['actors']], ['Toryumon-Reyden', 'Waiter', 'Прохожий'])
        self.assertEqual(st['actors'][0]['visual_ref'], 'Toryumon-Reyden-Wounded')
        self.assertEqual(st['actors'][1]['gaze_target'], 'на Toryumon-Reyden')
        self.assertEqual([p['name'] for p in st['props']], ['Muramasa-Sword', 'чашка'])

    def test_contract_placements_and_panel_references(self):
        spec = {'entry_state': [{'character': 'Рэйден', 'visual_ref': 'молодой господин'}]}
        canonical_contract(spec, self.refs)
        self.assertEqual(spec['entry_state'][0], {'character': 'Toryumon-Reyden', 'visual_ref': 'Toryumon-Reyden'})
        p1a = {'panels': [{'panel_index': 1, 'state': {'actors': [{'name': 'Toryumon-Reyden'}]}}]}
        p1b = {'panels': [{'panel_index': 1, 'placements': [{'character': 'Рэйден', 'anchor': 'bar'}]}]}
        _apply_placements(p1a, p1b, self.refs)
        self.assertEqual(p1a['panels'][0]['state']['actors'][0]['placement']['anchor'], 'bar')
        merged = {'panels': [{'references': ['катана', 'Рэйден', 'чашка'], 'location_references': ['Чайная']}]}
        canonical_panel_refs(merged, self.refs)
        self.assertEqual(merged['panels'][0]['references'], ['Muramasa-Sword', 'Toryumon-Reyden', 'чашка'])
        self.assertEqual(merged['panels'][0]['location_references'], ['Tea-House-View-From-Entrance'])

    def test_every_in_frame_actor_is_referenced(self):
        merged = {'panels': [{'references': ['Hideo'], 'location_references': [], 'state': {'actors': [
            {'name': 'Toryumon-Reyden', 'visual_ref': 'Toryumon-Reyden-Wounded', 'in_frame': True},
            {'name': 'Hideo', 'visual_ref': 'Hideo', 'in_frame': True},
            {'name': 'Waiter', 'visual_ref': 'Waiter', 'in_frame': False},
            {'name': 'Прохожий', 'visual_ref': '', 'in_frame': True}]}}]}
        canonical_panel_refs(merged, self.refs)
        self.assertEqual(merged['panels'][0]['references'], ['Hideo', 'Toryumon-Reyden-Wounded'])

    def test_only_the_opening_look_of_an_in_frame_actor(self):
        def refs_for(look):
            merged = {'panels': [{'references': ['Toryumon-Reyden', 'Toryumon-Reyden-Wounded', 'Hideo'],
                                  'location_references': [], 'state': {'actors': [
                                      {'name': 'Toryumon-Reyden', 'visual_ref': look, 'in_frame': True}]}}]}
            canonical_panel_refs(merged, self.refs)
            return merged['panels'][0]['references']
        self.assertEqual(refs_for('Toryumon-Reyden'), ['Toryumon-Reyden', 'Hideo'])
        self.assertEqual(refs_for('Toryumon-Reyden-Wounded'), ['Toryumon-Reyden-Wounded', 'Hideo'])

    def test_focus_targets_become_refs(self):
        """Blocking finds a shot's subject by actor name: 'Невеста' framed whoever was listed first."""
        p1 = {'panels': [{'drama_requirements': {'focus_priority': {
            'primary_target': 'Рэйден', 'secondary_target': 'катана', 'focus_depth': 'Rack-focus'}}},
            {'drama_requirements': {'focus_priority': {'primary_target': 'grand staircase', 'secondary_target': None}}},
            {'drama_requirements': {}}]}
        canonical_focus(p1, self.refs)
        self.assertEqual(p1['panels'][0]['drama_requirements']['focus_priority'],
                         {'primary_target': 'Toryumon-Reyden', 'secondary_target': 'Muramasa-Sword',
                          'focus_depth': 'Rack-focus'})
        self.assertEqual(p1['panels'][1]['drama_requirements']['focus_priority'],
                         {'primary_target': 'grand staircase', 'secondary_target': None})

    def test_screenplay_people(self):
        sp = {'characters': ['Рэйден', 'Toryumon-Reyden', 'Прохожий'], 'episodes': [
            {'pov_character': 'молодой господин', 'scenes': [{'entry_state': [{'character': 'Хидео'}]}]}]}
        canonical_people(sp, self.refs)
        self.assertEqual(sp['characters'], ['Toryumon-Reyden', 'Прохожий'])
        self.assertEqual(sp['episodes'][0]['pov_character'], 'Toryumon-Reyden')
        self.assertEqual(sp['episodes'][0]['scenes'][0]['entry_state'][0]['character'], 'Hideo')
        self.assertIsNone(canonical_people(None, self.refs))


class ScopeTests(unittest.TestCase):
    def setUp(self):
        self.refs = refs()

    def test_chapter_of(self):
        self.assertEqual(cast.chapter_of(BIBLE, 's01e002'), 's01e002')
        self.assertEqual(cast.chapter_of(BIBLE, 'other', 'abc'), 's01e001')
        self.assertIsNone(cast.chapter_of(BIBLE, 'other', 'zzz'))
        self.assertIsNone(cast.chapter_of(None, 's01e001'))

    def test_chapter_scope_covers_every_kind(self):
        cast.annotate(self.refs, BIBLE, 's01e001')
        self.assertEqual(set(cast.visible(self.refs)), set(self.refs) - {'Hideo', 'Bank-Hall-View-From-Entrance'})
        got = cast.entries(self.refs)
        self.assertEqual([p['place'] for p in got['place']], ['Tea-House'])
        self.assertEqual({p['ref_name'] for p in got['person']}, {'Toryumon-Reyden', 'Waiter'})  # Waiter: no bible

    def test_scene_scope_per_kind_with_chapter_fallback(self):
        cast.annotate(self.refs, BIBLE, 's01e001')
        spec = {'location': '', 'scene_instructions': 'Рэйдена встречают в чайной.'}
        got = cast.scoped(self.refs, spec)
        self.assertEqual(people(got), {'Toryumon-Reyden'})
        self.assertEqual({n for n in got if 'Tea-House' in n}, {'Tea-House-View-From-Entrance', 'Tea-House-View-To-Entrance'})
        self.assertIn('Toryumon-Reyden-Wounded', got)
        self.assertIn('Muramasa-Sword', got)  # no thing named: the chapter's things
        self.assertNotIn('Bank-Hall-View-From-Entrance', got)

    def test_scene_outranks_chapter(self):
        cast.annotate(self.refs, BIBLE, 's01e001')
        spec = {'scene_instructions': 'Хидео ждёт в банке.', 'entry_state': [{'character': 'Waiter'}]}
        got = cast.scoped(self.refs, spec)
        self.assertEqual(people(got), {'Hideo', 'Waiter'})
        self.assertEqual({p['place'] for p in cast.entries(got)['place']}, {'Bank-Hall'})

    def test_previous_exit_carries_people_and_props(self):
        prev = {'state': {'actors': [{'name': 'Toryumon-Reyden'}], 'props': [{'name': 'Muramasa-Sword'}]}}
        got = cast.scoped(self.refs, {'scene_instructions': 'Тишина.', 'entry_state': [{'character': 'Hideo'}]}, prev)
        self.assertEqual(people(got), {'Hideo', 'Toryumon-Reyden'})
        self.assertIn('Muramasa-Sword', got)

    def test_with_used_adds_refs_pass_1a_put_on_actors(self):
        scene = {'Waiter': self.refs['Waiter']}
        p1a = {'panels': [{'state': {'actors': [{'visual_ref': 'Toryumon-Reyden-Wounded'}, {'visual_ref': ''}]}}]}
        self.assertEqual(set(cast.with_used(scene, self.refs, p1a)),
                         {'Waiter', 'Toryumon-Reyden-Wounded', 'Toryumon-Reyden'})


class BaselineTests(unittest.TestCase):
    def test_place_loses_its_empty_plate(self):  # Amontillado: 'the street stands deserted' emptied the carnival
        street = {'type': 'Outdoor', 'visual_desc': 'Carnival street at dusk. EMPTY LOCATION — no people, no animals; '
                                                    'the street stands deserted. LIGHT: lanterns lit.'}
        self.assertEqual(cast.baseline(street), 'Carnival street at dusk. LIGHT: lanterns lit.')
        self.assertEqual(cast.baseline({'type': 'Room', 'visual_desc': 'Stone vault. Empty room, no people, '
                                                                        'architectural photography.'}), 'Stone vault.')

    def test_person_keeps_its_text(self):
        man = {'type': 'Character', 'visual_desc': 'A man in motley. Empty background, no people behind him.'}
        self.assertEqual(cast.baseline(man), man['visual_desc'])

    def test_the_screenwriter_gets_the_short_look_not_the_image_prompt(self):  # Dahl: 58k of a 135k plan prompt
        desk = {'type': 'Object', 'visual_desc': 'Photorealistic 8K object reference, BLANK BACKGROUND, strong wind.',
                'video_visual_desc': 'Plain hotel writing desk, dry wood.', 'logline_subject_info': 'the desk'}
        self.assertEqual(cast.look(desk), 'Plain hotel writing desk, dry wood.')
        block = cast.block({'Writing-Desk': desk})
        self.assertIn('"look": "Plain hotel writing desk, dry wood."', block)
        self.assertNotIn('Photorealistic', block)

    def test_the_plan_lists_each_ref_once_with_its_look(self):
        refs = {'Hall-View-From-Entrance': {'type': 'Room', 'visual_desc': 'Render prompt of the hall.',
                                            'video_visual_desc': 'A long hall.'},
                'Hall-View-To-Entrance': {'type': 'Room', 'visual_desc': 'Render prompt of the door wall.'},
                'Ann': {'type': 'Character', 'visual_desc': 'Render prompt of Ann.', 'video_visual_desc': 'Tall woman.'}}
        brief, _ = episodes_brief({}, {'format': {}}, refs)
        self.assertNotIn('Render prompt', brief)
        self.assertEqual(brief.count('Tall woman.'), 1)
        self.assertIn('A long hall.', brief)

    def test_an_alias_never_rewrites_a_part_of_another_name(self):
        """Prize-v2: the alias 'man' made every gaze at Portly-Man one at Portly-Bathroom-Window-Man."""
        refs = {'Portly-Man': {'type': 'Character', 'name': 'Portly-Man'},
                'Bathroom-Window-Man': {'type': 'Character', 'name': 'Bathroom-Window-Man', 'aliases': ['man', 'Тень']}}
        for text, named in (('Portly-Man', 'Portly-Man'), ('Man-In-Black nods', 'Man-In-Black nods'),
                            ('the man at the sill', 'the Bathroom-Window-Man at the sill'),
                            ('смотрит на Тень-сан', 'смотрит на Bathroom-Window-Man-сан')):
            self.assertEqual(cast.name_people(text, refs), named)

    def test_the_plan_names_anchors_the_scene_passes_place_on(self):
        anchors = {'axes': 'X = width …', 'room_m': [6, 5], 'objects': [
            {'id': 'desk', 'label': 'Desk', 'x': 0.8, 'y': 0.5, 'notes': 'by the right wall'}],
            'zones': [{'id': 'centre-zone', 'label': 'Centre', 'x': 0.5, 'visual_disposition_hint': 'long text'}]}
        self.assertEqual(plan_anchors({'Hall-View-From-Entrance': anchors}), {'Hall-View-From-Entrance': {
            'size_m': [6, 5], 'objects': [{'id': 'desk', 'label': 'Desk', 'notes': 'by the right wall'}],
            'zones': [{'id': 'centre-zone', 'label': 'Centre'}]}})

    def test_the_scene_passes_read_a_custom_shape_as_its_description(self):
        """Sevens arena: mesh operations were 60% of the anchors in Pass 1A, 1B and 2."""
        stands = {'id': 'stands', 'x': 0.5, 'shape_key': 'ab12', 'custom_shape': {
            'shape': 'ring of ten tiers', 'dims_m': [65, 85, 5], 'operations': [{'type': 'frame', 'w': 65}]}}
        anchors = {'room_m': [65, 85], 'objects': [stands, {'id': 'gate', 'x': 0.1}], 'zones': [{'id': 'sand'}]}
        self.assertEqual(scene_anchors({'Arena-View-Primary': anchors}), {'Arena-View-Primary': {
            'room_m': [65, 85], 'objects': [{'id': 'stands', 'x': 0.5, 'shape': 'ring of ten tiers'}, {'id': 'gate', 'x': 0.1}],
            'zones': [{'id': 'sand'}]}})
        self.assertIn('custom_shape', stands)

    def test_pass2_keeps_the_full_description(self):
        hall = {'type': 'Room', 'visual_desc': 'Full hall description.', 'video_visual_desc': 'A long hall.'}
        self.assertEqual(cast.baseline(hall), 'Full hall description.')
        self.assertEqual(cast.look(hall), 'A long hall.')


