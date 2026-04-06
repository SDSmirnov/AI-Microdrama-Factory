"""Room blocking facade behavior."""
import unittest
from lib.studio.geometry.blocking.room_blocking import (
    panel_blocking,
)
from tests.support import PORTICO, placement_actor as actor, placement_panel as panel, portico_refs


class FacadeTests(unittest.TestCase):
    """Run 2 S1 P8: 'behind the doors' put the Groom inside the facade; the sketch was a grey frame."""

    def test_nobody_stands_inside_a_facade(self):
        from lib.studio.geometry.blocking.in_frame import _seen
        anchors = {**PORTICO, 'objects': [
            *PORTICO['objects'],
            {'id': 'mansion-main-facade', 'label': 'Mansion Main Facade', 'x': 0.5, 'y': 0.99, 'z': 0.5,
             'width_x': 0.56, 'depth_y': 0.02, 'height_m': 14},
            {'id': 'mansion-entrance-double-doors', 'label': 'Mansion Entrance Double Doors', 'x': 0.5, 'y': 0.985,
             'z': 0.19, 'width_x': 0.05, 'depth_y': 0.01, 'height_m': 4.2, 'facing_degrees_y': 0,
             'opens': 'double-inward', 'leaf_state': 'folded'}]}
        p = panel(actor('Groom', 'mansion-entrance-double-doors', 'behind', distance=0.5), ref='Portico-View-Primary',
                  scale='CU', drama_requirements={'focus_priority': {'primary_target': 'Groom'}})
        b = panel_blocking(p, None, portico_refs(anchors).get)
        self.assertLess(b.poses['Groom'].y * 35, 0.98 * 35)  # the facade's front face
        self.assertEqual(_seen(b.camera, b.poses, ['Groom'], b.room_m), 1)

    def test_whole_room_cladding_is_no_wall(self):
        from lib.studio.geometry.positions.room_solids import solids
        cladding = {'objects': [{'id': 'wall-wood-panels', 'label': 'Wall Wood Panels', 'x': 0.5, 'y': 0.5,
                                 'width_x': 1.0, 'depth_y': 1.0}]}
        self.assertEqual(solids(cladding, (12, 15)), [])
