"""Sniper run review (SNIPER_RUN_FIXES.md C1-C9, C13-C15; RAISED_STATION_PLAN.md): wide shots keep their people,
far ones get a long lens, a parapet never hides the face, raised stations stand over their street."""
import copy
import json
import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.studio.blocking import Camera, is_aerial
from lib.studio.positions import resolve, solids
from lib.studio.room_blocking import (_aim_drop, _over_solids, _wall_cut, _unreachable, actor_lines, annotate, conflicts,
                                      background_line, move_targets, panel_blocking)
from lib.studio.room_geometry import level_check, raised_name, rebased, station_level_m
from lib.studio.room_sketch import build_sketch_spec

FIX = Path(__file__).parent / 'fixtures' / 'sniper'
ROOF = json.loads((FIX / 'sniper-rooftop-view-primary.json').read_text())
OPPOSITE = json.loads((FIX / 'opposite-rooftop-view-primary.json').read_text())
HOUSE = json.loads((FIX / 'house-underneath-view-from-entrance.json').read_text())
OUTDOOR_VIEWS = ('View-Primary', 'View-Opposite', 'View-Ortho-Primary', 'View-Ortho-Opposite')
ROOM_VIEWS = ('View-From-Entrance', 'View-To-Entrance', 'View-Center-To-Far', 'View-Center-To-Entrance')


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


class AerialWordsTests(unittest.TestCase):
    def test_an_anchor_id_is_no_aerial_camera(self):
        """C6, S3P1: 'overhead-skylight' made a low-angle WS aerial: no camera, block or sketch."""
        self.assertFalse(is_aerial({'scale': 'WS', 'camera_position': 'low, beneath overhead-skylight'}))
        self.assertTrue(is_aerial({'scale': 'WS', 'camera_position': 'overhead crane over the hall'}))


class ZoneLevelTests(unittest.TestCase):
    def test_a_zone_named_for_the_stairs_is_on_the_ground(self):
        """C5, S3P3: 'Ground Passage Foot of Stairs' under the attic deck stood him 3 m up."""
        poses = resolve(panel('House-View-From-Entrance', actor('Hero', 'ground-passage-foot')), HOUSE)
        self.assertEqual(poses['Hero'].floor_m, 0.0)
        self.assertGreater(resolve(panel('House', actor('Hero', 'attic-landing')), HOUSE)['Hero'].floor_m, 2.5)


class BackToAnchorTests(unittest.TestCase):
    def test_back_to_a_bracketed_anchor_faces_away_from_it(self):
        """C4, S2P4: 'back to [front-brick-parapet]' was not read: the face turn put the lens over the street."""
        hero = actor('Hero', 'crawling-deck-zone', posture='crouching',
                     position='backed against [front-brick-parapet], back to [front-brick-parapet]')
        pose = resolve(panel('Roof', hero), ROOF)['Hero']
        self.assertAlmostEqual(pose.facing_deg % 360, 0, delta=1)  # toward y = 0, away from the parapet ahead


class CameraHeightTests(unittest.TestCase):
    def test_annotate_writes_the_camera_height_in_metres(self):
        """C7, S3P2: camera_z 1.0 is the 3 m ladder's clamp, read as 'on the ceiling'; camera_z_m is the height."""
        refs = place('House', HOUSE, ROOM_VIEWS, 'Room')
        p = panel('House-View-From-Entrance', actor('Hero', 'attic-landing'), scale='MS', primary='Hero')
        annotate([{'scene_id': 1, 'panels': [p]}], refs.get, '16:9')
        b = panel_blocking(p, None, refs.get, '16:9')
        self.assertAlmostEqual(p['camera_z_m'], round(b.camera.position[2], 2))
        self.assertLessEqual(p['camera_z'], 1.0)


ROOM = {'room_m': [20, 20], 'room_height_m': 4, 'objects': [
    {'id': 'entrance-door', 'label': 'Door', 'x': 0.5, 'y': 0.0, 'z': 0.3, 'width_x': 0.05, 'depth_y': 0.0}],
    'zones': [{'id': 'left-spot', 'label': 'Left', 'x': 0.08, 'y': 0.35},
              {'id': 'right-spot', 'label': 'Right', 'x': 0.92, 'y': 0.35},
              {'id': 'far-spot', 'label': 'Far', 'x': 0.5, 'y': 0.97}]}


