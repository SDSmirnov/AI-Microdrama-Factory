"""Vehicle templates are fixed floor plans: each must pass the room-plan checks and draw what its ids say."""
import json
import unittest
from pathlib import Path

from lib.core.utils import safe_name
from lib.studio.geometry.rooms.room_models import classify_object
from lib.studio.geometry.rooms.plan_issues import validate_plan
from lib.studio.geometry.rooms.room_sketch import build_sketch_spec
from tests.support import ROOT

TEMPLATES = sorted((ROOT / 'lib/studio/geometry/vehicle_templates').glob('*.json'))


class VehicleTemplateTests(unittest.TestCase):
    def test_templates_exist(self):
        self.assertEqual({'commuter-carriage', 'subway-carriage', 'city-bus', 'coach', 'school-bus', 'tram', 'minibus',
                          'stairwell'},
                         {p.stem for p in TEMPLATES})

    def test_each_template_passes_the_plan_checks(self):
        for path in TEMPLATES:
            with self.subTest(path.stem):
                t = json.loads(path.read_text(encoding='utf-8'))
                self.assertEqual(path.stem, t['name'])
                spec = build_sketch_spec(t['anchor_points'], [f"{t['name']}-View-From-Entrance"], {}, t['description'])
                self.assertEqual([], validate_plan(t['anchor_points'], spec, t['room_vocabulary']))

    def test_ids_classify_as_what_they_name(self):
        """'near' is a linking word: 'bay1-left-near-bench' was a generic box, not a bench."""
        for path in TEMPLATES:
            t = json.loads(path.read_text(encoding='utf-8'))
            for o in t['anchor_points']['objects']:
                kinds = {'bench': 'bench', 'window': 'window', 'door': 'door', 'post': 'column',
                         'rack': 'shelf', 'strip': 'batten'}
                want = next((kinds[w] for w in reversed(o['id'].split('-')) if w in kinds), None)  # the head noun
                if want:
                    with self.subTest(o['id']):
                        self.assertEqual(want, classify_object(o))

    def test_match_picks_the_first_named_kind(self):
        from lib.studio.geometry.vehicle_templates import match
        self.assertEqual('commuter-carriage', match('a suburban train carriage, like a metro car inside'))
        self.assertEqual('subway-carriage', match('Night Metro: a metro car'))
        self.assertEqual('commuter-carriage', match('Электричка'))
        self.assertEqual('commuter-carriage', match('вагон пригородной электрички'))
        self.assertEqual('subway-carriage', match('ехали в метро'))
        self.assertEqual('', match('a metropolitan sleeper train'))
        for text, name in (('a yellow school bus', 'school-bus'), ('a crowded trolleybus', 'city-bus'),
                           ('an Ikarus intercity bus', 'coach'), ('a Soviet tram', 'tram'), ('streetcar', 'tram'),
                           ('a white Gazelle minibus', 'minibus'), ('ехали на маршрутке', 'minibus'),
                           ('в переполненном троллейбусе', 'city-bus'), ('a London double-decker', 'city-bus')):
            self.assertEqual(name, match(text), text)

    def test_a_templated_room_takes_its_anchors_without_a_model(self):
        from unittest import mock
        from lib.studio.artist.room_anchors import _generate_room_anchors
        llm = mock.Mock()
        got = _generate_room_anchors({'name': 'T-View-From-Entrance', 'template': 'subway-carriage'}, llm)
        self.assertEqual(18.2, got['room_m'][1])
        llm.make_json.assert_not_called()
        got['objects'].clear()  # a copy: the template stays whole
        self.assertTrue(_generate_room_anchors({'template': 'subway-carriage'}, llm)['objects'])

    def test_detail_rooms_takes_the_template_vocabulary(self):
        import tempfile
        from types import SimpleNamespace
        from unittest import mock
        from lib.studio.artist import room_detail
        with tempfile.TemporaryDirectory() as tmp:
            ref_dir = Path(tmp)
            views = {}
            for suffix in ('View-From-Entrance', 'View-To-Entrance'):
                name = f'Night-Metro-{suffix}'
                views[name] = {'name': name, 'type': 'Room', 'visual_desc': f'{suffix} look', 'template': 'subway-carriage'}
                (ref_dir / f'{safe_name(name)}.json').write_text(json.dumps(views[name]), encoding='utf-8')
            project = SimpleNamespace(character_info=dict(views), ref_dir=ref_dir, bible_dir=ref_dir, max_workers=1)
            llm = mock.Mock()
            with mock.patch.object(room_detail, 'load_character_refs'):
                room_detail.detail_room_refs('', llm, project)
            llm.make_json.assert_not_called()
            saved = json.loads((ref_dir / f"{safe_name('Night-Metro-View-To-Entrance')}.json").read_text(encoding='utf-8'))
            self.assertTrue(saved['details_applied'])
            self.assertEqual('View-To-Entrance look', saved['visual_desc'])
            self.assertIn('door-2-grab-post', {v['id'] for v in saved['room_vocabulary']})

    def test_vocabulary_covers_every_anchor(self):
        for path in TEMPLATES:
            t = json.loads(path.read_text(encoding='utf-8'))
            a = t['anchor_points']
            anchors = {o['id'] for o in a['objects']} | {z['id'] for z in a['zones']}
            placed = {v['id'] for v in t['room_vocabulary'] if v['kind'] != 'room-wide'}
            self.assertEqual(anchors, placed, path.stem)



