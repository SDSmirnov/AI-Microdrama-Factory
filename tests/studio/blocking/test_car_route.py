"""A car driven along a route: its windows show the street it is in, and it drives away from the corner it came by."""
import copy
import unittest

from lib.studio.geometry.blocking.blocking_sketch import block_text, panel_blocking
from lib.studio.geometry.blocking.car_track import LANE_M, car_spot
from lib.studio.geometry.blocking.street_cars import _spot, panel_view, street_place
from lib.studio.geometry.vehicles import car_body
from lib.studio.screenwriter.passes import environment_block


def street(name):
    return {'room_m': [20, 40], 'objects': [
        {'id': 'roadway', 'x': 0.5, 'y': 0.5, 'width_x': 0.5, 'depth_y': 1.0, 'height_m': 0.05},
        {'id': f'{name}-shop-facade', 'x': 0.97, 'y': 0.5, 'width_x': 0.06, 'depth_y': 1.0, 'height_m': 12},
        {'id': f'{name}-bank-facade', 'x': 0.03, 'y': 0.5, 'width_x': 0.06, 'depth_y': 1.0, 'height_m': 12}],
        'zones': [{'id': f'{name}-kerb', 'x': 0.2, 'y': 0.4}]}


ELM, OAK = street('elm'), street('oak')
REFS = {**{f'{p}-{v}': {'type': 'Outdoor', **({'anchor_points': a} if v == 'View-Primary' else {})}
           for p, a in (('Elm-Street', ELM), ('Oak-Street', OAK))
           for v in ('View-Primary', 'View-Opposite', 'View-Ortho-Primary', 'View-Ortho-Opposite')},
        'Taksi-Exterior': {'name': 'Taksi-Exterior', 'type': 'Vehicle', 'visual_desc': 'A yellow sedan taxi.'},
        **{f'Taksi{s}': {'name': f'Taksi{s}', 'type': 'Vehicle'} for s in car_body.INTERIOR_SUFFIXES}}


def drive(anchor=None, action='', seat='driver'):
    """A close-up of John at the wheel."""
    john = {'name': 'John', 'visual_ref': 'John', 'vehicle_position': seat, 'in_frame': True, 'position': 'in the car',
            **({'placement': {'anchor': anchor, 'relation': 'at'}} if anchor else {})}
    return {'scale': 'CU', 'location_references': ['Taksi-Interior-From-Entrance'], 'motion_action': action,
            'camera_position': 'on the dashboard', 'drama_requirements': {'shot_scale': 'CU'},
            'state': {'place': 'Taksi', 'actors': [john], 'must_show': ['John']}}


def afoot(place, anchor):
    """A wide street panel of Ann on foot."""
    ann = {'name': 'Ann', 'visual_ref': 'Ann', 'in_frame': True, 'position': f'standing at the [{anchor}]'}
    return {'scale': 'WS', 'location_references': [f'{place}-View-Primary'], 'state': {'place': place, 'actors': [ann]}}


def chase(*panels):
    return {'scene_id': 1, 'location': 'Elm-Street', 'panels': [p | {'panel_index': i} for i, p in enumerate(panels, 1)],
            'environment': {'kind': 'route', 'places': ['Elm-Street', 'Oak-Street', 'Taksi'],
                            'turns': [{'from': 'Elm-Street', 'to': 'Oak-Street', 'turn': 'left'}]}}


def streets(scene):
    return [street_place(scene, REFS.get, p) for p in scene['panels']]


def spot(scene, i, place, anchors):
    return _spot(scene['panels'][i], scene, REFS.get, place, anchors, 'lhd', 'Taksi')