class WideFitTests(unittest.TestCase):
    REFS = place('Hall', ROOM, ROOM_VIEWS, 'Room')

    def test_a_wide_shot_keeps_both_intended_people(self):
        """C1, S4P1: hero and corpse 70° apart from the view camera; the fixed lens dropped the hero."""
        p = panel('Hall-View-From-Entrance', actor('Hero', 'left-spot'), actor('Brother', 'right-spot'),
                  primary='Hero')
        p['state']['must_show'] = ['Hero', 'Brother']
        b = panel_blocking(p, None, self.REFS.get, '16:9')
        self.assertEqual(b.framed, {'Hero', 'Brother'})
        self.assertLessEqual(b.camera.hfov, 90.0)
        self.assertEqual(conflicts(p, b), [])

    def test_a_far_wide_shot_takes_a_long_lens(self):
        """C2, S2P7: 46 m at 33 mm drew an ant."""
        big = {**ROOM, 'room_m': [20, 60], 'zones': [{'id': 'far-spot', 'label': 'Far', 'x': 0.5, 'y': 0.8}]}
        refs = place('Yard', big, ROOM_VIEWS, 'Room')
        b = panel_blocking(panel('Yard-View-From-Entrance', actor('Enemy', 'far-spot'), primary='Enemy'), None,
                           refs.get, '16:9')
        self.assertGreater(math.dist(b.camera.position[:2], b.poses['Enemy'].metres(b.room_m)), 40)
        self.assertLessEqual(b.camera.hfov, 15.0)
        self.assertEqual(b.framed, {'Enemy'})


class OverSolidTests(unittest.TestCase):
    PARAPET = ('front-brick-parapet', 1.5, 0.0, 0.15, 4.0, 1.0)

    def test_the_camera_rises_over_a_parapet_that_hides_the_head(self):
        """C3, S2P4: the face camera stood outside the parapet, below its coping."""
        shot = (Camera((0.0, 0.0, 0.8), (3.0, 0.0, 0.9), 30, 17), None, 0.0, None)
        camera, _, cut, _ = _over_solids(shot, (3.0, 0.0, 0.9), [self.PARAPET])
        self.assertAlmostEqual(camera.position[2], 1.2)
        self.assertEqual(cut, 0.0)

    def test_too_steep_a_rise_cuts_the_parapet_away(self):
        shot = (Camera((1.0, 0.0, 0.3), (1.8, 0.0, 0.35), 30, 17), None, 0.0, None)  # crouched just behind it
        camera, _, cut, _ = _over_solids(shot, (1.8, 0.0, 0.35), [self.PARAPET])
        self.assertEqual(camera.position[2], 0.3)
        self.assertGreater(cut, 0.6)

    def test_a_solid_the_wall_cut_strikes_lifts_no_lens(self):
        """Learning S1P1: a camera behind the wall rose to 2.15 m over the wardrobe the cut removes."""
        wardrobe = ('bedroom-wardrobe', 3.525, 0.7, 0.275, 0.5, 1.95)  # against the right wall
        camera = Camera((4.4, 1.0, 1.55), (1.3, 2.4, 0.83), 55, 33)
        head = (0.9, 1.5, 1.2)
        self.assertGreater(_over_solids((camera, None, 0.0, None), head, [wardrobe])[0].position[2], 2.0)  # uncut
        shot = (camera, None, _wall_cut(camera, (3.8, 3.4)), None)
        self.assertIs(_over_solids(shot, head, [wardrobe])[0], camera)

    def test_the_wall_cut_runs_along_the_lens_axis(self):
        square = Camera((4.4, 1.0, 1.5), (1.0, 1.0, 1.5), 55, 33)
        slant = Camera((4.4, 1.0, 1.5), (1.3, 2.4, 1.0), 55, 33)
        self.assertAlmostEqual(_wall_cut(square, (3.8, 3.4)), 0.65)
        self.assertGreater(_wall_cut(slant, (3.8, 3.4)), 0.65)
        self.assertEqual(_wall_cut(Camera((2.0, 1.0, 1.5), (1.0, 1.0, 1.5), 55, 33), (3.8, 3.4)), 0.0)

    def test_a_clear_line_changes_nothing(self):
        shot = (Camera((0.0, 0.0, 1.5), (3.0, 0.0, 1.5), 30, 17), None, 0.0, None)
        self.assertIs(_over_solids(shot, (3.0, 0.0, 1.5), [self.PARAPET])[0], shot[0])


