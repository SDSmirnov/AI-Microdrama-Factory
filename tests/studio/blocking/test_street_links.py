"""A crossroad joins two streets of a route: each shows the other's buildings where the turn puts them."""
import unittest
from dataclasses import replace

from lib.studio.artist.room_anchors import _street_positions
from lib.studio.geometry.blocking.blocking_sketch import block_text
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from lib.studio.geometry.blocking.sketch_specs import sketch_spec
from lib.studio.geometry.rooms.room_models import classify_object
from lib.studio.geometry.rooms.street_links import arms
from lib.studio.geometry.rooms.street_rules import landmark_issues
from tests.support import blocking_actor as actor, blocking_panel

CROSSROAD = {'id': 'crossroad', 'x': 0.5, 'y': 0.9, 'width_x': 1.0, 'depth_y': 0.2, 'height_m': 0.05}


def facade(fid, x, y, depth):
    return {'id': fid, 'x': x, 'y': y, 'width_x': 0.06, 'depth_y': depth, 'height_m': 10}


ELM = {'room_m': [20, 60], 'room_height_m': 15, 'zones': [{'id': 'elm-mid', 'x': 0.5, 'y': 0.6}],
       'objects': [facade('left-hotel-facade', 0.03, 0.6, 0.4), facade('right-bank-facade', 0.97, 0.6, 0.4), CROSSROAD]}
OAK = {'room_m': [16, 40], 'room_height_m': 15, 'zones': [{'id': 'oak-mid', 'x': 0.5, 'y': 0.4}],
       'objects': [facade('left-bakery-facade', 0.03, 0.75, 0.5), facade('left-cafe-facade', 0.03, 0.25, 0.5),
                   facade('right-theatre-facade', 0.97, 0.25, 0.5)]}


def refs(elm=ELM):
    return {f'{place}-{view}': {'type': 'Outdoor', **({'anchor_points': a} if view == 'View-Primary' else {})}
            for place, a in (('Elm-Street', elm), ('Oak-Street', OAK))
            for view in ('View-Primary', 'View-Opposite', 'View-Ortho-Primary', 'View-Ortho-Opposite')}


def route(turn):
    return {'scene_id': 1, 'location': 'Elm-Street', 'environment': {
        'kind': 'route', 'places': ['Elm-Street', 'Oak-Street'],
        'turns': [{'from': 'Elm-Street', 'to': 'Oak-Street', 'turn': turn}]}}


def middles(place, anchors, turn):
    [arm] = arms(place, anchors, route(turn), refs().get)
    return {o['id']: tuple(round(c) for c in o['center_m'][:2]) for o in arm.facades()}


class ArmTests(unittest.TestCase):
    def test_the_next_street_runs_off_the_crossroad_the_way_of_the_turn(self):
        """A walker who turned has the next street's left buildings on their left."""
        left, right, ahead = (middles('Elm-Street', ELM, t) for t in ('left', 'right', 'ahead'))
        self.assertEqual((left['oak-street-left-cafe-facade'], left['oak-street-right-theatre-facade']), ((-10, 46), (-10, 62)))
        self.assertEqual((right['oak-street-left-cafe-facade'], right['oak-street-right-theatre-facade']), ((30, 62), (30, 46)))
        self.assertEqual((ahead['oak-street-left-cafe-facade'], ahead['oak-street-right-theatre-facade']), ((2, 70), (18, 70)))
        self.assertEqual(list(left)[-1], 'oak-street-left-bakery-facade')  # the farthest from the corner

    def test_the_street_left_behind_is_seen_back_across_the_crossroad(self):
        """Someone who turned left into Oak Street and looks back has Elm Street's near part on their left: at -x."""
        left, right = (middles('Oak-Street', OAK, t) for t in ('left', 'right'))
        self.assertTrue(all(x < 0 for x, _ in left.values()))
        self.assertTrue(all(x > 16 for x, _ in right.values()))
        self.assertGreater(left['elm-street-left-hotel-facade'][1], left['elm-street-right-bank-facade'][1])

    def test_a_corner_named_twice_is_one(self):
        scene = route('left')
        scene['environment']['turns'] *= 2
        self.assertEqual(len(arms('Elm-Street', ELM, scene, refs().get)), 1)

    def test_a_street_built_shut_shows_no_other(self):
        shut = {**ELM, 'objects': ELM['objects'][:2]}
        self.assertEqual(arms('Elm-Street', shut, route('left'), refs(shut).get), ())
        self.assertEqual(arms('Oak-Street', OAK, route('left'), refs(shut).get), ())
        self.assertEqual(arms('Elm-Street', ELM, {'location': 'Elm-Street'}, refs().get), ())

    def test_sketch_and_block_show_it(self):
        panel = blocking_panel(actor('Jack', 'standing at the [elm-mid]'), ref='Elm-Street-View-Primary', scale='WS')
        b = panel_blocking(panel, route('ahead'), refs().get, '16:9')
        self.assertIn('oak-street-left-cafe-facade', {o['id'] for o in sketch_spec(b)['objects']})
        self.assertRegex(block_text(b), 'Oak-Street opens off the crossroad at the .* of the frame: in it cafe facade, theatre facade')
        aside = replace(b, arms=arms('Elm-Street', ELM, route('left'), refs().get), camera=replace(
            b.camera, position=(10, 20, 1.6), target=(2, 54, 1.6)))
        self.assertIn('in it theatre facade.', block_text(aside))  # the hotel hides the cafe on the near side
        back = replace(b, camera=replace(b.camera, target=(10, 0, 1.5)))
        self.assertNotIn('opens off', block_text(back))


class CrossroadTests(unittest.TestCase):
    def test_it_is_ground_and_nothing_is_built_on_it(self):
        self.assertEqual(classify_object(CROSSROAD), 'patch')
        marks = [facade(f'{side}-{kind}-facade', x, y, 0.2) for side, x, kinds in (
            ('left', 0.03, ('brick', 'hotel', 'cafe', 'school')), ('right', 0.97, ('bank', 'church', 'pub', 'theatre')))
            for kind, y in zip(kinds, (0.1, 0.3, 0.5, 0.7))]
        built = {'room_m': [20, 60], 'zones': [], 'objects': marks}
        self.assertEqual(landmark_issues({**built, 'objects': [*marks, CROSSROAD]}), [])
        self.assertIn('no landmark over 42-60 m', ' '.join(landmark_issues(built)))

    def test_the_anchor_reading_lays_it_over_the_far_end(self):
        roadway = {'id': 'roadway', 'side': 'middle', 'width_m': 10, 'description': 'Asphalt.'}
        entry = {'id': 'crossroad', 'side': 'middle', 'frontage_m': 12, 'description': 'Open asphalt.'}
        self.assertIn('The crossroad lies across the far end', _street_positions([roadway, entry]))
        self.assertNotIn('crossroad', _street_positions([roadway]))
