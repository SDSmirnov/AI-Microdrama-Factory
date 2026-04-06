"""Episodes ref scope behavior."""
import unittest
from lib.studio.screenwriter import episodes


class SceneRefScope(unittest.TestCase):
    REFS = {
        'Anna': {'type': 'Character'},
        'black-cane': {'type': 'Object'},
        'Babka-Izba-Interior-View-From-Entrance': {'type': 'Room', 'anchor_points': {'zones': [1]}},
        'Babka-Izba-Interior-View-To-Entrance': {'type': 'Room'},
        'Bank-Hall-View-From-Entrance': {'type': 'Room', 'anchor_points': {'zones': [1]}},
        'Village-Street-View-Primary': {'type': 'Outdoor'},
    }

    def test_location_named_only_in_instructions_survives(self):
        scoped = episodes._scope_refs_to_scene(
            self.REFS, 'Village-Street-View-Primary P4 [escalation | MS | Bank-Hall-View-From-Entrance]: ...')
        self.assertIn('Bank-Hall-View-From-Entrance', scoped)
        self.assertNotIn('Babka-Izba-Interior-View-From-Entrance', scoped)

    def test_only_the_scene_location_survives(self):
        scoped = episodes._scope_refs_to_scene(self.REFS, "Babka's izba, night")
        self.assertEqual(
            set(scoped),
            {'Anna', 'black-cane', 'Babka-Izba-Interior-View-From-Entrance', 'Babka-Izba-Interior-View-To-Entrance'},
        )
        self.assertEqual(list(episodes._get_location_anchors(scoped)), ['Babka-Izba-Interior-View-From-Entrance'])

    def test_two_named_locations_both_survive(self):
        scoped = episodes._scope_refs_to_scene(self.REFS, 'Village street, then the bank hall')
        self.assertIn('Village-Street-View-Primary', scoped)
        self.assertIn('Bank-Hall-View-From-Entrance', scoped)
        self.assertNotIn('Babka-Izba-Interior-View-From-Entrance', scoped)

    def test_no_match_keeps_everything(self):
        for location in ('Изба бабки, ночь', '', 'A rooftop'):
            self.assertIs(episodes._scope_refs_to_scene(self.REFS, location), self.REFS, location)

    def test_partial_name_match_does_not_scope(self):
        refs = {'Law-Office-View-From-Entrance': {'type': 'Room'}, 'Mikhail-Cabinet-View-From-Entrance': {'type': 'Room'}}
        self.assertIs(episodes._scope_refs_to_scene(refs, "Detective's office"), refs)

    def test_generic_word_alone_does_not_match(self):
        refs = {'Living-Room-View-From-Entrance': {'type': 'Room'}, 'Interrogation-Room-View-From-Entrance': {'type': 'Room'}}
        self.assertEqual(list(episodes._scope_refs_to_scene(refs, 'Interrogation room')),
                         ['Interrogation-Room-View-From-Entrance'])
