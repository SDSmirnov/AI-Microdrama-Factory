"""Outdoor derived views stand where the story's people are (positions.active_stations), never moving a rendered view
or View-Primary, keeping stations set by hand; custom_stations are validated (view_geometry.custom_station)."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from lib.commands.screenplay import _place_stations
from lib.studio.artist.view_geometry import STATION_NEAR_M, view_camera
from lib.studio.positions import active_stations

ROOM = (20.0, 40.0)
STREET = {'room_m': list(ROOM), 'station': [0.65, 0.25], 'objects': [
    {'id': 'cafe-table', 'label': 'Cafe table', 'x': 0.8, 'y': 0.4, 'width_x': 0.04, 'depth_y': 0.02,
     'height_m': 0.75},
    {'id': 'counter', 'label': 'Service counter', 'x': 0.95, 'y': 0.4, 'width_x': 0.04, 'depth_y': 0.28,
     'height_m': 1.1}], 'zones': [{'id': 'far-corner-zone', 'x': 0.2, 'y': 0.9}]}
VIEWS = ('View-Primary', 'View-Opposite', 'View-Ortho-Primary', 'View-Ortho-Opposite')


def refs(anchors=STREET):
    return {f'Cafe-{s}': {'name': f'Cafe-{s}', 'type': 'Outdoor', **({'anchor_points': anchors} if s == 'View-Primary'
                                                                     else {})} for s in VIEWS}


def story(*spots):
    """A panel at the cafe per spot: an anchor id, or an (x, y) pos."""
    actors = [{'name': f'P{i}', 'in_frame': True,
               **({'pos': {'x': s[0], 'y': s[1]}} if isinstance(s, tuple) else {'placement': {'anchor': s}})}
              for i, s in enumerate(spots)]
    return [{'scene_id': 1, 'location': 'Cafe-View-Primary',
             'panels': [{'panel_index': 1, 'location_references': ['Cafe-View-Primary'], 'state': {'actors': actors}}]}]


def metres(station):
    return station[0] * ROOM[0], station[1] * ROOM[1]


class ActiveStationTests(unittest.TestCase):
    def test_the_side_views_close_in_on_the_cafe(self):
        lookup = refs().get
        views = active_stations(story('cafe-table', (0.78, 0.42)), lookup, lambda n: False)['Cafe']
        self.assertNotIn('View-Primary', views)
        table = (16.0, 16.0)
        for s in ('View-Ortho-Primary', 'View-Opposite'):
            default = view_camera(s, STREET)
            near, far = (abs(sum((t - c) * f for t, c, f in zip(table, metres(st), st[2:])))
                         for st in (views[s], default))
            self.assertLess(near, far, s)  # nearer along the view than the default camera
            self.assertGreaterEqual(near, STATION_NEAR_M - 1.0, s)  # the table is within 1 m of the area's middle
            self.assertEqual(tuple(views[s][2:]), default[2:], s)  # the default heading

    def test_people_spread_over_the_place_keep_the_default_cameras(self):
        views = active_stations(story('cafe-table', 'far-corner-zone', (0.1, 0.1)), refs().get, lambda n: False)
        self.assertEqual(views['Cafe'], {s: None for s in VIEWS[1:]})

    def test_a_rendered_view_or_a_place_with_nobody_gets_none(self):
        self.assertEqual(active_stations(story('cafe-table'), refs().get, lambda n: True), {})
        self.assertEqual(active_stations(story(), refs().get, lambda n: False), {})

    def test_a_raised_station_turns_on_its_deck(self):
        self.assertEqual(active_stations(story('cafe-table'), refs({**STREET, 'station_level_m': 9}).get,
                                         lambda n: False), {})


class CustomStationTests(unittest.TestCase):
    def test_a_station_is_normalised_and_one_out_of_the_place_is_ignored(self):
        self.assertEqual(view_camera('View-Opposite', {**STREET, 'custom_stations': {'View-Opposite': [0.5, 0.6, 0, -2]}}),
                         (0.5, 0.6, 0.0, -1.0))
        for bad in ([3.0, 0.5, 0, -1], [0.5, 0.5, 0, 0], [0.5, 0.5, 0], 'north'):
            with self.assertLogs('lib.studio.artist.view_geometry', 'WARNING'):
                self.assertEqual(view_camera('View-Opposite', {**STREET, 'custom_stations': {'View-Opposite': bad}}),
                                 view_camera('View-Opposite', STREET), bad)

    def test_a_hand_set_primary_station_is_honoured(self):
        hand = {**STREET, 'custom_stations': {'View-Primary': [0.6, 0.25, 0.6, 0.8]}}
        self.assertEqual(view_camera('View-Primary', hand), (0.6, 0.25, 0.6, 0.8))


class PlaceStationsTests(unittest.TestCase):
    def project(self, anchors):
        tmp = Path(tempfile.mkdtemp())
        info = refs(anchors)
        (tmp / 'cafe-view-primary.json').write_text(json.dumps(info['Cafe-View-Primary']))
        return SimpleNamespace(ref_dir=tmp, character_info=info)

    def test_stations_are_saved_only_with_write_and_hand_set_ones_kept(self):
        hand = {**STREET, 'custom_stations': {'View-Opposite': [0.5, 0.9, 0, -1]}}
        for write in (False, True):
            project = self.project(hand)
            _place_stations(project, story('cafe-table', (0.78, 0.42)), write)
            live = project.character_info['Cafe-View-Primary']['anchor_points']
            self.assertEqual(live['custom_stations']['View-Opposite'], [0.5, 0.9, 0, -1])
            self.assertEqual(live['auto_stations'], ['View-Ortho-Opposite', 'View-Ortho-Primary'])
            saved = json.loads((project.ref_dir / 'cafe-view-primary.json').read_text())['anchor_points']
            self.assertEqual(saved == live, write)

    def test_its_own_stations_are_replaced_and_dropped_when_the_default_serves(self):
        project = self.project(STREET)
        _place_stations(project, story('cafe-table'), True)
        self.assertIn('View-Ortho-Primary', project.character_info['Cafe-View-Primary']['anchor_points']['auto_stations'])
        _place_stations(project, story('cafe-table', 'far-corner-zone', (0.1, 0.1)), True)
        saved = json.loads((project.ref_dir / 'cafe-view-primary.json').read_text())['anchor_points']
        self.assertNotIn('custom_stations', saved)
        self.assertNotIn('auto_stations', saved)


if __name__ == '__main__':
    unittest.main()
