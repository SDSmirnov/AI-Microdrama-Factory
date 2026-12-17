"""Outdoor rig: View-Primary at the anchors' station, the other three a quarter in, looking across the middle."""
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.core.project import Project
from lib.studio.artist import remake_room_refs
from lib.studio.artist.view_geometry import (
    CLEAR_M, WIDE_ALONG, WIDE_HFOV, WIDE_KERB, _project_image_x, _view_aspect_ratio, view_camera,
)
from lib.studio.room_blocking import requested_view, usable_views
from lib.studio.room_blocking import blocking_block, panel_blocking
from lib.studio.room_sketch import OUTDOOR_HEIGHT_M, build_sketch_spec
from lib.studio.screenwriter.passes import _counterpart_slugs

# Lexington-like street: View-Primary looks along it (+y), the café facade on its right (x=1), far facades at x=0.
ANCHORS = {'room_m': [20, 40], 'station': [0.6, 0.5], 'objects': [
    {'id': 'cafe-facade', 'label': 'Café facade', 'x': 1.0, 'y': 0.5, 'z': 0.5, 'width_x': 0.02, 'depth_y': 1.0},
    {'id': 'cafe-entrance', 'label': 'Café door', 'x': 1.0, 'y': 0.55, 'z': 0.1, 'width_x': 0.005, 'depth_y': 0.05},
    {'id': 'key-table', 'label': 'Table', 'x': 0.9, 'y': 0.45, 'z': 0.05, 'width_x': 0.04, 'depth_y': 0.02},
    {'id': 'newsstand', 'label': 'Newsstand', 'x': 0.1, 'y': 0.5, 'z': 0.05, 'width_x': 0.05, 'depth_y': 0.05},
], 'zones': []}
REFS = {'Cafe-View-Primary': {'name': 'Cafe-View-Primary', 'type': 'Outdoor', 'anchor_points': ANCHORS}}
VIEWS = ['Cafe-View-Opposite', 'Cafe-View-Ortho-Primary', 'Cafe-View-Ortho-Opposite']


def panel(ref, *actors, scale='WS'):
    return {'panel_index': 1, 'scale': scale, 'location_references': [ref],
            'state': {'actors': [{'name': n, 'position': pos, 'in_frame': True} for n, pos in actors]}}


class StationTests(unittest.TestCase):
    def test_primary_at_the_station_the_others_across_the_middle(self):
        headings = {s: view_camera(s, ANCHORS) for s in ('View-Primary', 'View-Ortho-Primary',
                                                          'View-Opposite', 'View-Ortho-Opposite')}
        self.assertEqual([h[:2] for h in headings.values()], [(0.6, 0.5), (0.0, 0.5), (0.5, 0.75), (1.0, 0.5)])
        self.assertEqual([h[2:] for h in headings.values()], [(0.0, 1.0), (1.0, 0.0), (0.0, -1.0), (-1.0, 0.0)])

    def test_a_raised_station_turns_in_place(self):
        roof = {**ANCHORS, 'station_level_m': 9}
        self.assertEqual({view_camera(s, roof)[:2] for s in ('View-Primary', 'View-Ortho-Primary', 'View-Opposite',
                                                             'View-Ortho-Opposite')}, {(0.6, 0.5)})

    def test_defaults_without_anchors_and_garbage_station(self):
        self.assertEqual(view_camera('View-Ortho-Primary')[:2], (0.0, 0.5))
        self.assertEqual(view_camera('View-Primary', {'station': [1.4, 'x']})[:2], (0.5, 0.25))
        self.assertNotEqual(view_camera('View-From-Entrance', ANCHORS)[:2], (0.6, 0.5))  # rooms have no station

    def test_ortho_primary_faces_the_cafe_across_the_street(self):
        p = panel('Cafe-View-Ortho-Primary', ('Ann', 'standing at the [cafe-entrance]'), ('Bob', 'seated at the [key-table]'))
        b = panel_blocking(p, None, REFS.get)
        self.assertEqual(b.camera.position[:2], (0.0, 20.0))
        lines = {line.split(' ')[1]: line for line in blocking_block(b).splitlines() if line.startswith('- ')}
        self.assertIn('frame-left', lines['Ann'])   # further along the street (+y) → left when facing +x
        self.assertIn('frame-right', lines['Bob'])

    def test_sketches_stand_at_their_cameras_with_full_height_facades(self):
        spec = build_sketch_spec(ANCHORS, VIEWS, {})
        self.assertEqual([v['position_m'][:2] for v in spec['views']], [[10.0, 30.0], [0.0, 20.0], [20.0, 20.0]])
        self.assertNotIn('clip_start_m', spec['views'][0])
        # the edge cameras stand in their facade: cut away ahead of the lens, as a room's wall view cuts its wall
        self.assertTrue(all(v.get('clip_start_m', 0) > 0 for v in spec['views'][1:]))
        facade = next(o for o in spec['objects'] if o['id'] == 'cafe-facade')
        self.assertEqual(facade['size_m'][2], OUTDOOR_HEIGHT_M)
        door = next(o for o in spec['objects'] if o['id'] == 'cafe-entrance')
        self.assertLess(door['center_m'][0] - door['size_m'][0] / 2,
                        facade['center_m'][0] - facade['size_m'][0] / 2)  # the door stands proud of the facade
        newsstand = next(o for o in spec['objects'] if o['id'] == 'newsstand')
        self.assertLess(newsstand['size_m'][2], 3.0)

    def test_an_edge_camera_cuts_away_its_facade_and_its_fittings(self):
        view = build_sketch_spec(ANCHORS, ['Cafe-View-Ortho-Opposite'], {})['views'][0]
        self.assertEqual(view['position_m'][:2], [20.0, 20.0])  # in the café facade
        self.assertIn('cafe-facade', view['culled_ids'])
        self.assertIn('cafe-entrance', view['culled_ids'])     # its door stands proud of it
        self.assertNotIn('key-table', view['culled_ids'])      # 2 m out on the pavement: in frame

    def test_along_views_are_wider_than_across_views_on_a_landscape_plate(self):
        lens = {v['suffix']: v['hfov_degrees'] for v in build_sketch_spec(ANCHORS, VIEWS, {})['views']}
        self.assertGreater(lens['View-Opposite'], lens['View-Ortho-Primary'] + 10)
        self.assertEqual(lens['View-Ortho-Primary'], lens['View-Ortho-Opposite'])
        self.assertEqual(_view_aspect_ratio('View-Ortho-Primary', [20, 40], {}), '16:9')


