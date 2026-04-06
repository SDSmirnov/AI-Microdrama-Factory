"""Room geometry stations behavior."""
import copy
import json
import unittest
from lib.studio.geometry.positions.positions import resolve
from lib.studio.geometry.positions.room_solids import solids
from lib.studio.geometry.blocking.panel_checks import conflicts
from lib.studio.geometry.blocking.background_lines import background_line
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from lib.studio.geometry.rooms.raised_stations import level_check, raised_name, station_level_m
from lib.studio.geometry.rooms.room_geometry import rebased
from lib.studio.geometry.rooms.room_sketch import build_sketch_spec
from tests.support import FIXTURES


FIX = FIXTURES / 'sniper'


ROOF = json.loads((FIX / 'sniper-rooftop-view-primary.json').read_text())


OPPOSITE = json.loads((FIX / 'opposite-rooftop-view-primary.json').read_text())


HOUSE = json.loads((FIX / 'house-underneath-view-from-entrance.json').read_text())


OUTDOOR_VIEWS = ('View-Primary', 'View-Opposite', 'View-Ortho-Primary', 'View-Ortho-Opposite')


def place(name, anchors, views, kind):
    return {f'{name}-{v}': {'name': f'{name}-{v}', 'type': kind, **({'anchor_points': anchors} if i == 0 else {})}
            for i, v in enumerate(views)}


def actor(name, anchor, relation='at', posture='standing', **extra):
    return {'name': name, 'visual_ref': name, 'in_frame': True, 'vehicle_position': 'none',
            'placement': {'anchor': anchor, 'relation': relation, 'posture': posture, 'target': '', 'distance_m': 0},
            **extra}


def panel(view, *actors, scale='WS', primary='', **extra):
    return {'panel_index': 1, 'location_references': [view], 'state': {'actors': list(actors)},
            'drama_requirements': {'shot_scale': scale, 'focus_priority': {'primary_target': primary}}, **extra}


class ZoneLevelTests(unittest.TestCase):
    def test_a_zone_named_for_the_stairs_is_on_the_ground(self):
        """C5, S3P3: 'Ground Passage Foot of Stairs' under the attic deck stood him 3 m up."""
        poses = resolve(panel('House-View-From-Entrance', actor('Hero', 'ground-passage-foot')), HOUSE)
        self.assertEqual(poses['Hero'].floor_m, 0.0)
        self.assertGreater(resolve(panel('House', actor('Hero', 'attic-landing')), HOUSE)['Hero'].floor_m, 2.5)


