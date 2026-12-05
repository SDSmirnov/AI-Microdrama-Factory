"""Car interior views share the car shots' cameras, and a ref cast with another view camera is stale."""
import unittest

from lib.studio.artist.view_catalog import _ROOM_VIEWS, _VEHICLE_VIEWS
from lib.studio.bible_casting import _LEGACY_CAMERA, Slot, cast_camera

VEHICLE = dict(_VEHICLE_VIEWS)


def slot(view: str) -> Slot:
    return Slot('maybach', '', view, f'Maybach-{view}', VEHICLE.get(view) or dict(_ROOM_VIEWS).get(view, ''))


class ViewCameraTests(unittest.TestCase):
    def test_car_interiors_are_the_mirror_and_behind_the_rear_seat(self):
        self.assertIn('from the rear-view mirror', VEHICLE['Interior-From-Entrance'])
        self.assertIn('looking back', VEHICLE['Interior-From-Entrance'])
        self.assertIn('from behind the rear seat', VEHICLE['Interior-To-Entrance'])
        self.assertIn('looking forward', VEHICLE['Interior-To-Entrance'])

    def test_an_old_car_interior_ref_is_stale_and_other_views_are_not(self):
        old = slot('Interior-From-Entrance')
        self.assertEqual(cast_camera({}, old), _LEGACY_CAMERA['Interior-From-Entrance'])
        self.assertNotEqual(cast_camera({}, old), old.camera)
        room = Slot('office', '', 'View-From-Entrance', 'Office-View-From-Entrance', dict(_ROOM_VIEWS)['View-From-Entrance'])
        self.assertEqual(cast_camera({}, room), room.camera)  # no bible_camera: cast with today's text
        self.assertEqual(cast_camera({'bible_camera': old.camera}, old), old.camera)
        self.assertEqual(cast_camera({}, Slot('alisa', '', '', 'Alisa', '')), '')  # a look, no view


if __name__ == '__main__':
    unittest.main()
