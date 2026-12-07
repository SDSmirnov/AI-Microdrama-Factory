"""Terrain: an Outdoor place with no ground (open sky, space, open water) or another medium (water, vacuum)."""
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.animation import prompt_builder
from lib.core.prompts import place_physics
from lib.studio import bible_casting, ledger, room_qa
from lib.studio.blocking import sun_line
from lib.studio.screenwriter.passes import terrain_block

SPACE = {'ground': False, 'medium': 'vacuum'}


class PhysicsTests(unittest.TestCase):
    def test_ground_under_air_says_nothing(self):
        self.assertEqual(('', ''), place_physics())
        self.assertEqual(('', ''), place_physics(True, 'air'))

    def test_each_medium_has_its_motion_and_sound(self):
        motion, sound = place_physics(**SPACE)
        self.assertIn('no gravity', motion)
        self.assertIn('no sound', sound.lower())
        self.assertIn('Under water', place_physics(True, 'water')[1])
        self.assertEqual('', place_physics(False, 'air')[1])

    def test_terrain_reads_the_view_card_else_the_place_truth(self):
        cards = {'Orbit-View-Primary': SPACE, 'Reef-View-Opposite': {'ground': True, 'medium': 'lava'}}
        self.assertEqual((False, 'vacuum'), ledger.terrain('Orbit-View-Opposite', cards.get))
        self.assertEqual((False, 'vacuum'), ledger.terrain('Orbit', cards.get))
        self.assertEqual((True, 'air'), ledger.terrain('Reef-View-Opposite', cards.get))  # unknown medium
        self.assertEqual((True, 'air'), ledger.terrain('', cards.get))


class SunTests(unittest.TestCase):
    def test_no_sun_under_water_black_shadows_in_vacuum(self):
        self.assertEqual('', sun_line((0, 1), 'bright noon', medium='water'))
        self.assertIn('pitch black', sun_line((0, 1), 'bright noon', medium='vacuum'))
        self.assertNotIn('pitch black', sun_line((0, 1), 'bright noon'))


class CastingTests(unittest.TestCase):
    def test_one_terrain_per_place(self):
        self.assertEqual({'ground': True, 'medium': 'air'}, bible_casting.terrain_of({}, {'ground': 'no'}))
        self.assertEqual({'ground': False, 'medium': 'air'},
                         bible_casting.terrain_of({}, {'ground': False, 'medium': 'plasma'}, SPACE))

    def _project(self, tmp, cards):
        return SimpleNamespace(character_info={n: dict(c) for n, c in cards.items()}, ref_dir=Path(tmp))

    def _planned(self, *names):
        e = {'type': 'Outdoor', 'ref_name': 'Orbit', 'key': 'orbit'}
        return [(e, SimpleNamespace(name=n)) for n in names]

    def test_backfill_takes_a_sibling_view_without_a_call(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = self._project(tmp, {'Orbit-View-Primary': SPACE, 'Orbit-View-Opposite': {}})
            llm = mock.Mock()
            self.assertEqual(['Orbit'], bible_casting._backfill_terrain(
                {}, self._planned('Orbit-View-Primary', 'Orbit-View-Opposite'), llm, project))
            llm.make_json.assert_not_called()
            self.assertFalse(project.character_info['Orbit-View-Opposite']['ground'])

    def test_backfill_asks_once_and_survives_a_failed_call(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(bible_casting, 'entity_block', return_value=''):
            project = self._project(tmp, {'Orbit-View-Primary': {}, 'Orbit-View-Opposite': {}})
            llm = mock.Mock()
            llm.make_json.return_value = {'places': [{'name': 'orbit', 'ground': False, 'medium': 'vacuum'}]}
            bible_casting._backfill_terrain({}, self._planned('Orbit-View-Primary', 'Orbit-View-Opposite'), llm, project)
            self.assertEqual(1, llm.make_json.call_count)
            self.assertEqual('vacuum', project.character_info['Orbit-View-Opposite']['medium'])

            project = self._project(tmp, {'Orbit-View-Primary': {}})
            llm.make_json.side_effect = RuntimeError('down')
            self.assertEqual([], bible_casting._backfill_terrain({}, self._planned('Orbit-View-Primary'), llm, project))
            self.assertNotIn('ground', project.character_info['Orbit-View-Primary'])


class RoomViewsTests(unittest.TestCase):
    def test_a_place_with_no_ground_needs_no_anchors(self):
        cards = {'Orbit-View-Primary': {'type': 'Outdoor', **SPACE}, 'Yard-View-Primary': {'type': 'Outdoor'}}
        with tempfile.TemporaryDirectory() as tmp:
            project = SimpleNamespace(character_info=cards, ref_dir=Path(tmp))
            self.assertEqual(['Yard-View-Primary'], room_qa.places_without_anchors(project))


class PromptTests(unittest.TestCase):
    panel = {'terrain': SPACE, 'motion_prompt': 'She drifts toward the hatch.', 'visual_start': 'MS',
             'state': {'actors': [{'name': 'Meta', 'in_frame': True}]}}

    def test_video_physics_follow_the_place(self):
        self.assertIn('no gravity', prompt_builder._physics_rules(self.panel))
        self.assertNotIn('Nothing floats', prompt_builder._physics_rules(self.panel))
        self.assertIn('Nothing floats', prompt_builder._physics_rules({**self.panel, 'terrain': None}))
        simple = prompt_builder.simple_video_prompt(self.panel, '')
        self.assertIn('no gravity', simple)
        self.assertIn('Vacuum carries no sound', simple)

    def test_pass3_gets_each_place_that_is_not_ground_under_air(self):
        cards = {'Orbit-View-Primary': SPACE, 'Hull-View-From-Entrance': {'type': 'Room'}}
        spec = {'location': 'Hull', 'environment': {'kind': 'area', 'places': ['Hull', 'Orbit']}}
        block = terrain_block(spec, cards)
        self.assertIn('Orbit: Open space', block)
        self.assertNotIn('Hull:', block)
        self.assertEqual('', terrain_block({'location': 'Hull'}, cards))


if __name__ == '__main__':
    unittest.main()