class CounterpartTests(unittest.TestCase):
    def test_ortho_slugs_only_when_the_location_has_them(self):
        self.assertEqual(_counterpart_slugs(['Cafe-View-Primary'], {}), ['Cafe-View-Opposite'])
        slugs = _counterpart_slugs(['Cafe-View-Primary'], {'Cafe-View-Ortho-Primary': {}, 'Cafe-View-Ortho-Opposite': {}})
        self.assertEqual(slugs, ['Cafe-View-Opposite', 'Cafe-View-Ortho-Primary', 'Cafe-View-Ortho-Opposite'])


class RemakeTests(unittest.TestCase):
    def test_two_view_locations_get_the_missing_station_views(self):
        with tempfile.TemporaryDirectory() as tmp:
            ref_dir = Path(tmp)
            for name in ('Cafe-View-Primary', 'Cafe-View-Opposite'):
                (ref_dir / f'{name.lower()}.json').write_text(json.dumps(
                    {'name': name, 'type': 'Outdoor', 'visual_desc': 'Street.'}))
            project = Project()
            project.ref_dir = ref_dir
            remake_room_refs(None, project)
            ortho = json.loads((ref_dir / 'cafe-view-ortho-primary.json').read_text())
            self.assertEqual(ortho['style_reference'], 'Cafe-View-Primary')
            self.assertIn('looking across at the RIGHT side', ortho['visual_desc'])
            self.assertTrue((ref_dir / 'cafe-view-ortho-opposite.json').exists())
            self.assertEqual(json.loads((ref_dir / 'cafe-view-opposite.json').read_text())['visual_desc'], 'Street.')

    def test_an_added_room_view_leads_with_its_own_camera(self):
        # The VFE text says "looking toward the far wall"; By-Entrance looks the other way and must say so first.
        with tempfile.TemporaryDirectory() as tmp:
            ref_dir = Path(tmp)
            (ref_dir / 'shop-view-from-entrance.json').write_text(json.dumps(
                {'name': 'Shop-View-From-Entrance', 'type': 'Room', 'visual_desc': 'From the door toward the far wall.'}))
            project = Project()
            project.ref_dir = ref_dir
            remake_room_refs(None, project)
            desc = json.loads((ref_dir / 'shop-view-by-entrance.json').read_text())['visual_desc']
            self.assertTrue(desc.startswith('CAMERA FOR THIS VIEW (overrides'), desc[:80])
            self.assertIn('looking toward the entrance door', desc.split('\n\n')[0])
            self.assertTrue(desc.endswith('From the door toward the far wall.'))

    def test_monolithic_location_splits_into_four_views_sharing_primary(self):
        with tempfile.TemporaryDirectory() as tmp:
            ref_dir = Path(tmp)
            (ref_dir / 'park.json').write_text(json.dumps({'name': 'Park', 'type': 'Outdoor', 'visual_desc': 'Park.'}))
            project = Project()
            project.ref_dir = ref_dir
            remake_room_refs(None, project)
            refs = {s: json.loads((ref_dir / f'park-view-{s}.json').read_text()).get('style_reference')
                    for s in ('primary', 'opposite', 'ortho-primary', 'ortho-opposite')}
            self.assertEqual(refs, {'primary': '', 'opposite': 'Park-View-Primary',
                                    'ortho-primary': 'Park-View-Primary', 'ortho-opposite': 'Park-View-Primary'})