class HeadroomTests(unittest.TestCase):
    def test_landscape_mcu_and_ms_keep_a_little_air_over_the_head(self):
        """C8, S4P4: an MCU aimed at the eyes framed the face mid-frame, an MS kept 0.08 m over the head."""
        from lib.studio.blocking import scale_frame_m
        from lib.studio.positions import Pose
        pose = Pose(0.5, 0.5, 0, 'standing', None, 'placement')
        for scale in ('CU', 'MCU', 'MS'):
            top = -_aim_drop({}, pose, scale, (16, 9)) + scale_frame_m(scale, (16, 9)) / 2  # over the eyes
            self.assertTrue(0.1 <= top - 0.15 <= 0.2, (scale, top))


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
        from lib.studio.render3d.shapes import room_scenes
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


class WalkTests(unittest.TestCase):
    def test_a_landing_is_reached_up_the_stairs_and_a_window_is_no_destination(self):
        """C13, S3P2: '[stair-half-landing], which no walkable floor reaches'."""
        landing = next(z for z in HOUSE['zones'] if z['id'] == 'stair-half-landing')
        self.assertFalse(_unreachable(HOUSE, landing))
        motion = ('crosses [stair-half-landing] on [half-landing-platform] beneath [stairwell-sash-window], and '
                  'continues down [staircase-flights] onto [ground-passage-foot]')
        self.assertNotIn('stairwell-sash-window', move_targets(motion))
        self.assertIn('ground-passage-foot', move_targets(motion))
        self.assertEqual(move_targets('peers across [oconnell-street-roadway] toward [opposite-central-facade]'), [])


class FaceDownTests(unittest.TestCase):
    def test_a_prone_body_has_no_face_toward_the_camera_and_no_eyeline(self):
        """C14, S4P1: the face-down corpse got 'face toward the camera; eyeline … at Republican-Sniper'."""
        refs = place('Hall', ROOM, ROOM_VIEWS, 'Room')
        corpse = actor('Brother', 'right-spot', posture='lying', pose='lying prone, face down, dead')
        p = panel('Hall-View-From-Entrance', actor('Hero', 'left-spot', gaze_target='Brother'), corpse, primary='Hero')
        p['state']['must_show'] = ['Hero', 'Brother']
        b = panel_blocking(p, None, refs.get, '16:9')
        self.assertTrue(b.poses['Brother'].face_down)
        line = next(x for x in actor_lines(b) if x.startswith('- Brother'))
        self.assertIn('face down', line)
        self.assertNotIn('eyeline', line)


class FixedPointTests(unittest.TestCase):
    def test_annotate_twice_gives_the_same_views_cameras_and_framing(self):
        """C15: stored metadata drifted from render-time blocking (S1P8)."""
        refs = place('Roof', {**ROOF, 'station_level_m': 13.5}, OUTDOOR_VIEWS, 'Outdoor')
        scene = {'scene_id': 1, 'panels': [
            panel('Roof-View-Primary', actor('Hero', 'parapet-firing-line', posture='crouching'), scale=s, primary='Hero',
                  panel_index=i) for i, s in enumerate(('WS', 'MS', 'CU', 'MCU'), 1)]}
        keys = ('location_references', 'camera_x', 'camera_y', 'camera_z_m', 'camera_hfov')
        annotate([scene], refs.get, '16:9')
        first = [{k: p.get(k) for k in keys} for p in scene['panels']]
        annotate([scene], refs.get, '16:9')
        self.assertEqual([{k: p.get(k) for k in keys} for p in scene['panels']], first)


if __name__ == '__main__':
    unittest.main()
