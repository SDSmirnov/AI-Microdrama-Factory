"""Bible casting: ref plan for vehicles and cast entries."""
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from lib.core.project import Project
from lib.core.schemas import (
    BIBLE_CHUNK_SCHEMA, BIBLE_COMPLEX_SCHEMA, BIBLE_ENRICH_BATCH_SCHEMA, BIBLE_ENRICH_SCHEMA, BIBLE_GANG_SCHEMA, BIBLE_GLEAN_SCHEMA, BIBLE_RESOLVE_SCHEMA,
    BIBLE_SETUP_BATCH_SCHEMA, BIBLE_TIMELINE_SCHEMA, CHARACTER_SCHEMA, ROOM_DETAIL_SCHEMA, ROOM_VOCABULARY_CRITIQUE_SCHEMA, ROOM_VOCABULARY_SCHEMA,
)
from lib.studio.geometry.views.view_catalog import _ROOM_VIEWS
from lib.studio.bible.archivist import build_bible
from lib.studio.bible.bible_query import chapter_window


CH = {
    's01e001': 'Иван Петрович вошёл в свой кабинет и надел пальто.',
    's01e002': 'Через неделю Петрович сел в коричневую машину, того же цвета, что его пальто и ботинки.',
    's01e003': 'Он вспомнил детство. Он достал револьвер из сейфа, встроенного в стену кабинета.',
}


def ent(ref_name, etype, names, *facts):
    return {'ref_name': ref_name, 'names': names, 'type': etype, 'role': ref_name,
            'facts': [{'kind': k, 'fact': f, 'quote': q, 'explicit': True} for k, f, q in facts]}


def t(label):
    return {'cues': [], 'label': label, 'season': 'autumn', 'month': '', 'time_of_day': '', 'weather': 'rain',
            'detour': 'none', 'setting': ''}


FIRST_READ = {
    's01e001#001': {'time': t('start'), 'entities': [
        ent('Ivan-Petrov', 'Character', ['Иван Петрович'], ('wardrobe', 'wears a coat', 'надел пальто')),
        ent('Detective-Office', 'Room', ['кабинет'], ('layout', 'his own office', 'свой кабинет'))]},
    's01e002#001': {'time': t('a week later'), 'entities': [
        ent('Petrovich', 'Character', ['Петрович'],
            ('wardrobe', 'brown coat and brown shoes', 'того же цвета, что его пальто и ботинки')),
        ent('Petrovich-Car', 'Vehicle', ['машина'], ('appearance', 'brown paint', 'коричневую машину'))]},
    's01e003#001': {'time': t('same week'), 'entities': [
        ent('Ivan-Petrov', 'Character', ['Он'], ('carried', 'revolver', 'достал револьвер'))]},
}


GLEAN = {  # the first read of chapter 3 missed the safe; the re-read finds it (and a bogus quote)
    's01e003#001': [{'entities': [ent('Detective-Office', 'Room', ['кабинет'],
                                      ('fixture', 'steel safe built into the wall', 'сейфа, встроенного в стену'),
                                      ('prop', 'green desk lamp', 'зелёная лампа'))]}],
}


SETUP_READ = {'time': t(''), 'entities': [  # the logic step's appendix: sizes the novel never gives
    ent('Detective-Office', 'Room', ['Кабинет'], ('layout', 'room 4 x 5 x 3 m', 'Кабинет: 4 × 5 × 3 м'))]}


TIMELINE = {'periods': [
    {'id': 'T01', 'order': 1, 'label': 'Week 1', 'season': 'autumn', 'month': '', 'weather': '', 'detour': 'none',
     'setting': ''},
    {'id': 'T02', 'order': 2, 'label': 'Week 2', 'season': 'autumn', 'month': '', 'weather': 'rain',
     'detour': 'none', 'setting': ''},
]}


ASSIGN = {'s01e001#001': 'T01', 's01e002#001': 'T02', 's01e003#001': 'T09'}  # T09 unknown → inherits T02


