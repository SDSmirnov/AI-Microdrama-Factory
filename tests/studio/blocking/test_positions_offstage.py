"""Positions offstage behavior."""
import unittest
from lib.studio.geometry.blocking.annotation import annotate
from lib.studio.qa.panel_lint import _FLUIDS
from lib.studio.geometry.positions.positions import resolve, spatial_conflicts
from lib.studio.geometry.positions.spatial_claims import _OFFSTAGE
from tests.support import placement_actor as actor, placement_panel as panel


class OffstageAndFluidTests(unittest.TestCase):
    def test_the_hallway_side_of_a_door_is_out_of_the_room(self):
        self.assertTrue(_OFFSTAGE.search('on the hallway side of [exit-door], 0.5 m out from [exit-door]'))
        self.assertFalse(_OFFSTAGE.search('on the far side of [leather-sofa]'))

    def test_tear_film_is_a_fluid_a_single_tear_is_not(self):
        self.assertTrue(_FLUIDS.search('tear film standing on the lower lids'))
        self.assertFalse(_FLUIDS.search('a single tear on her cheek'))


class ShutOutTests(unittest.TestCase):
    """Prize-v2 S5P1: the killers outside the church's closed doors stood in its aisle, over the man they hunted."""

    def nave(self, leaf='closed', **extra):
        return {'room_m': [8, 15], 'indoor': True, 'zones': [{'id': 'aisle-zone', 'x': 0.5, 'y': 0.07}], 'objects': [
            {'id': 'front-door', 'label': 'Front door', 'category': 'door', 'x': 0.5, 'y': 0.0, 'width_x': 0.2,
             'depth_y': 0.01, 'height_m': 2.2, 'leaf_state': leaf}], **extra}

    def placed(self, anchors, anchor='front-door', relation='behind'):
        boz = actor('Boz', anchor, relation, position='at [aisle-zone], outside [front-door]')
        self.panel = panel(boz, ref='Nave-View-From-Entrance')
        self.panel['state']['must_show'] = ['Boz']
        return 'Boz' in resolve(self.panel, anchors)

    def test_behind_a_closed_door_is_not_in_the_room(self):
        self.assertFalse(self.placed(self.nave()))
        self.assertIn('stands outside the place', spatial_conflicts(self.panel, self.nave())[0][1])

    def test_an_open_door_a_street_or_a_spot_of_the_place_keeps_them(self):
        self.assertTrue(self.placed(self.nave('open')))
        self.assertTrue(self.placed(self.nave(indoor=False)))
        self.assertTrue(self.placed(self.nave(), 'aisle-zone', 'at'))

    def test_whoever_is_left_out_loses_the_in_frame_flag_and_the_picture_a_crowd_keeps_them(self):
        """Prize-v2 S5P4: the gunmen's pictures went to a shot of the altar whose motion said they are off-frame."""
        refs = {'Nave-View-From-Entrance': {'type': 'Room', 'anchor_points': self.nave()},
                **{n: {'type': 'Character'} for n in ('Raeder', 'Boz', 'Audience')}}
        crowd = {**actor('Audience'), 'placement': None, 'position': 'seated all round, beyond [aisle-zone]'}
        p = panel(actor('Raeder', 'aisle-zone'), actor('Boz', 'front-door', 'behind', position='outside [front-door]'), crowd,
                  ref='Nave-View-From-Entrance', references=['Raeder', 'Boz', 'Audience'])
        p['state']['must_show'] = ['Raeder']
        annotate([{'scene_id': 1, 'panels': [p]}], refs.get)
        self.assertEqual({a['name']: a['in_frame'] for a in p['state']['actors']},
                         {'Raeder': True, 'Boz': False, 'Audience': True})
        self.assertEqual(p['references'], ['Raeder', 'Audience'])