class StairwellTests(unittest.TestCase):
    """A hero going from the roof down to the basement: one storey of a stairwell, walked storey by storey."""
    T = json.loads((ROOT / 'lib/studio/geometry/vehicle_templates/stairwell.json').read_text(encoding='utf-8'))

    def test_its_spots_climb_a_storey_flight_by_flight(self):
        from lib.studio.geometry.rooms.raised_stations import STOREY_M
        from lib.studio.geometry.rooms.flights import underfoot_m
        a = self.T['anchor_points']
        room = a['room_m']
        self.assertEqual(a['room_height_m'], STOREY_M)
        floors = {z['id']: round(underfoot_m(z['x'] * room[0], z['y'] * room[1], a, room), 2) for z in a['zones']}
        self.assertEqual(floors, {'floor-landing': 0.0, 'lower-flight-steps': 0.75, 'half-landing': 1.5,
                                  'upper-flight-steps': 2.25})
        head = next(o for o in a['objects'] if o['id'] == 'upper-stair-flight')
        self.assertGreater(underfoot_m(head['x'] * room[0], (head['y'] - head['depth_y'] / 2) * room[1] + 0.1, a, room),
                           STOREY_M - 0.2)  # its head reaches the next storey's floor

    def test_a_building_template_is_matched_only_as_one(self):
        from lib.studio.geometry.vehicle_templates import match
        for text in ('Back stairwell', 'лестничная клетка', 'в подъезде', 'Sosedniy Podezd', 'the fire stairs'):
            self.assertEqual('stairwell', match(text, 'building'), text)
            self.assertEqual('', match(text), text)  # never a vehicle's
        self.assertEqual('', match('a crowded tram', 'building'))
        for text in ('Montresor Catacombs Staircase', 'винтовая лестница в катакомбы', 'Upstairs Bedroom'):
            self.assertEqual('', match(text, 'building'), text)  # a bare staircase may be any shape

    def test_casting_takes_it_by_a_rooms_own_names(self):
        from lib.studio.casting.bible_casting import template_for
        stairs = {'key': 's', 'ref_name': 'Podezd', 'type': 'Room', 'aliases': ['подъезд'], 'visual_desc': 'grim'}
        hall = {'key': 'h', 'ref_name': 'Grand-Hall', 'type': 'Room', 'visual_desc': 'a hall with a sweeping staircase'}
        ship = {'key': 'v', 'ref_name': 'Aurora', 'type': 'Vehicle', 'visual_desc': 'a cruiser, its staircase aft'}
        ladder = {'key': 'l', 'ref_name': 'Back-Stairs', 'type': 'Outdoor', 'visual_desc': 'a fire escape'}
        bible = {'entities': {e['key']: e for e in (stairs, hall, ship, ladder)}}
        self.assertEqual([template_for(bible, e) for e in (stairs, hall, ship, ladder)], ['stairwell', '', '', ''])

    def test_it_is_filmed_across_its_well_too(self):
        from lib.studio.geometry.blocking.view_choice import axial
        refs = {'Stairs-View-From-Entrance': {'template': 'stairwell', 'anchor_points': self.T['anchor_points']},
                'Tram-View-From-Entrance': {'template': 'tram', 'anchor_points': {'room_m': [2.4, 4.0]}}}
        self.assertFalse(axial('Stairs', refs.get))  # 2.15 times deeper than wide, yet side views stay
        self.assertTrue(axial('Tram', refs.get))


