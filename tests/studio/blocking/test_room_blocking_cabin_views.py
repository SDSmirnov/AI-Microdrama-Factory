"""Room blocking cabin views behavior."""
import unittest


def _cabin_refs(room_m: list, template: str = '') -> dict:
    """Two transverse benches across a 3.1 m aisle, facing each other, in a cabin entered at y=0."""
    anchors = {'room_m': room_m, 'zones': [{'id': 'aisle-center', 'label': 'Aisle', 'x': 0.5, 'y': 0.5}], 'objects': [
        {'id': 'far-bench', 'label': 'Bench', 'x': 0.25, 'y': 0.55, 'z': 0.1, 'width_x': 0.4, 'depth_y': 0.03,
         'facing_degrees_y': 0},
        {'id': 'near-bench', 'label': 'Bench', 'x': 0.25, 'y': 0.45, 'z': 0.1, 'width_x': 0.4, 'depth_y': 0.03,
         'facing_degrees_y': 180}]}
    views = ('View-From-Entrance', 'View-To-Entrance', 'View-From-Left-Wall', 'View-From-Right-Wall',
             'View-Center-To-Far', 'View-Center-To-Entrance')
    refs = {f'Cabin-{v}': {'name': f'Cabin-{v}', 'type': 'Room'} for v in views}
    refs['Cabin-View-From-Entrance'].update(anchor_points=anchors, template=template)
    return refs


def _bench_pair(view: str) -> dict:
    def sit(name, side):
        return {'name': name, 'in_frame': True, 'visual_ref': name, 'position': f'seated on the {side} of [far-bench]',
                'placement': {'anchor': 'far-bench', 'relation': side, 'target': '', 'distance_m': 0,
                              'posture': 'seated'}}
    return {'panel_index': 1, 'scale': 'MS', 'location_references': [f'Cabin-{view}'],
            'drama_requirements': {'shot_scale': 'MS', 'focus_priority': {'primary_target': 'Dima'}},
            'state': {'actors': [sit('Dima', 'left-of'), sit('Kolya', 'right-of')]}}


class CabinViewTests(unittest.TestCase):
    """S2: the carriage was cut between its two side walls; films shoot a carriage or an airliner end to end."""

    def test_a_side_wall_view_in_a_vehicle_cabin_turns_to_an_end_view(self):
        from lib.studio.geometry.blocking.view_choice import SIDE_VIEWS
        from lib.studio.geometry.blocking.room_blocking import panel_blocking
        b = panel_blocking(_bench_pair('View-From-Left-Wall'), None, _cabin_refs([3.1, 16.75], 'commuter-carriage').get)
        self.assertNotIn(b.suffix, SIDE_VIEWS)
        self.assertIn(b.suffix, ('View-From-Entrance', 'View-Center-To-Far'))  # the far bench faces the entrance

    def test_a_long_room_is_axial_and_a_square_room_keeps_its_side_views(self):
        from lib.studio.geometry.blocking.view_choice import axial, usable_views
        self.assertTrue(axial('Cabin', _cabin_refs([3.0, 8.0]).get))
        square = _cabin_refs([5.0, 4.0]).get
        self.assertFalse(axial('Cabin', square))
        self.assertIn('View-From-Left-Wall', usable_views('Cabin', 'View-From-Entrance', square))
