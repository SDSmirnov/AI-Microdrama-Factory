"""Room models facade behavior."""
import unittest


class CafeTerraceTests(unittest.TestCase):
    def test_a_table_against_the_facade_is_a_table(self):
        """S3P5: 'Janet's table against facade' was drawn as a 16 m slab on the building line."""
        from lib.studio.geometry.rooms.room_models import is_facade
        self.assertFalse(is_facade({'id': 'f-janets-table', 'label': "Janet's table against facade: single chair"}))
        self.assertTrue(is_facade({'id': 'right-facade-01-cafe', 'label': 'cafe frontage, dark-wood storefront'}))

    def test_whom_camera_position_frames(self):
        """S3P5: 'Stanton at the marble table, Janet opposite him, the waiter beyond' framed Janet, whom Pass 1A left
        out; 'out of frame beyond' frames nobody."""
        from lib.studio.geometry.blocking.view_choice import _framed_by_camera
        names = {'Stanton-Frelaine', 'Janet-Marie-Patzig', 'Waiter'}
        cam = 'the terrace: Stanton Frelaine at the marble table, Janet-Marie Patzig opposite him, the waiter beyond'
        self.assertEqual(_framed_by_camera({'camera_position': cam}, names), names)
        cam = "at zone-coffee-table-front, Janet-Marie-Patzig's face in the armchair, Stanton-Frelaine out of frame beyond"
        self.assertEqual(_framed_by_camera({'camera_position': cam}, names), {'Janet-Marie-Patzig'})