def enrich_for(name, prompt):
    ids = {f: r for r, f in re.findall(r'^  (\S+/\d+) \| \S+ \| \w+ \| \w+ \| (.*?) \|', prompt, re.M)}
    if name == 'Detective-Office':
        return {'visual_desc': 'Small office.', 'conflicts': [], 'variants': [], 'features': [
            {'id': 'Wall Safe', 'description': 'steel safe in the left wall', 'applies_from': 'T01', 'until': '',
             'source': 'stated', 'reason': '', 'refs': [ids.get('steel safe built into the wall', 'r0'), 'r999']}]}
    if name == 'Ivan-Petrov':
        return {'visual_desc': 'Detective.', 'conflicts': [{'description': 'x', 'refs': ['r999']}], 'features': [],
                'variants': [{'label': 'Brown Coat', 'variance': 'brown coat', 'context': 'outdoors',
                              'description': 'Detective in a brown coat and brown shoes.',
                              'time_context': {'from': 'T02', 'to': 'T77'}, 'refs': list(ids.values())}]}
    return {'visual_desc': name, 'features': [], 'variants': [], 'conflicts': []}


class FakeLLM:
    def __init__(self, fail_enrich=False, complexes=()):
        self.calls, self.fail_enrich, self.glean_round = [], fail_enrich, {}
        self.complexes = list(complexes)

    def make_json(self, prompt, schema):
        self.calls.append((schema, prompt))
        if schema is BIBLE_CHUNK_SCHEMA:
            cid = re.search(r'<FRAGMENT id="([^"]+)"', prompt)[1]
            return json.loads(json.dumps(FIRST_READ[cid] if '@setup' not in cid else SETUP_READ))
        if schema is BIBLE_SETUP_BATCH_SCHEMA:
            return {'notes': [{'id': cid, 'entities': json.loads(json.dumps(SETUP_READ['entities']))}
                              for cid in re.findall(r'<FRAGMENT id="([^"]+)"', prompt)]}
        if schema is BIBLE_GLEAN_SCHEMA:
            cid = re.search(r'<FRAGMENT id="([^"]+)"', prompt)[1]
            i = self.glean_round[cid] = self.glean_round.get(cid, -1) + 1
            rounds = GLEAN.get(cid, [])
            return json.loads(json.dumps(rounds[i])) if i < len(rounds) else {'entities': []}
        if schema is BIBLE_TIMELINE_SCHEMA:
            ids = re.findall(r'^  (s\d+e\d+#\d+) \|', prompt, re.M)
            return {**TIMELINE, 'chunks': [{'chunk': c, 'period': ASSIGN[c]} for c in ids]}
        if schema is BIBLE_RESOLVE_SCHEMA:
            return {'merges': [{'ref_name': 'Ivan-Petrov', 'keys': ['ivan-petrov', 'petrovich', 'ghost']}]}
        if schema is BIBLE_ENRICH_SCHEMA:
            if self.fail_enrich:
                return None
            return enrich_for(re.search(r'references? (?:for|of) (\S+) \(', prompt)[1], prompt)
        if schema is BIBLE_ENRICH_BATCH_SCHEMA:
            if self.fail_enrich:
                return None
            return {'entities': [{'key': m[1], **enrich_for(m[2], b)} for b in self.blocks(prompt)
                                 if (m := re.match(r'ENTITY (\S+): (\S+) \(', b))]}
        if schema is BIBLE_GANG_SCHEMA:
            return {'gangs': []}
        if schema is BIBLE_COMPLEX_SCHEMA:
            return {'complexes': json.loads(json.dumps(self.complexes)), 'duplicates': []}
        if schema is ROOM_VOCABULARY_SCHEMA:
            return {'named_positions': [{'id': 'desk', 'description': 'desk'}]}
        if schema is ROOM_VOCABULARY_CRITIQUE_SCHEMA:
            return None
        if schema is ROOM_DETAIL_SCHEMA:
            return {'enriched_visual_desc': ''}
        raise AssertionError(schema)

    def count(self, schema):
        return sum(s is schema for s, _ in self.calls)

    @staticmethod
    def blocks(prompt):
        return re.findall(r'^ENTITY .*?(?=^ENTITY |^SOURCE EXCERPTS)', prompt, re.M | re.S)

    def enrich_prompts(self):
        """Every description prompt, single or batched."""
        return [p for s, p in self.calls if s in (BIBLE_ENRICH_SCHEMA, BIBLE_ENRICH_BATCH_SCHEMA)]


def write_chapters(root: Path) -> list[Path]:
    paths = []
    for cid, text in CH.items():
        (root / f'{cid}.txt').write_text(text, encoding='utf-8')
        paths.append(root / f'{cid}.txt')
    return paths


def returned_names(prompt):
    block = prompt.split('## RETURN EXACTLY THESE ENTRIES')[1].split('RULES')[0]
    return re.findall(r'^- (\S+) — ', block, re.M)


