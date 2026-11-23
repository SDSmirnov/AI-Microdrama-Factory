"""One sun per outdoor place: every view and panel camera gets its direction and shadows from it."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.studio.blocking import sun_line
from lib.studio.room_qa import with_sun
from tests.test_placement_semantics import PORTICO, actor, panel, portico_refs
from lib.studio.room_blocking import blocking_block, panel_blocking


class SunLineTests(unittest.TestCase):
    def test_opposite_headings_see_opposite_light(self):
        """The default sun stands behind View-Primary's camera, over its left shoulder."""
        primary, opposite = sun_line((0, 1), 'sunny'), sun_line((0, -1), 'sunny')
        self.assertIn('behind the camera, over its left shoulder', primary)
        self.assertIn('shadows fall away from the camera and toward frame-right', primary)
        self.assertIn('ahead of the camera, above frame-right', opposite)
        self.assertIn('shadows fall toward the camera and frame-left', opposite)

    def test_a_side_heading_sees_side_light(self):
        self.assertIn('behind the camera, over its right shoulder', sun_line((1, 0), ''))
        self.assertIn('to frame-left, beside the camera', sun_line((1, 0), '', {'azimuth_deg': 180}))

    def test_the_light_text_sets_height_or_removes_the_sun(self):
        self.assertIn('15° above the horizon', sun_line((0, 1), 'golden hour, sunset glow'))
        self.assertIn('3.7× the height', sun_line((0, 1), 'sunset'))
        self.assertIn('65° above', sun_line((0, 1), 'hard midday sun'))
        self.assertEqual(sun_line((0, 1), 'overcast drizzle'), '')
        self.assertEqual(sun_line((0, 1), 'night, sodium lamps'), '')

    def test_a_night_word_in_a_dawn_sky_keeps_a_low_sun(self):
        """CRAB warehouse street: 'early dawn ... humid residual night moisture' lost its sun."""
        self.assertIn('15° above', sun_line((0, 1), 'early dawn, pale morning gray-blue, humid residual night moisture'))
        self.assertIn('40° above', sun_line((0, 1), 'partly cloudy morning'))


class PlaceTests(unittest.TestCase):
    def test_every_view_takes_the_light_of_view_primary(self):
        project = SimpleNamespace(character_info={'Portico-View-Primary': {'visual_desc': 'Sky: sunset glow.'}})
        desc = with_sun(project, 'Portico-View-Opposite', 'Sky: night sea behind the viewer.', PORTICO, 'View-Opposite')
        self.assertIn('\nSUN: 15° above the horizon, ahead of the camera', desc)
        self.assertIn('SUN: 40°', with_sun(SimpleNamespace(character_info={}), 'Portico-View-Primary', 'Day.', None,
                                          'View-Primary'))  # a truth view rendered before it has anchors
        self.assertEqual(with_sun(project, 'Hall-View-From-Entrance', 'A hall.', PORTICO, 'View-From-Entrance'),
                         'A hall.')

    def test_an_outdoor_panel_gets_the_sun_of_its_own_camera(self):
        p = panel(actor('Groom', 'forecourt-center-approach'), ref='Portico-View-Opposite', scale='MS')
        b = panel_blocking(p, {'lighting_master': 'sun from upper-frame-left'}, portico_refs(PORTICO).get)
        self.assertEqual(b.suffix, 'View-Primary')  # turned to his face
        self.assertIn('SUN: 40° above the horizon, behind the camera, over its left shoulder', blocking_block(b))
        p['lights_and_camera'] = 'night, one street lamp'
        self.assertEqual(panel_blocking(p, None, portico_refs(PORTICO).get).sun, '')


if __name__ == '__main__':
    unittest.main()