class WideViewTests(unittest.TestCase):
    """Shekley S2: a 40 mm square to the café facade framed one shopfront of a 36 m street; a wide view films a long
    run of one side at a three-quarter angle from the other side's curb."""
    FRONTS = {**ANCHORS, 'objects': [*ANCHORS['objects'], {
        'id': 'far-facade', 'label': 'Far facade', 'category': 'wall', 'x': 0.05, 'y': 0.5, 'width_x': 0.1,
        'depth_y': 1.0, 'height_m': 12}]}

    def test_from_the_far_curb_turned_down_the_street(self):
        x, y, fx, fy = view_camera('View-Primary-Ortho-Wide', self.FRONTS)
        self.assertAlmostEqual(x, 0.1 + CLEAR_M / 20)  # off the far facade's street face
        self.assertEqual(y, WIDE_ALONG)
        self.assertTrue(fx > fy > 0)                     # across at the café side, turned toward the far end
        self.assertAlmostEqual(math.hypot(fx, fy), 1.0)  # a unit heading in metres

    def test_the_opposite_one_is_point_symmetric_and_a_bare_edge_keeps_the_kerb(self):
        x, y, fx, fy = view_camera('View-Primary-Opposite-Ortho-Wide', ANCHORS)
        self.assertAlmostEqual(x, 0.99 - CLEAR_M / 20)  # the café facade's street face
        self.assertEqual((y, fx < 0, fy < 0), (1 - WIDE_ALONG, True, True))
        self.assertEqual(view_camera('View-Primary-Ortho-Wide', ANCHORS)[0], WIDE_KERB)  # no facade on the left

    def test_the_sketch_cuts_nothing_and_holds_the_whole_cafe_side(self):
        [view] = build_sketch_spec(self.FRONTS, ['Cafe-View-Primary-Ortho-Wide'], {})['views']
        self.assertEqual(view['hfov_degrees'], WIDE_HFOV)
        self.assertNotIn('culled_ids', view)  # off the edge: no section cut strikes the frontage it looks along

    def test_an_edge_camera_cuts_a_turned_facade_at_its_street_face(self):
        # Shekley: side facades yawed 90° read their 36 m length as depth, cut 35 m in, and the ortho sketch was empty
        turned = {**ANCHORS, 'objects': [*ANCHORS['objects'], {  # a custom shape, sized in its own frame and turned
            'id': 'far-facade', 'label': 'Far facade', 'x': 0.05, 'y': 0.5, 'width_x': 0.1, 'depth_y': 1.0,
            'height_m': 12, 'facing_degrees_y': 90, 'custom_shape': {'shape': 'facade', 'dims_m': [40.0, 2.0, 12.0],
            'operations': [{'type': 'box', 'x': 0, 'y': 0, 'z': 0, 'w': 40.0, 'd': 2.0, 'h': 12.0}]}}]}
        [view] = build_sketch_spec(turned, ['Cafe-View-Ortho-Primary'], {})['views']
        self.assertIn('far-facade', view['culled_ids'])
        self.assertFalse({'cafe-facade', 'cafe-entrance', 'key-table'} & set(view['culled_ids']))  # the side it films

    def test_frame_sides_read_as_its_ortho_view(self):
        self.assertEqual(_project_image_x(0.9, 0.8, 'View-Primary-Ortho-Wide'),
                         _project_image_x(0.9, 0.8, 'View-Ortho-Primary'))

    def test_a_panel_may_take_it_when_cast_and_name_it(self):
        lookup = {**REFS, 'Cafe-View-Primary-Ortho-Wide': {'type': 'Outdoor'}}.get
        self.assertIn('View-Primary-Ortho-Wide', usable_views('Cafe', 'View-Primary', lookup))
        self.assertNotIn('View-Primary-Opposite-Ortho-Wide', usable_views('Cafe', 'View-Primary', lookup))
        p = {**panel('Cafe-View-Primary', ('Bob', 'seated at the [key-table]')),
             'camera_position': 'Cafe-View-Primary-Ortho-Wide, the taxi rolling past the café'}
        self.assertEqual(requested_view(p, 'View-Primary', {}, 'Cafe', lookup, ANCHORS), 'View-Primary-Ortho-Wide')

