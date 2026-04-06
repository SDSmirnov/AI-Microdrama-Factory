"""A dark panel outdoors gets a dark plate of its sunlit place (enforce.night_plates)."""
import unittest

from lib.studio.screenwriter.enforce import dark_time, night_plates

REFS = {'Arena-View-Primary': {'type': 'Outdoor', 'visual_desc': 'Tiered stands in bright daylight.'},
        'Hall-View-Primary': {'type': 'Room', 'visual_desc': 'daylight'}}


class DarkPlateTests(unittest.TestCase):
    def test_the_light_or_the_episodes_daytime_names_the_time(self):
        for light, daytime, time in (
                ('Moonlit night, one streetlight', '', 'night'), ('Hard white floodlights', 'Day 2, evening', 'evening'),
                ('Hard white arena floodlights', 'Day 2, afternoon to evening', 'evening'),
                ('Soft neutral key', 'Day 2, afternoon to evening', ''), ('Golden afternoon sun', 'Day 2, evening', ''),
                ('Soft neutral key', 'Day 2, afternoon', '')):
            self.assertEqual(dark_time(light, daytime), time, (light, daytime))

    def test_only_a_sunlit_outdoor_place_with_no_time_of_its_own_is_changed(self):
        panel = {'location_references': ['Arena-View-Opposite', 'Hall-View-From-Entrance']}
        self.assertEqual(night_plates(panel, 'floodlights', REFS, 'evening'), [{'place': 'Arena', 'variation': 'evening'}])
        own = {**panel, 'location_variations': [{'place': 'Arena', 'variation': 'dusk'}]}
        self.assertEqual(night_plates(own, 'floodlights', REFS, 'evening'), [{'place': 'Arena', 'variation': 'dusk'}])
