"""Pass 2 reads one description per place code picks the views of; a panel with no computed view takes the truth view."""
import unittest

from lib.studio.screenwriter.passes import _pass2_visual

ANCHORS = {'room_m': [6, 8], 'objects': [{'id': 'bar', 'x': 0.5, 'y': 0.9}], 'zones': []}
REFS = {'Cafe-View-From-Entrance': {'type': 'Room', 'visual_desc': 'the bar ahead', 'anchor_points': ANCHORS},
        'Cafe-View-To-Entrance': {'type': 'Room', 'visual_desc': 'the door behind'},
        'Yard-View-Primary': {'type': 'Outdoor', 'visual_desc': 'a yard without anchors'},
        'Yard-View-Opposite': {'type': 'Outdoor', 'visual_desc': 'its gate'},
        'Cab-Exterior': {'type': 'Vehicle', 'visual_desc': 'a yellow cab'}}
TRAIN = {'Train-View-From-Entrance': {'type': 'Room', 'visual_desc': 'the aisle', 'anchor_points': ANCHORS},
         'Train-Exterior': {'type': 'Vehicle', 'visual_desc': 'a green train'}}


class Pass2ViewsTests(unittest.TestCase):
    def prompt(self, p1b, refs=REFS):
        seen = []

        class Llm:
            def make_json(self, prompt, schema):
                seen.append(prompt)
                return {'panels': [{'panel_index': 1}]}

        _pass2_visual({'location': 'Cafe', 'panel_count': 1}, {'panels': [{'panel_index': 1, 'scale': 'WS'}]},
                      {'panels': [{'panel_index': 1, 'state': {'actors': []}}]}, {}, {}, Llm(), refs,
                      {n: i['anchor_points'] for n, i in refs.items() if 'anchor_points' in i}, p1b_result=p1b)
        return seen[0]

    def test_a_place_with_anchors_is_its_truth_view_and_so_is_an_empty_shot(self):
        p1b = {'panels': [{'panel_index': 1}]}
        prompt = self.prompt(p1b)
        self.assertIn('the bar ahead', prompt)
        self.assertNotIn('Cafe-View-To-Entrance', prompt)
        self.assertEqual(p1b['panels'][0]['location_references'], ['Cafe-View-From-Entrance'])
        for kept in ('its gate', 'a yellow cab'):  # no anchors, a vehicle: Pass 2 still picks
            self.assertIn(kept, prompt)

    def test_without_pass_1b_every_view_is_listed(self):
        prompt = self.prompt(None)
        self.assertIn('the door behind', prompt)
        self.assertIn('"Cafe-View-To-Entrance"', prompt)

    def test_a_walk_in_vehicle_keeps_its_exterior(self):
        p1b = {'panels': [{'panel_index': 1}]}
        self.assertIn('a green train', self.prompt(p1b, TRAIN))
        self.assertNotIn('location_references', p1b['panels'][0])  # inside or outside: Pass 2 picks
