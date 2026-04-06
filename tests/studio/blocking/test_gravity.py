"""A panel out of normal gravity: its state says so, the placement, prompts and judge obey."""
import json
import unittest

from lib.core.prompts import GRAVITIES, place_physics
from lib.core.schemas import PANEL_STATE_SCHEMA
from lib.studio.geometry.blocking.annotation import annotate
from lib.studio.geometry.blocking.prompt_block import blocking_block
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from lib.studio.geometry.positions.positions import resolve
from lib.studio.screenwriter.passes import gravity_block
from tests.support import ROOT

ROOM = json.loads((ROOT / 'lib/studio/geometry/vehicle_templates/stairwell.json').read_text(encoding='utf-8'))['anchor_points']
CABIN = {'room_m': [4, 6], 'room_height_m': 2.4, 'objects': [], 'zones': [{'id': 'mid-deck', 'x': 0.5, 'y': 0.5}]}


def panel(gravity, height=0.0, anchor='mid-deck'):
    return {'panel_index': 2, 'scale': 'WS', 'location_references': ['Deck-View-From-Entrance'],
            'state': {'gravity': gravity, 'actors': [
                {'name': 'Frank', 'in_frame': True, 'position': f'at [{anchor}]', 'pose': 'standing',
                 'placement': {'anchor': anchor, 'relation': 'at', 'target': '', 'height_m': height, 'posture': 'standing'}}]}}


class GravityTests(unittest.TestCase):
    def test_every_panel_state_names_its_gravity(self):
        self.assertIn('gravity', PANEL_STATE_SCHEMA['required'])
        self.assertEqual(PANEL_STATE_SCHEMA['properties']['gravity']['enum'], list(GRAVITIES))

    def test_physics_follow_the_panel_and_the_place_wins_in_water_or_vacuum(self):
        self.assertIn('float', place_physics(gravity='weightless')[0])
        self.assertIn('pressed', place_physics(gravity='high-g')[0])
        self.assertEqual(place_physics(gravity='normal'), ('', ''))
        self.assertEqual(place_physics(False, 'vacuum', 'weightless'), place_physics(False, 'vacuum'))

    def test_annotate_hands_gravity_to_render_judge_and_video(self):
        refs = {'Deck-View-From-Entrance': {'type': 'Room', 'anchor_points': ROOM}}
        scene = {'location': 'Deck', 'panels': [panel('weightless'), panel('normal'), panel(None)]}
        annotate([scene], refs.get, '9:16')
        self.assertEqual([p.get('terrain') for p in scene['panels']],
                         [{'ground': True, 'medium': 'air', 'gravity': 'weightless'}, None, None])

    def test_a_floater_stays_under_the_ceiling(self):
        self.assertAlmostEqual(resolve(panel('weightless', 0.4), CABIN)['Frank'].floor_m, 0.4)
        self.assertLess(resolve(panel('weightless', 1.5), CABIN)['Frank'].head_z, 2.4)
        self.assertAlmostEqual(resolve(panel('normal', 1.5), CABIN)['Frank'].floor_m, 1.5)

    def test_a_spacewalk_has_no_ceiling(self):
        orbit = {k: v for k, v in CABIN.items() if k != 'room_height_m'}
        self.assertAlmostEqual(resolve(panel('weightless', 5.0), orbit)['Frank'].floor_m, 5.0)

    def test_the_blocking_reads_its_mannequins_as_floating(self):
        refs = {'Deck-View-From-Entrance': {'type': 'Room', 'anchor_points': ROOM}}
        for gravity, said in (('weightless', True), ('normal', False), ('high-g', False)):
            b = panel_blocking(panel(gravity, anchor='floor-landing'), {'location': 'Deck'}, refs.get)
            self.assertEqual('Gravity: weightless' in blocking_block(b), said, gravity)

    def test_passes_2_and_3_get_the_panels_it_holds_for(self):
        states = {'panels': [{'panel_index': i, 'state': {'gravity': g}} for i, g in
                             enumerate(('high-g', 'weightless', 'weightless', 'normal'), 1)]}
        block = gravity_block(states)
        self.assertIn('P1: High G', block)
        self.assertIn('P2, P3: Weightless', block)
        self.assertNotIn('P4', block)
        self.assertEqual(gravity_block({'panels': [{'panel_index': 1, 'state': {}}]}), '')
