"""The middle of a room holds nothing tall and wide (furnishing_rules.OPEN_CENTER)."""
import unittest

from lib.studio.artist import room_detail
from lib.studio.geometry.rooms.furnishing_rules import OPEN_CENTER, center_issues
from lib.studio.geometry.rooms.plan_issues import validate_plan
from lib.studio.geometry.rooms.room_plan import PLAN_RULES
from lib.studio.geometry.rooms.room_sketch import build_sketch_spec

ROOM_M = [6, 8]


def flagged(id, height, x=0.5, y=0.5, size=(1.6, 0.4), said='', room='Office, 6 x 8 m', view='Office-View-From-Entrance'):
    anchors = {'room_m': ROOM_M, 'room_height_m': 3, 'objects': [
        {'id': id, 'label': id.replace('-', ' '), 'x': x, 'y': y, 'z': height / 6, 'width_x': size[0] / ROOM_M[0],
         'depth_y': size[1] / ROOM_M[1], 'height_m': height, 'facing_degrees_y': 0, 'placement': 'floor'}]}
    vocabulary = [{'id': 'room', 'kind': 'room-wide', 'description': room}, {'id': id, 'kind': 'object', 'description': said}]
    return any('stands in the middle' in i for i in validate_plan(anchors, build_sketch_spec(anchors, [view], {}), vocabulary))


class OpenCenterTests(unittest.TestCase):
    def test_a_tall_wide_box_in_the_middle_fails(self):
        for id in ('oak-bookcase', 'filing-cabinet', 'crate-stack'):
            self.assertTrue(flagged(id, 2.0), id)

    def test_waist_high_narrow_or_at_a_wall_passes(self):
        self.assertFalse(flagged('oak-bookcase', 1.0))
        self.assertFalse(flagged('oak-bookcase', 2.0, size=(0.5, 0.4)))
        self.assertFalse(flagged('oak-bookcase', 2.0, y=0.97))

    def test_a_desk_and_the_buildings_own_parts_pass(self):
        for id in ('office-desk', 'marble-column', 'corner-sofa'):
            self.assertFalse(flagged(id, 1.3, size=(1.2, 1.2)), id)

    def test_shop_shelving_and_what_the_room_is_built_round_pass(self):
        self.assertFalse(flagged('gondola-shelf', 1.8, room='Corner drugstore, 6 x 8 m'))
        self.assertFalse(flagged('gondola-shelf', 1.8, view='Corner-Drugstore-View-From-Entrance'))
        self.assertTrue(flagged('oak-bookcase', 2.0, room='Office, 6 x 8 m; its shelves hold ledgers'))
        self.assertFalse(flagged('steam-turbine', 2.0, said='The turbine in the centre of the floor.'))
        self.assertTrue(flagged('oak-bookcase', 2.0, said='A bookcase in the centre of the floor.'))

    def test_the_vocabulary_is_told_before_the_plan(self):
        def issues(said, room='Office'):
            return center_issues([{'id': 'oak-bookcase', 'kind': 'object', 'description': said}], room)
        self.assertEqual(len(issues('Tall bookcase in the middle of the room.')), 1)
        self.assertEqual(issues('Tall bookcase against the left wall, near the middle of the room.'), [])
        self.assertEqual(issues('Low bookcase in the middle of the room.'), [])
        self.assertEqual(issues('Tall bookcase in the middle of the room.', 'Town library'), [])

    def test_a_vocabulary_that_breaks_it_goes_back_to_its_critique(self):
        prompts, bookcase = [], {'id': 'oak-bookcase', 'kind': 'object', 'description': 'In the middle of the room.'}

        class LLM:
            def make_json(self, prompt, schema):
                prompts.append(prompt)
                return {'named_positions': [bookcase]}

        views = {'View-From-Entrance': {'visual_desc': 'An office 3 m wide and 4 m deep.'}}
        room_detail._build_vocabulary(LLM(), 'Office', 'text', views, None, set(), set())
        self.assertIn('oak-bookcase stands in the middle of the room', prompts[-1])

    def test_the_plan_and_the_vocabulary_prompts_state_it(self):
        self.assertIn(OPEN_CENTER, PLAN_RULES)
        self.assertIn(OPEN_CENTER, room_detail._build_vocabulary_prompt('Office', 'text', {}))
