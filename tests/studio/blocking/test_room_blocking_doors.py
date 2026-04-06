"""Room blocking doors behavior."""
import unittest
from lib.studio.geometry.blocking.prompt_block import blocking_block
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from lib.studio.geometry.blocking.sketch_specs import sketch_spec
from tests.support import ROOM_VIEWS, placement_actor as actor, placement_panel as panel


# The hall: everything on its axis, the staircase rising toward the far wall.
HALL = {'room_m': [12, 15], 'room_height_m': 8, 'objects': [
    {'id': 'grand-staircase', 'label': 'Grand Staircase', 'x': 0.5, 'y': 0.65, 'width_x': 0.25, 'depth_y': 0.5,
     'height_m': 2.7, 'facing_degrees_y': 0}],
    'zones': [{'id': 'entrance-threshold', 'x': 0.5, 'y': 0.1}, {'id': 'hall-centre', 'x': 0.5, 'y': 0.367},
              {'id': 'ceremonial-path', 'x': 0.5, 'y': 0.25}]}


HALL_REFS = {f'Hall-{v}': {'type': 'Room', **({'anchor_points': HALL} if v == 'View-From-Entrance' else {})}
             for v in ROOM_VIEWS}


class DoorStateTests(unittest.TestCase):
    """Run 2 S2 P6-P7: views show the doors open; the sealed-doors panels copied the daylight doorway."""

    def setUp(self):
        doors = {'id': 'inner-double-doors', 'label': 'Inner Double Doors', 'x': 0.5, 'y': 0.0, 'z': 0.2,
                 'width_x': 0.167, 'depth_y': 0.067, 'height_m': 3, 'facing_degrees_y': 0, 'opens': 'double-inward',
                 'leaf_state': 'open'}
        self.refs = {**HALL_REFS, 'Hall-View-From-Entrance': {'type': 'Room', 'anchor_points': {
            **HALL, 'objects': [*HALL['objects'], doors]}}}

    def bride(self, door_position):
        p = panel(actor('Bride', 'hall-centre'), ref='Hall-View-Center-To-Entrance')
        p['state']['props'] = [{'name': 'Double-Doors', 'position': door_position}]
        return p

    def test_sealed_doors_override_the_open_establishing_look(self):
        from lib.studio.geometry.blocking.place_lines import place_block
        p = self.bride('sealed flush across the [inner-double-doors] opening')
        b = panel_blocking(p, None, self.refs.get)
        self.assertEqual(b.doors, (('inner-double-doors', 'closed'),))
        self.assertIn('Door [inner-double-doors] is closed in this shot', blocking_block(b))
        door = next(o for o in sketch_spec(b)['objects'] if o.get('id') == 'inner-double-doors')
        self.assertEqual(door['leaf_state'], 'closed')
        self.assertIn('is closed', place_block(p, None, self.refs.get))

    def test_a_door_as_the_views_show_it_or_unclear_changes_nothing(self):
        for text in ('both leaves swung open into the hall', 'was open, now slammed shut', 'the bare doorway'):
            with self.subTest(text=text):
                self.assertEqual(panel_blocking(self.bride(text), None, self.refs.get).doors, ())

    def test_a_door_key_is_no_door(self):
        p = self.bride('')
        p['state']['props'] = [{'name': 'Inner-Double-Doors-Key', 'position': 'locked in the drawer'}]
        self.assertEqual(panel_blocking(p, None, self.refs.get).doors, ())