class CarRouteTests(unittest.TestCase):
    def test_the_car_is_in_the_street_its_riders_are_placed_in(self):
        scene = chase(drive('elm-kerb'), drive(), drive('oak-kerb'), drive('roadway'), drive('elm-kerb'))
        self.assertEqual(streets(scene), ['Elm-Street', 'Elm-Street', 'Oak-Street', 'Oak-Street', 'Elm-Street'])
        self.assertEqual(streets(chase(drive(), afoot('Oak-Street', 'roadway'), drive())), ['Elm-Street', 'Oak-Street', 'Oak-Street'])

    def test_its_windows_change_at_the_corner(self):
        scene = chase(drive('elm-kerb', 'John drives on.'), drive('oak-kerb', 'John drives on.'))
        for p, shown, not_shown in zip(scene['panels'], ('Elm-Street', 'Oak-Street'), ('Oak-Street', 'Elm-Street')):
            b = panel_blocking(p, scene, REFS.get, '16:9')
            self.assertEqual(b.street.place, shown)
            self.assertNotIn(not_shown.lower()[:3] + '-', ' '.join(b.street.seen))
            self.assertIn(shown, block_text(b))

    def test_it_drives_away_from_the_corner_it_came_by(self):
        """The kerb is on the left: a car of a right-hand traffic keeps its own lane down the street all the same."""
        scene = chase(drive('elm-kerb'), drive('oak-kerb'), drive('elm-kerb'))
        out, there, back = spot(scene, 0, 'Elm-Street', ELM), spot(scene, 1, 'Oak-Street', OAK), spot(scene, 2, 'Elm-Street', ELM)
        self.assertEqual((out.x, out.yaw), (10 + LANE_M, 180))
        self.assertEqual((there.x, there.yaw), (10 + LANE_M, 180))
        self.assertEqual((back.x, back.yaw), (10 - LANE_M, 0))
        self.assertEqual(car_spot(scene['panels'][0], ELM, 'lhd', 'Taksi').yaw, 0)  # no route: by its anchor's side

    def test_a_car_round_the_corner_has_left_the_street(self):
        scene = chase(drive('elm-kerb'), drive('roadway', 'The taxi stops.'), afoot('Oak-Street', 'oak-kerb'),
                      afoot('Elm-Street', 'elm-kerb'))
        self.assertIsNone(spot(scene, 2, 'Oak-Street', OAK))  # parked in Elm Street, not here
        self.assertIsNotNone(spot(scene, 3, 'Elm-Street', ELM))
        scene = chase(drive('elm-kerb', 'The taxi turns left at the corner.'), drive('oak-kerb'), afoot('Elm-Street', 'elm-kerb'))
        self.assertIsNone(spot(scene, 2, 'Elm-Street', ELM))

    def test_a_car_panel_that_frames_no_rider_is_its_streets(self):
        out = drive('oak-kerb')
        out['state']['actors'][0]['in_frame'] = False
        out['state']['actors'].append(afoot('Oak-Street', 'oak-kerb')['state']['actors'][0])
        scene = chase(drive('elm-kerb'), {**out, 'scale': 'WS'})
        self.assertEqual(panel_view(scene['panels'][1], scene, REFS.get), 'Oak-Street-View-Primary')

    def test_a_wide_shot_from_the_roadway_has_the_car_in_its_street(self):
        scene = chase(drive('elm-kerb'), {**drive('oak-kerb'), 'scale': 'WS', 'camera_position': 'low, from the roadway'})
        b = panel_blocking(scene['panels'][1], scene, REFS.get, '16:9')
        self.assertEqual(b.location, 'Oak-Street')
        self.assertIn('Taksi-Exterior', [c[0] for c in b.carried])
        self.assertIn('Taksi', b.poses['John'].rides)

    def test_a_saved_panel_keeps_its_street(self):
        """The passes drop a rider's placement and annotate takes the anchors out of their text."""
        saved = drive()
        saved['location_references'].append('Oak-Street-View-Opposite')
        self.assertEqual(streets(chase(drive('elm-kerb'), saved)), ['Elm-Street', 'Oak-Street'])
        moved = copy.deepcopy(saved)
        moved['state']['props'] = [{'name': 'Taksi', 'position': 'at [elm-kerb]'}]
        scene = chase(drive('elm-kerb'), moved)
        self.assertEqual(streets(scene), ['Elm-Street', 'Elm-Street'])  # what the panel says now, before the stored view
        self.assertEqual(panel_blocking(scene['panels'][1], scene, REFS.get, '16:9').street.place, 'Elm-Street')

    def test_a_scene_that_goes_back_drives_to_its_only_corner(self):
        scene = {**chase(drive('oak-kerb')), 'location': 'Oak-Street'}
        self.assertEqual(spot(scene, 0, 'Oak-Street', OAK).yaw, 0)

    def test_the_passes_ask_for_the_cars_street(self):
        self.assertIn('a prop whose position names an anchor of the street it is in', environment_block(chase()))