class RaisedStationTests(unittest.TestCase):
    def test_a_stated_level_tags_the_rooftop_anchors(self):
        """3.3: deck, parapets and the roofs beside it are the station; the street, facades and chimneys are below."""
        r = rebased({**ROOF, 'station_level_m': 13.5})
        level = {o['id']: o['level'] for o in r['objects'] + r['zones']}
        for oid in ('rooftop-slate-deck', 'front-brick-parapet', 'left-party-parapet', 'adjacent-left-rooftop',
                    'parapet-firing-line'):
            self.assertEqual(level[oid], 'station', oid)
        for oid in ('oconnell-street-chasm', 'opposite-facade-left', 'opposite-left-chimneys', 'opposite-skyline-zone'):
            self.assertEqual(level[oid], 'ground', oid)

    def test_a_deck_written_over_a_street_at_z_0_is_the_level(self):
        """C9, Opposite-Rooftop: Z = 0 on the street, the roof platform 13.8 m up, its parapet 0.2 m over it."""
        self.assertAlmostEqual(station_level_m(OPPOSITE), 13.76, places=2)
        r = rebased(OPPOSITE)
        objects = {o['id']: o for o in r['objects']}
        self.assertEqual(objects['oconnell-street-roadway']['level'], 'ground')
        self.assertEqual(objects['front-brick-parapet']['level'], 'station')
        self.assertLess(objects['slate-roof-platform']['z'] * r['room_height_m'], 0.2)
        self.assertEqual(rebased(r), r)  # idempotent

    def test_the_sketch_drops_the_ground_under_the_station(self):
        spec = build_sketch_spec({**ROOF, 'station_level_m': 13.5}, [], {}, outdoor=True)
        self.assertEqual(spec['station_level_m'], 13.5)
        mass = spec['station_mass'][0]
        self.assertAlmostEqual(mass['center_m'][2] - mass['size_m'][2] / 2, -13.5)
        facade = next(o for o in spec['objects'] if o['id'] == 'opposite-facade-left')
        self.assertLess(facade['center_m'][2], 0)
        parapet = next(o for o in spec['objects'] if o['id'] == 'front-brick-parapet')
        self.assertGreaterEqual(parapet['center_m'][2] - parapet['size_m'][2] / 2, -0.01)
        from lib.studio.geometry.render3d.shapes import room_scenes
        spec['outdoor'] = True  # set by the caller (room_sketch), as for every outdoor view
        spec['views'] = [{'name': 'v', 'position_m': [20, 6, 1.5], 'forward': [0, 1], 'hfov_degrees': 60,
                          'width_px': 64, 'height_px': 36}]
        meshes = {m.name: m for m in room_scenes(spec)[0].meshes}
        self.assertAlmostEqual(max(v[2] for v in meshes['ground'].verts), -13.5, places=2)
        self.assertIn('station-mass-0', meshes)

    def test_old_anchors_give_the_same_spec(self):
        """Cache keys stay: no field, no change."""
        self.assertIs(rebased(ROOF), ROOF)
        self.assertNotIn('station_level_m', build_sketch_spec(copy.deepcopy(ROOF), [], {}, outdoor=True))

    def test_a_zone_over_the_street_stands_below_and_a_facade_blocks_nobody_on_the_roof(self):
        anchors = rebased({**ROOF, 'station_level_m': 13.5})
        poses = resolve(panel('Roof', actor('Hero', 'parapet-firing-line'), actor('Brother', 'opposite-skyline-zone')),
                        anchors)
        self.assertAlmostEqual(poses['Brother'].floor_m, -13.5)
        self.assertGreaterEqual(poses['Hero'].floor_m, 0.0)
        level = {o['id']: o['level'] for o in anchors['objects']}
        self.assertTrue(all(level[s[0]] == 'station' for s in solids(anchors, anchors['room_m'])))
        self.assertNotIn('front-brick-parapet', {s[0] for s in solids(anchors, anchors['room_m'], 'ground')})

    def test_a_rooftop_without_a_level_is_reported_and_a_street_with_a_bridge_is_not(self):
        self.assertTrue(raised_name('Sniper-Rooftop', ROOF))
        street = {**ROOF, 'objects': [{'id': 'bridge-deck', 'label': 'Bridge', 'x': 0.5, 'y': 0.9, 'z': 0.0,
                                       'width_x': 0.3, 'depth_y': 0.1}]}
        self.assertFalse(raised_name('OConnell-Street', street))
        self.assertFalse(raised_name('Sniper-Rooftop', rebased({**ROOF, 'station_level_m': 13.5})))

    def test_an_absurd_level_is_clamped_and_flagged(self):
        self.assertEqual(station_level_m({**ROOF, 'station_level_m': 5000}), 300.0)
        self.assertIsNotNone(level_check('Roof', {**ROOF, 'station_level_m': 135}, 'a four-storey Georgian terrace'))
        self.assertIsNone(level_check('Roof', {**ROOF, 'station_level_m': 13.5}, 'a four-storey Georgian terrace'))

    def test_the_background_names_the_drop_and_a_move_to_the_street_is_a_conflict(self):
        refs = place('Roof', {**ROOF, 'station_level_m': 13.5}, OUTDOOR_VIEWS, 'Outdoor')
        hero = actor('Hero', 'parapet-firing-line', motion_action='climbs down onto [opposite-skyline-zone]')
        p = panel('Roof-View-Primary', hero, scale='MS', primary='Hero')
        b = panel_blocking(p, None, refs.get, '16:9')
        self.assertTrue(any('on the ground' in m for _, m in conflicts(p, b)))
        hero['motion_action'] = 'crumples off the parapet and tumbles down onto [opposite-skyline-zone]'
        self.assertFalse(any('on the ground' in m for _, m in conflicts(p, panel_blocking(p, None, refs.get, '16:9'))))
        view = panel('Roof-View-Primary', actor('Hero', 'parapet-firing-line', gaze_target='[opposite-skyline-zone]'),
                     primary='Hero', camera_position='from behind him, toward opposite-skyline-zone')
        self.assertIn('[oconnell-street-chasm], below, 14 m down',
                      background_line(panel_blocking(view, None, refs.get, '16:9')) or '')
