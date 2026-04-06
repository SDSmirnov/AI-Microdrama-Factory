"""Positions seat choice behavior."""
import unittest
from lib.studio.geometry.positions.positions import resolve
from lib.studio.geometry.blocking.camera_rig import _axis_flipped
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from tests.support import ROOM_VIEWS, placement_actor as actor, placement_panel as panel


# The cargo hold of Hepin-7, cut down: Chen's chair at the far-wall desk, Guo's case to his right.
HOLD = {'room_m': [6, 8], 'room_height_m': 3, 'objects': [
    {'id': 'far-wall-workstation-desk', 'label': 'Workstation desk', 'x': 0.5, 'y': 0.94, 'width_x': 0.3,
     'depth_y': 0.08, 'height_m': 0.75, 'facing_degrees_y': 0},
    {'id': 'operator-chair', 'label': 'Operator chair', 'x': 0.5, 'y': 0.81, 'width_x': 0.08, 'depth_y': 0.06,
     'height_m': 0.82, 'facing_degrees_y': 180},
    {'id': 'seat-case', 'label': 'Improvised seat case', 'x': 0.63, 'y': 0.81, 'width_x': 0.08, 'depth_y': 0.05,
     'height_m': 0.45, 'facing_degrees_y': 180}],
    'zones': [{'id': 'entrance-threshold', 'x': 0.5, 'y': 0.06}, {'id': 'workstation-floor-zone', 'x': 0.5, 'y': 0.72}]}


HOLD_REFS = {f'Hold-{v}': {'type': 'Room', **({'anchor_points': HOLD} if v == 'View-From-Entrance' else {})}
             for v in ROOM_VIEWS}


CHAIR = {'anchor': 'operator-chair', 'relation': 'on', 'posture': 'seated'}


def chen(gaze='', **extra):
    a = actor('Chen', gaze=gaze, posture='seated', position='seated on [operator-chair] facing the desk', **extra)
    a['placement'] = {**a['placement'], **CHAIR}
    return a


def guo(gaze=''):
    a = actor('Guo', 'workstation-floor-zone', gaze=gaze, posture='seated',
              position='seated on [seat-case] at [workstation-floor-zone], 0.8m to the right of Chen')
    return a


def shot(*actors, scale='ECU', primary='Checklist', props=(), **extra):
    p = panel(*actors, ref='Hold-View-From-Entrance', scale=scale, drama_requirements={
        'shot_scale': scale, 'focus_priority': {'primary_target': primary, 'secondary_target': None}}, **extra)
    p['state']['props'] = list(props)
    return p



class NamedSeatTests(unittest.TestCase):
    def test_lying_between_two_benches_is_on_neither(self):
        nave = {'room_m': [8, 15], 'zones': [{'id': 'aisle-zone', 'x': 0.5, 'y': 0.85}], 'objects': [
            {'id': f'{side}-kneeler', 'label': 'Kneeler bench', 'category': 'bench', 'x': x, 'y': 0.82, 'width_x': 0.15,
             'depth_y': 0.04, 'height_m': 0.5} for side, x in (('left', 0.28), ('right', 0.72))]}

        def anchor(position):
            who = actor('Raeder', 'aisle-zone', posture='lying', position=position)
            return resolve(panel(who, ref='Nave-View-From-Entrance'), nave)['Raeder'].anchor
        self.assertEqual(anchor('at [aisle-zone], between [left-kneeler] and [right-kneeler]'), 'aisle-zone')
        self.assertEqual(anchor('lying on [right-kneeler] at [aisle-zone]'), 'right-kneeler')


class SeatingTests(unittest.TestCase):
    def test_a_seated_zone_placement_takes_the_seat_the_position_names(self):
        """S2: Guo placed at the floor zone sat straight behind Chen, on one line with him."""
        poses = resolve(shot(chen(), guo(), scale='MS'), HOLD)
        self.assertAlmostEqual(poses['Guo'].x, 0.63, places=2)
        self.assertEqual(poses['Guo'].anchor, 'seat-case')

    def test_a_dialogue_pair_keeps_its_side_of_the_line(self):
        """S2P4/P5: left-wall then right-wall camera swapped Chen and Guo across the frame."""
        for view in ('View-From-Left-Wall', 'View-From-Right-Wall', 'View-From-Entrance'):
            p = shot(chen('Guo'), guo('Chen'), scale='MS', primary='Guo')
            p['location_references'] = [f'Hold-{view}']
            b = panel_blocking(p, None, HOLD_REFS.get, '16:9')
            self.assertFalse(_axis_flipped(b.camera, 'Chen', 'Guo', b.poses, b.room_m), view)