class CastLLM:
    """Writes an entry for every requested name, except names in `skip_once` on their first request;
    adds one entry nobody asked for."""

    def __init__(self, skip_once=()):
        self.prompts, self.skip = [], set(skip_once)

    def make_json(self, prompt, schema):
        assert schema is CHARACTER_SCHEMA
        self.prompts.append(prompt)
        out = []
        for name in returned_names(prompt):
            if name in self.skip:
                self.skip.discard(name)
                continue
            out.append({'name': name, 'type': 'Whatever', 'visual_desc': f'desc of {name}',
                        'video_visual_desc': 'v', 'logline_subject_info': '', 'style_reference': 'ignored'})
        return out + [{'name': 'Bogus-Extra', 'visual_desc': 'x'}]


class VehicleViewTests(unittest.TestCase):
    def test_a_vehicle_with_rooms_of_its_own_gets_only_its_exterior(self):
        # Lincor: Pirrus-Odin had a car-cabin interior beside its Control-Room, and EP2 seated the crew as in a car
        from lib.studio.casting.bible_casting import plan
        entities = {k: {'key': k, 'ref_name': name, 'type': t} for k, name, t in (
            ('ship', 'Pirrus-Odin', 'Vehicle'), ('bridge', 'Pirrus-Odin-Control-Room', 'Room'),
            ('taxi', 'Yellow-Taxi', 'Vehicle'), ('rank', 'Yellow-Taxi-Rank', 'Outdoor'))}
        bible = {'entities': entities}
        self.assertEqual([s.name for s in plan(bible, entities['ship'], None)], ['Pirrus-Odin-Exterior'])
        self.assertEqual(len(plan(bible, entities['taxi'], None)), 3)  # a taxi rank outside is no room inside

    def test_open_space_people_fly_through_is_an_outdoor_place(self):
        """Lincor S01E02 had no place for the suited flight to the battleship ('the sky' is no entity), so the
        screenplay set it in the ship's nozzle."""
        from lib.studio.bible.extraction import _RULES
        self.assertIn('Battleship-Approach-Space', _RULES)
        self.assertIn('the sky or weather as a backdrop', _RULES)

    def test_vehicle_compartments_are_rooms_cast_as_sections(self):
        """An airliner: the bible names its cockpit and cabin as Rooms under its name; casting gives the plane its
        Exterior only and sizes each compartment as the section where the action is, not the whole hull."""
        from lib.studio.bible.extraction import _RULES
        from lib.studio.casting.bible_casting import entry_prompt, plan, vehicle_interior
        self.assertIn('Boeing-777-Business-Cabin', _RULES)
        plane = {'key': 'plane', 'ref_name': 'Boeing-777', 'type': 'Vehicle', 'role': 'airliner',
                 'visual_desc': 'a wide-body passenger airliner'}
        cabin = {'key': 'cabin', 'ref_name': 'Boeing-777-Business-Cabin', 'type': 'Room', 'role': 'business class'}
        office = {'key': 'office', 'ref_name': 'Boeing-Office', 'type': 'Room', 'role': 'an office'}
        bible = {'entities': {e['key']: {**e, 'chapters': []} for e in (plane, cabin, office)}}
        plane, cabin, office = (bible['entities'][k] for k in ('plane', 'cabin', 'office'))
        self.assertEqual([s.name for s in plan(bible, plane, None)], ['Boeing-777-Exterior'])
        self.assertEqual(len(plan(bible, cabin, None)), len(_ROOM_VIEWS))
        self.assertEqual([vehicle_interior(bible, e) for e in (plane, cabin, office)], [True, True, False])
        with mock.patch('lib.studio.casting.bible_casting.entity_block', return_value=''):
            self.assertIn('not the whole hull', entry_prompt(bible, cabin, plan(bible, cabin, None), {}, []))
            self.assertNotIn('not the whole hull', entry_prompt(bible, office, plan(bible, office, None), {}, []))

    def test_a_walk_in_vehicle_is_its_exterior_and_a_room(self):
        # Doppelganger: a commuter train carriage got car-cabin views, and its passengers were seated as in a sedan
        from lib.studio.casting.bible_casting import _forced, _slot_line, plan
        from lib.studio.screenwriter.cast import units
        train = {'key': 'train', 'ref_name': 'Suburban-Train', 'type': 'Vehicle', 'role': 'commuter train',
                 'visual_desc': 'A suburban electric train with a passenger compartment of bench seats.'}
        bus = {'key': 'bus', 'ref_name': 'Night-Run', 'type': 'Vehicle', 'visual_desc': 'a battered city bus'}
        car = {'key': 'car', 'ref_name': 'Black-Volga', 'type': 'Vehicle', 'visual_desc': 'a black sedan by a bus stop'}
        bible = {'entities': {e['key']: e for e in (train, bus, car)}}
        slots = plan(bible, train, None)
        self.assertEqual([s.name for s in slots], ['Suburban-Train-Exterior', *(f'Suburban-Train-{v}' for v, _ in _ROOM_VIEWS)])
        self.assertEqual([s.type for s in slots], ['Vehicle', *['Room'] * len(_ROOM_VIEWS)])
        self.assertEqual(len(plan(bible, bus, None)), 1 + len(_ROOM_VIEWS))
        self.assertEqual([s.view for s in plan(bible, car, None)],
                         ['Exterior', 'Interior-From-Entrance', 'Interior-To-Entrance'])
        refs = {s.name: _forced(train, s, slots, {}, {}, 'h', {}) for s in slots}
        self.assertEqual(refs['Suburban-Train-View-To-Entrance']['type'], 'Room')
        self.assertEqual(refs['Suburban-Train-View-To-Entrance']['style_reference'], 'Suburban-Train-View-From-Entrance')
        self.assertEqual(refs['Suburban-Train-View-From-Entrance']['style_reference'], '')
        self.assertEqual(refs['Suburban-Train-Exterior']['style_reference'], '')
        self.assertIn('passenger cabin as a room', _slot_line(train, slots[1]))
        self.assertNotIn('passenger cabin', _slot_line(train, slots[0]))
        # one place, its room's truth view first: the scene location 'Suburban-Train' resolves to it
        self.assertEqual(units(refs)['Suburban-Train'][0], 'Suburban-Train-View-From-Entrance')


    def test_a_passenger_saloon_takes_its_vehicle_template(self):
        """A carriage's plan is the template's: casting names it on the room views and gives the model its layout."""
        from lib.studio.casting.bible_casting import _forced, _slot_line, plan, template_for
        train = {'key': 'train', 'ref_name': 'Elektrichka', 'type': 'Vehicle', 'aliases': ['электричка'],
                 'visual_desc': 'A green suburban electric train.'}
        metro = {'key': 'metro', 'ref_name': 'Night-Metro', 'type': 'Vehicle', 'role': 'a night train', 'visual_desc': 'a metro train car'}
        bus = {'key': 'bus', 'ref_name': 'Night-Run', 'type': 'Vehicle', 'visual_desc': 'a battered city bus'}
        ship = {'key': 'ship', 'ref_name': 'Aurora', 'type': 'Vehicle', 'visual_desc': 'a cruiser'}
        saloon = {'key': 's', 'ref_name': 'Elektrichka-Carriage', 'type': 'Room', 'visual_desc': 'bench rows'}
        vestibule = {'key': 'v', 'ref_name': 'Elektrichka-Vestibule', 'type': 'Room', 'visual_desc': 'a suburban train vestibule'}
        cabin = {'key': 'c', 'ref_name': 'Aurora-Cabin', 'type': 'Room', 'visual_desc': 'an officer cabin'}
        loose = {'key': 'l', 'ref_name': 'Suburban-Train-Carriage', 'type': 'Room', 'visual_desc': 'a passenger cabin',
                 'aliases': ['Вагон пригородной электрички']}  # Doppelganger's bible v6: not named under its vehicle
        hall = {'key': 'h', 'ref_name': 'Metro-Station-Hall', 'type': 'Room', 'visual_desc': 'a metro station hall'}
        entities = (train, metro, bus, ship, saloon, vestibule, cabin, loose, hall)
        bible = {'entities': {e['key']: e for e in entities}}
        self.assertEqual([template_for(bible, e) for e in entities],
                         ['commuter-carriage', 'subway-carriage', 'city-bus', '', 'commuter-carriage', '', '', 'commuter-carriage', ''])
        slots = plan(bible, metro, None)
        self.assertEqual([s.template for s in slots], ['', *['subway-carriage'] * len(_ROOM_VIEWS)])
        self.assertIn('LAYOUT (fixed', _slot_line(metro, slots[1]))
        self.assertNotIn('LAYOUT', _slot_line(metro, slots[0]))
        refs = {s.name: _forced(metro, s, slots, {}, {}, 'h', {}) for s in slots}
        self.assertEqual(refs['Night-Metro-View-From-Entrance']['template'], 'subway-carriage')
        self.assertNotIn('template', refs['Night-Metro-Exterior'])


    def test_a_saloon_named_apart_from_its_vehicle_is_its_inside(self):
        """Doppelganger (bible v6): 'Elektrichka' got its own room views beside 'Suburban-Train-Carriage', one carriage
        as two places. A saloon is linked by the vehicle its text names, else by the one vehicle of its kind."""
        from lib.studio.casting.bible_casting import plan, vehicle_of
        train = {'key': 'train', 'ref_name': 'Elektrichka', 'type': 'Vehicle', 'role': 'train',
                 'aliases': ['пригородной электрички'], 'visual_desc': 'A suburban electric commuter train.'}
        express = {'key': 'express', 'ref_name': 'Red-Arrow', 'type': 'Vehicle', 'role': 'train',
                   'visual_desc': 'a long-distance sleeper train'}
        metro = {'key': 'metro', 'ref_name': 'Metro', 'type': 'Vehicle', 'role': 'metro', 'visual_desc': 'a metro train'}
        carriage = {'key': 'c', 'ref_name': 'Suburban-Train-Carriage', 'type': 'Room', 'role': 'carriage',
                    'aliases': ['Вагон пригородной электрички'], 'visual_desc': 'a passenger cabin'}
        unnamed = {'key': 'u', 'ref_name': 'Subway-Car', 'type': 'Room', 'role': 'car', 'visual_desc': 'a subway car'}
        compartment = {'key': 'k', 'ref_name': 'Sleeper-Coupe', 'type': 'Room', 'role': 'coupe',
                       'visual_desc': 'a four-berth sleeper compartment'}
        platform = {'key': 'p', 'ref_name': 'Train-Platform', 'type': 'Room', 'role': 'platform',
                    'aliases': ['платформа электрички'], 'visual_desc': 'a station platform'}
        night = {'key': 'night', 'ref_name': 'Night-Train', 'type': 'Vehicle', 'role': 'train',
                 'visual_desc': 'another suburban commuter train'}  # two of a kind: only the name tells them apart
        plane = {'key': 'plane', 'ref_name': 'Boeing-777', 'type': 'Vehicle', 'role': 'plane', 'visual_desc': 'an airliner'}
        business = {'key': 'b', 'ref_name': 'Business-Cabin', 'type': 'Room', 'role': 'cabin',
                    'aliases': ['салон Boeing 777'], 'visual_desc': 'wide leather seats'}  # no template: by name only
        entities = (train, express, metro, carriage, unnamed, compartment, platform, night, plane, business)
        bible = {'entities': {e['key']: e for e in entities}}
        self.assertEqual([(vehicle_of(bible, e) or {}).get('key') for e in entities],
                         [None, None, None, 'train', 'metro', None, None, None, None, 'plane'])
        self.assertEqual([s.name for s in plan(bible, train, None)], ['Elektrichka-Exterior'])
        self.assertEqual(len(plan(bible, express, None)), 1 + len(_ROOM_VIEWS))  # nothing names it: its own inside


class BibleCastingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.project = Project()
        self.project.ref_dir, self.project.bible_dir, self.project.max_workers = root / 'refs', root / 'bible', 1
        self.project.ref_dir.mkdir()
        self.bible, _ = build_bible(write_chapters(root), FakeLLM(), self.project.bible_dir, workers=1)

    def cast(self, chapter, llm=None, update=True):
        from lib.studio.casting.bible_casting import cast_from_bible
        llm = llm or CastLLM()
        return cast_from_bible(self.bible, chapter, {}, llm, self.project, update=update), llm

    def ref(self, name):
        return json.loads((self.project.ref_dir / f'{name.lower()}.json').read_text(encoding='utf-8'))

    def write_ref(self, ref_name, **data):
        (self.project.ref_dir / f'{ref_name.lower()}.json').write_text(json.dumps({'name': ref_name, **data}))

    def request(self, **card):
        from lib.core.utils import REQUESTED_DIR
        (folder := self.project.ref_dir / REQUESTED_DIR).mkdir(exist_ok=True)
        (path := folder / f"{card['name'].lower()}.json").write_text(json.dumps({'needs_cast': True, **card}))
        return path

    def test_a_garment_or_furniture_request_is_dropped_uncast(self):
        cards = [self.request(name=n, type='Object', chapter='s01e001') for n in ('Coffee-Table', 'Suit-Jacket')]
        summary, _ = self.cast('s01e001')
        self.assertFalse({'Coffee-Table', 'Suit-Jacket'} & {*summary['written'], *summary['failed']})
        self.assertFalse({'coffee-table', 'suit-jacket'} & self.bible['entities'].keys())
        self.assertFalse([c for c in cards if c.exists()])

    def test_a_requested_entity_is_cast_below_the_threshold_and_its_card_dropped(self):
        """Oldie's Akiro: one ref, one chapter, cast only when the screenplay features him."""
        self.assertNotIn('Petrovich-Car-Exterior', self.cast('s01e002')[0]['written'])
        card = self.request(name='Petrovich-Car', type='Vehicle', bible_key='petrovich-car')
        self.assertIn('Petrovich-Car-Exterior', self.cast('s01e002')[0]['written'])
        self.assertFalse(card.exists())

    def test_a_name_the_bible_lacks_enters_it_from_the_screenplay_and_is_cast(self):
        card = self.request(name='Childhood-Yard', type='Outdoor', bible_key='', chapter='s01e003',
                            source_quote='Он вспомнил детство.', requested_by=['ep1/s2'])
        written = self.cast('s01e003')[0]['written']
        self.assertIn('Childhood-Yard-View-Primary', written)
        saved = json.loads((self.project.bible_dir / 'story_bible.json').read_text(encoding='utf-8'))
        entity = saved['entities']['childhood-yard']
        self.assertEqual((entity['origin'], entity['refs'][0]['offset']), ('screenplay', 0))
        self.assertFalse(card.exists())

    def test_a_card_with_no_type_is_left_for_the_user(self):
        card = self.request(name='Somebody', type='', bible_key='')
        self.assertNotIn('Somebody', self.cast('s01e001')[0]['written'])
        self.assertTrue(card.exists())
        self.assertNotIn('somebody', self.bible['entities'])

    def test_a_new_template_rewrites_a_current_place(self):
        """A template added after casting makes the room's refs stale: their old anchors were a model's."""
        self.cast(None)
        name = 'Detective-Office-View-From-Entrance'
        self.assertNotIn('template', self.ref(name))
        with mock.patch('lib.studio.casting.bible_casting.template_for',
                        side_effect=lambda b, e: 'subway-carriage' if e['key'] == 'detective-office' else ''):
            result, _ = self.cast(None)
            self.assertIn(name, result['written'])
            self.assertEqual('subway-carriage', self.ref(name)['template'])
            self.assertNotIn(name, self.cast(None)[0]['written'])

    def test_plan_views_and_variants_by_story_time(self):
        from lib.studio.casting.bible_casting import plan
        office, ivan = self.bible['entities']['detective-office'], self.bible['entities']['ivan-petrov']
        self.assertEqual([s.name for s in plan(self.bible, office, None)],
                         [f'Detective-Office-{v}' for v, _ in _ROOM_VIEWS])
        week1 = plan(self.bible, ivan, chapter_window(self.bible, 's01e001'))
        self.assertEqual([s.name for s in week1], ['Ivan-Petrov'])
        week2 = plan(self.bible, ivan, chapter_window(self.bible, 's01e002'))
        self.assertEqual(week2[1].name, 'Ivan-Petrov-Brown-Coat')
        self.assertIn('outdoors (Week 2 – Week 2)', week2[1].context)

    def test_looks_of_one_period_are_variants_by_circumstance(self):
        """A SWAT kit on the raid, the uniform at the desk: two looks in one period, each its own ref."""
        from lib.studio.casting.bible_casting import plan
        period = self.bible['chapters'][0]['periods'][0]
        ivan = {**self.bible['entities']['ivan-petrov'], 'variants': [
            {'label': label, 'variance': label, 'context': context, 'description': label, 'refs': [],
             'time_context': {'from': period, 'to': period}}
            for label, context in (('swat-armour', 'on the raid'), ('uniform', 'at the desk, typing the report'))]}
        slots = plan(self.bible, ivan, chapter_window(self.bible, 's01e001'))
        self.assertEqual([s.name for s in slots], ['Ivan-Petrov', 'Ivan-Petrov-Swat-Armour', 'Ivan-Petrov-Uniform'])
        self.assertTrue(slots[2].context.startswith('at the desk, typing the report ('))

    def test_casting_reads_the_setting_and_its_era_over_the_bible(self):
        from lib.studio.casting.bible_casting import cast_from_bible
        llm = CastLLM()
        cast_from_bible(self.bible, 's01e001', {'setting': '## Real-world anchor\n- **Analog**: Russia, 1990s'}, llm,
                        self.project)
        self.assertTrue(all('- **Analog**: Russia, 1990s' in p for p in llm.prompts))
        self.assertTrue(all('a bible error — leave it out and draw the era\'s own counterpart' in p
                            for p in llm.prompts))

    def test_prompts_pin_the_cast_spelling(self):
        _, llm = self.cast('s01e001')
        self.assertTrue(all('9. Names: write characters exactly as Ivan Petrov —' in p for p in llm.prompts))

    def test_chapter_refs_are_planned_retried_and_owned_by_code(self):
        summary, llm = self.cast('s01e001', CastLLM(skip_once={'Detective-Office-View-To-Entrance'}))
        self.assertEqual(len(summary['written']), 1 + len(_ROOM_VIEWS))  # Ivan + office views; no car in s01e001
        self.assertEqual(summary['failed'], [])
        self.assertEqual(len(llm.prompts), 3)          # one per entity + one retry for the skipped view
        self.assertEqual(returned_names(llm.prompts[-1]), ['Detective-Office-View-To-Entrance'])
        office_prompt = next(p for p in llm.prompts if 'Detective-Office-View-From-Entrance' in p)
        self.assertIn('[wall-safe]', office_prompt)
        self.assertIn('Он достал револьвер из сейфа', office_prompt)  # source excerpt
        vte = self.ref('Detective-Office-View-To-Entrance')
        self.assertEqual((vte['type'], vte['style_reference']), ('Room', 'Detective-Office-View-From-Entrance'))
        self.assertEqual((vte['bible_key'], vte['bible_view']), ('detective-office', 'View-To-Entrance'))
        self.assertEqual(self.ref('Detective-Office-View-From-Entrance')['style_reference'], '')
        self.assertEqual(self.ref('Ivan-Petrov')['logline_subject_info'], 'Ivan-Petrov')  # role fallback
        self.assertFalse((self.project.ref_dir / 'bogus-extra.json').exists())

    def test_unchanged_bible_makes_no_calls(self):
        self.cast('s01e001')
        summary, llm = self.cast('s01e001')
        self.assertEqual((llm.prompts, summary['current']), ([], 1 + len(_ROOM_VIEWS)))

    def test_changed_entity_is_rewritten_and_loses_derived_data(self):
        self.cast('s01e001')
        vfe = 'Detective-Office-View-From-Entrance'
        self.write_ref(vfe, **{**self.ref(vfe), 'anchor_points': [1], 'details_applied': True})
        (self.project.ref_dir / f'{vfe.lower()}.png').write_bytes(b'png')
        self.bible['entities']['detective-office']['visual_desc'] = 'Office after the search.'
        summary, llm = self.cast('s01e001')
        self.assertEqual(len(llm.prompts), 1)  # the office only; Ivan is current
        self.assertIn('Office after the search.', llm.prompts[0])
        ref = self.ref(vfe)
        self.assertTrue(ref['needs_regenerate'])
        self.assertNotIn('anchor_points', ref)
        self.assertNotIn('details_applied', ref)

    def test_variant_ref_links_to_base(self):
        self.cast('s01e002')
        coat = self.ref('Ivan-Petrov-Brown-Coat')
        self.assertEqual((coat['character_ref'], coat['style_reference'], coat['bible_variant']),
                         ('Ivan-Petrov', 'Ivan-Petrov', 'brown-coat'))
        self.assertEqual(self.ref('Ivan-Petrov')['variations'], ['Ivan-Petrov-Brown-Coat'])

    def test_base_drops_stale_bible_variations_and_keeps_hand_made_ones(self):
        self.write_ref('Ivan-Petrov-Tux', type='Character', character_ref='Ivan-Petrov')  # hand-made
        self.write_ref('Ivan-Petrov-Old-Look', type='Character', bible_key='ivan-petrov', bible_variant='old-look')
        self.write_ref('Ivan-Petrov', type='Character', bible_key='ivan-petrov',
                       variations=['Ivan-Petrov-Tux', 'Ivan-Petrov-Old-Look', 'Ivan-Petrov-Deleted'])
        self.cast('s01e002')
        self.assertEqual(self.ref('Ivan-Petrov')['variations'], ['Ivan-Petrov-Tux', 'Ivan-Petrov-Brown-Coat'])

    def test_pre_bible_ref_is_adopted_under_its_own_name(self):
        self.write_ref('Ivan-Petrovich', type='Character', visual_desc='old', anchor_points=[1])  # alias name
        summary, _ = self.cast('s01e001')
        self.assertIn('Ivan-Petrovich', summary['written'])
        self.assertFalse((self.project.ref_dir / 'ivan-petrov.json').exists())
        self.assertEqual(self.ref('Ivan-Petrovich')['bible_key'], 'ivan-petrov')

    def test_no_update_links_without_rewriting(self):
        self.write_ref('Ivan-Petrovich', type='Character', visual_desc='old', anchor_points=[1])
        summary, llm = self.cast('s01e001', update=False)
        self.assertEqual(summary['linked'], ['Ivan-Petrovich'])
        ref = self.ref('Ivan-Petrovich')
        self.assertEqual((ref['visual_desc'], ref['anchor_points'], ref['bible_key']), ('old', [1], 'ivan-petrov'))
        self.assertNotIn('bible_hash', ref)
        self.assertTrue(all('Ivan-Petrovich' not in returned_names(p) for p in llm.prompts))

    def test_name_owned_by_another_entity_is_not_overwritten(self):
        self.write_ref('Ivan-Petrov', type='Character', visual_desc='someone else', bible_key='other-ivan')
        summary, llm = self.cast('s01e001')
        self.assertIn('Ivan-Petrov', summary['failed'])
        self.assertEqual(self.ref('Ivan-Petrov')['visual_desc'], 'someone else')
        self.assertTrue(all('Ivan-Petrov' not in returned_names(p) for p in llm.prompts))

    def test_orphan_is_reported(self):
        self.write_ref('Gone-Man', type='Character', visual_desc='x', bible_key='gone-man')
        summary, _ = self.cast('s01e001')
        self.assertEqual(summary['orphans'], ['Gone-Man'])

    def test_characters_get_a_dealt_look_and_a_new_seed_recasts_them(self):
        """Doppelganger: Dima and Kolya, cast with no face in the bible, came out as one stock night-shift worker."""
        _, llm = self.cast('s01e001')
        ivan = next(p for p in llm.prompts if returned_names(p) == ['Ivan-Petrov'])
        self.assertIn('## LOOK (dealt by code', ivan)
        self.assertNotIn('## LOOK', next(p for p in llm.prompts if p is not ivan))  # characters only
        with mock.patch.dict('os.environ', {'AI_FACE_SEED': '7'}):
            self.assertEqual(returned_names(self.cast('s01e001')[1].prompts[0]), ['Ivan-Petrov'])

    def misdeal(self):
        """A later dealing rule that forbids every look Ivan was dealt."""
        dealt = set(self.ref('Ivan-Petrov')['bible_face'].replace('; ', ': ').split(': ')[1::2])
        return mock.patch('lib.studio.casting.bible_casting._misfits', side_effect=lambda e, region='': dealt)

    def test_a_cast_face_survives_a_new_dealing_rule(self):
        """A series dir that copied the bible and refs to cast the next chapter rewrote every cast character, since
        `_misfits` re-dealt their faces (CRAB)."""
        self.cast(None)
        before = self.ref('Ivan-Petrov')
        self.assertEqual(before['bible_face_seed'], 0)
        with self.misdeal():
            result, _ = self.cast(None)
        self.assertNotIn('Ivan-Petrov', result['written'])
        self.assertEqual(before, self.ref('Ivan-Petrov'))

    def test_a_ref_cast_before_faces_were_stored_is_stamped_not_rewritten(self):
        from lib.studio.casting.bible_casting import face_traits
        first = lambda bible, **kw: face_traits(bible, fit=False, legacy=True)
        with mock.patch('lib.studio.casting.bible_casting.face_traits', side_effect=first):
            self.cast(None)  # cast under the rule before _misfits, its face not stored
        rule = self.misdeal()
        for path in self.project.ref_dir.glob('*.json'):  # no ref stored a face yet, variations neither
            ref = json.loads(path.read_text(encoding='utf-8'))
            path.write_text(json.dumps({k: v for k, v in ref.items() if not k.startswith('bible_face')}))
        old = self.ref('Ivan-Petrov')
        self.project.character_info.clear()
        with rule:  # today's rule deals him otherwise; the rule before _misfits gives his hash
            result, _ = self.cast(None)
        self.assertNotIn('Ivan-Petrov', result['written'])
        stamped = self.ref('Ivan-Petrov')
        self.assertEqual(old, {k: v for k, v in stamped.items() if not k.startswith('bible_face')})
        self.assertIn('face shape: ', stamped['bible_face'])
