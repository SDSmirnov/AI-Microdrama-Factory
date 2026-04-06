"""Positions street behavior."""
import unittest


class SevensSeventhRunTests(unittest.TestCase):
    """Sevens.07's last screenplay: facades facing along the street, plain-word anchors, cab riders as cargo."""

    def test_a_facade_flush_with_a_side_faces_into_the_street(self):
        from lib.studio.geometry.positions.room_solids import _flush_side
        self.assertEqual(_flush_side({'x': 1.0, 'y': 0.3, 'width_x': 0.01, 'depth_y': 0.2, 'facing_degrees_y': 180}),
                         (-1, 0))
        self.assertEqual(_flush_side({'x': 0.0, 'y': 0.3, 'width_x': 0.01, 'depth_y': 0.2}), (1, 0))
        self.assertIsNone(_flush_side({'x': 0.5, 'y': 0.5, 'width_x': 0.1, 'depth_y': 0.1}))

    def test_an_anchor_said_in_words_is_found(self):
        from lib.studio.geometry.positions.spatial_claims import _BACK_TO, _said
        anchors = {'objects': [{'id': 'right-facade-01-cafe'}, {'id': 'right-facade-01b-cafe-gap'},
                               {'id': 'janets-table'}, {'id': 'curb-table'}]}
        said = lambda text: (_said(_BACK_TO.search(text), anchors) or {}).get('id')
        self.assertEqual(said('seated at [janets-table] against the cafe facade, facing the sidewalk'),
                         'right-facade-01-cafe')
        self.assertIsNone(said('her back to the table'))  # one word: any table

    def test_cab_riders_stowed_as_cargo_take_the_kerb_seats(self):
        from lib.studio.geometry.vehicles.car_drivers import seated_riders
        refs = {'Cab-Exterior': {'type': 'Vehicle'}, 'Stan': {'type': 'Character'}, 'Jan': {'type': 'Character'}}
        state = [{'character': 'Stan', 'vehicle_position': 'cargo'}, {'character': 'Jan', 'vehicle_position': 'cargo'},
                 {'character': 'Cab-Driver', 'vehicle_position': 'driver'}]
        self.assertEqual(seated_riders(state, refs, 'They ride home.', 'Cab'), ['Stan', 'Jan'])
        self.assertEqual([i['vehicle_position'] for i in state], ['rear-right', 'rear-left', 'driver'])
        stowed = [{'character': 'Stan', 'vehicle_position': 'trunk'}]
        self.assertEqual(seated_riders(stowed, refs, 'Stan is bound in the trunk.', 'Cab'), [])
        self.assertEqual(seated_riders([{'character': 'Stan', 'vehicle_position': 'cargo'}], refs, '', 'Street'), [])