if __name__ == '__main__':
    unittest.main()


# Dahl's hotel grounds: a pool garden and a driveway beside a deep annex.
GROUNDS = {'room_m': [18, 16], 'station': [0.52, 0.2], 'objects': [
    {'id': 'annex-facade', 'label': 'Hotel annex facade', 'x': 0.82, 'y': 0.58, 'width_x': 0.35, 'depth_y': 0.7,
     'height_m': 7.5},
    {'id': 'pergola', 'label': 'Pergola', 'x': 0.06, 'y': 0.5, 'width_x': 0.1, 'depth_y': 0.1, 'height_m': 2.7},
    {'id': 'swimming-pool', 'label': 'Swimming pool edge and green water', 'x': 0.5, 'y': 0.65,
     'width_x': 0.3, 'depth_y': 0.3, 'height_m': 1.6},
    {'id': 'palm-beyond-wall', 'label': 'Tall coconut palm beyond garden arch', 'x': 0.5, 'y': 0.96,
     'width_x': 0.06, 'depth_y': 0.06, 'height_m': 9.0},
], 'zones': []}


class GroundsTests(unittest.TestCase):
    def test_outdoor_things_get_their_own_models(self):
        from lib.studio.room_models import classify_object
        kinds = {o['id']: classify_object(o) for o in [
            {'id': 'palm-beyond-wall'}, {'id': 'azalea-flowerbed', 'label': 'Curved azalea bed'},
            {'id': 'yellow-parasol-lounge', 'label': 'Yellow canvas parasol and loungers'},
            {'id': 'swimming-pool', 'label': 'Swimming pool edge and green water'},
            {'id': 'bar-pavilion-facade'}, {'id': 'flagstone-path', 'label': 'Flagstone walkway to annex door'}]}
        self.assertEqual(kinds, {'palm-beyond-wall': 'tree', 'azalea-flowerbed': 'hedge',
                                 'yellow-parasol-lounge': 'parasol', 'swimming-pool': 'pool',
                                 'bar-pavilion-facade': 'generic', 'flagstone-path': 'sidewalk'})

    def test_a_camera_steps_out_of_a_solid_and_back_from_a_pool(self):
        self.assertGreater(view_camera('View-Ortho-Primary', GROUNDS)[0], 0.11)  # out of the pergola, forward
        self.assertGreater(view_camera('View-Opposite', GROUNDS)[1], 0.8)  # behind the pool, seeing across it
        self.assertEqual(view_camera('View-Ortho-Opposite', GROUNDS)[:2], (1.0, 0.5))  # in the facade: cut instead

    def test_a_facade_short_of_the_edge_still_holds_the_edge_camera(self):  # the annex ended 9 cm short
        spec = build_sketch_spec(GROUNDS, ['Grounds-View-Ortho-Opposite'], {})
        self.assertIn('annex-facade', spec['views'][0]['culled_ids'])

    def test_a_pool_lies_flat_and_a_palm_trunk_reaches_its_crown(self):
        from lib.studio.render3d.shapes import room_scenes
        spec = build_sketch_spec(GROUNDS, ['Grounds-View-Opposite'], {})
        pool = next(o for o in spec['objects'] if o['id'] == 'swimming-pool')
        self.assertLess(pool['size_m'][2], 0.2)
        meshes = room_scenes({**spec, 'outdoor': True})[0].meshes
        palm = [m for m in meshes if m.group == 'palm-beyond-wall']
        top = max(v[2] for m in palm if m.name.endswith('trunk') for v in m.verts)
        crown = min(v[2] for m in palm if 'canopy' in m.name for v in m.verts)
        self.assertGreaterEqual(top, crown)
        self.assertGreater(max(v[2] for m in palm for v in m.verts) - crown, 0.8)  # a crown, not a ball
