"""Rooftops: an aerial View-Primary of the whole roof and, at each edge, one camera inside looking out and one outside
looking onto the roof, all elevated, laid out on the roof deck, not on the place's box (Sniper-Rooftop: 40 × 55 m
around a 7 × 8.2 m roof)."""
import json
import tempfile
import unittest
from pathlib import Path


from lib.core.project import Project
from lib.core.utils import canonical_ref_name, rooftop
from lib.studio.geometry.views.view_catalog import ROOFTOP_EDGE_VIEWS, outdoor_views
from lib.studio.artist.room_views import remake_room_refs
from lib.studio.geometry.views.view_geometry import ROOF_IN_Z_M, ROOF_OUT_M, ROOF_OUT_Z_M, rooftop_rig, view_camera
from lib.studio.casting.bible_casting import _save, plan
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from lib.studio.geometry.blocking.view_choice import usable_views
from lib.studio.geometry.rooms.raised_stations import roof_box_m
from lib.studio.geometry.rooms.room_sketch import build_sketch_spec
from lib.studio.screenwriter.passes import _counterpart_slugs

# A 10 × 8 m roof in a 40 × 50 m place: the street runs ahead (+y) to the facades across.
ANCHORS = {'room_m': [40, 50], 'station': [0.5, 0.1], 'station_level_m': 12.0, 'room_height_m': 15.0, 'objects': [
    {'id': 'roof-deck', 'label': 'Roof deck', 'x': 0.5, 'y': 0.08, 'z': 0.0, 'width_x': 0.25, 'depth_y': 0.16,
     'height_m': 0.05},
    {'id': 'front-parapet', 'label': 'Front parapet', 'x': 0.5, 'y': 0.16, 'z': 0.03, 'width_x': 0.25,
     'depth_y': 0.01, 'height_m': 1.0},
    {'id': 'street', 'label': 'Street', 'x': 0.5, 'y': 0.6, 'z': 0.0, 'width_x': 1.0, 'depth_y': 0.7, 'height_m': 0.1},
], 'zones': [{'id': 'firing-spot', 'label': 'Firing spot', 'x': 0.5, 'y': 0.14}]}
EDGES = list(ROOFTOP_EDGE_VIEWS)


class NameTests(unittest.TestCase):
    def test_a_place_named_for_a_roof_gets_the_aerial_and_eight_edge_views(self):
        self.assertTrue(rooftop('Sniper-Rooftop') and rooftop('opposite-rooftop-view-primary') and rooftop('Roof'))
        self.assertFalse(rooftop('Carnival-Street') or rooftop('Roofing-Yard'))
        self.assertEqual([s for s, _ in outdoor_views('Sniper-Rooftop')], ['View-Primary', *EDGES])
        self.assertIn('aerial', outdoor_views('Sniper-Rooftop')[0][1])
        self.assertEqual(len(outdoor_views('Carnival-Street')), 6)
        self.assertEqual(canonical_ref_name('Sniper-Rooftop-View-Left-Edge-In'), 'Sniper-Rooftop-View-Primary')

    def test_casting_plans_the_rooftop_views(self):
        roof = {'key': 'roof', 'ref_name': 'Sniper-Rooftop', 'type': 'Outdoor'}
        self.assertEqual([s.view for s in plan({'periods': [], 'entities': {}}, roof, None)],
                         ['View-Primary', *EDGES])


class CameraTests(unittest.TestCase):
    def test_the_views_stand_on_the_roof_deck_not_the_place_box(self):
        x0, y0, x1, y1 = roof_box_m(ANCHORS)
        self.assertEqual((x0, x1), (15.0, 25.0))
        cams = {s: view_camera(s, ANCHORS) for s in EDGES}
        out = [(round(cx * 40, 1), round(cy * 50, 1), fx, fy) for cx, cy, fx, fy in
               (cams[s] for s in ('View-Front-Edge-Out', 'View-Front-Edge-In', 'View-Left-Edge-Out', 'View-Left-Edge-In'))]
        self.assertEqual(out[0], (20.0, round(y1 - 2.5, 1), 0.0, 1.0))           # inside the front edge, looking out
        self.assertEqual(out[1], (20.0, round(y1 + ROOF_OUT_M, 1), 0.0, -1.0))   # beyond it, looking back in
        self.assertEqual(out[2], (17.5, round((y0 + y1) / 2, 1), -1.0, 0.0))
        self.assertEqual(out[3], (11.0, round((y0 + y1) / 2, 1), 1.0, 0.0))

    def test_all_elevated_inside_pitched_past_the_edge_outside_aimed_at_the_deck(self):
        lens, look = rooftop_rig('View-Rear-Edge-Out', 'Roof', ANCHORS)
        self.assertEqual(lens[2], ROOF_IN_Z_M)
        self.assertLess(look[2], lens[2])
        lens, look = rooftop_rig('View-Right-Edge-In', 'Roof', ANCHORS)
        self.assertEqual((lens[2], look), (ROOF_OUT_Z_M, (20.0, 4.0, 0.0)))
        lens, look = rooftop_rig('View-Primary', 'Roof', ANCHORS)
        self.assertLess(lens[1], 0.0)                                           # back from the rear edge
        self.assertAlmostEqual(lens[2], -lens[1] + roof_box_m(ANCHORS)[1], 1)  # as high as it stands back
        self.assertIsNone(rooftop_rig('View-Primary', 'Carnival-Street', ANCHORS))

    def test_the_sketch_aims_each_rooftop_camera(self):
        spec = build_sketch_spec(ANCHORS, ['Roof-View-Primary', 'Roof-View-Front-Edge-In'], {}, outdoor=True)
        for view in spec['views']:
            self.assertGreater(view['position_m'][2], ROOF_IN_Z_M)
            self.assertIn('target_m', view)
            self.assertNotIn('clip_start_m', view)


class RoofShapeTests(unittest.TestCase):
    def test_the_roof_takes_in_the_buildings_pitched_roof_but_not_a_neighbours(self):
        # Opposite-Rooftop: the station on a 1.4 m flat strip before the building's pitched roof
        strip = {**ANCHORS, 'objects': [
            {'id': 'slate-platform', 'label': 'Roof platform', 'x': 0.5, 'y': 0.13, 'z': 0, 'width_x': 0.25,
             'depth_y': 0.03, 'height_m': 0.1},
            {'id': 'pitched-slate-roof-behind', 'label': 'Pitched slate roof', 'x': 0.5, 'y': 0.06, 'z': 0,
             'width_x': 0.25, 'depth_y': 0.11, 'height_m': 2.5},
            {'id': 'adjacent-right-roof', 'label': 'Adjacent pitched roof', 'x': 0.8, 'y': 0.13, 'z': 0,
             'width_x': 0.35, 'depth_y': 0.03, 'height_m': 2.5}]}
        self.assertEqual(tuple(round(v, 2) for v in roof_box_m(strip)), (15.0, 0.25, 25.0, 7.25))

    def test_a_pitched_roof_is_a_gable_not_a_slab(self):
        from lib.studio.geometry.rooms.room_models import classify_object
        self.assertEqual(classify_object({'id': 'pitched-slate-roof-behind', 'label': 'Pitched Slate Roof'}),
                         'pitched_roof')
        self.assertEqual(classify_object({'id': 'rear-roof-parapet', 'label': 'Rear Rooftop Parapet'}), 'parapet')


class ClearanceTests(unittest.TestCase):
    def test_a_spot_just_off_a_parapet_keeps_the_body_out_of_it(self):
        # Sniper S1P5: the left-party-edge zone 0.12 m off the parapet's inner face, half the body in the wall
        from lib.studio.geometry.positions.positions import resolve
        wall = {'id': 'left-parapet', 'label': 'Left parapet', 'x': 0.375, 'y': 0.08, 'z': 0.0, 'width_x': 0.01,
                'depth_y': 0.16, 'height_m': 0.6}
        anchors = {**ANCHORS, 'objects': [*ANCHORS['objects'], wall],
                   'zones': [{'id': 'left-edge', 'label': 'Left edge', 'x': 0.383, 'y': 0.08}]}
        p = {'panel_index': 1, 'state': {'actors': [{'name': 'Sniper', 'position': 'crouched at [left-edge]',
                                                     'pose': 'crouched low', 'in_frame': True}]}}
        x = resolve(p, anchors)['Sniper'].x * 40
        self.assertAlmostEqual(x - (15.0 + 0.2), 0.3, places=2)  # 0.3 m off the wall's inner face


class PanelTests(unittest.TestCase):
    def lookup(self, name):
        cards = {'Roof-View-Primary': {'name': 'Roof-View-Primary', 'type': 'Outdoor', 'anchor_points': ANCHORS},
                 'Roof-View-Opposite': {'type': 'Outdoor'},  # a card left from the station views
                 **{f'Roof-{s}': {'type': 'Outdoor'} for s in EDGES}}
        return cards.get(name)

    def test_a_rooftop_panel_takes_an_edge_view_never_the_aerial_or_a_street_view(self):
        self.assertEqual(usable_views('Roof', 'View-Primary', self.lookup), EDGES)
        for ref in ('Roof-View-Primary', 'Roof-View-Opposite'):
            p = {'panel_index': 1, 'location_references': [ref], 'drama_requirements': {'shot_scale': 'WS'},
                 'state': {'actors': [{'name': 'Sniper', 'position': 'at [firing-spot]', 'in_frame': True}]}}
            self.assertIn(panel_blocking(p, None, self.lookup, '16:9').suffix, EDGES)

    def test_a_camera_named_at_the_front_takes_the_view_from_the_front_not_the_one_behind_the_subject(self):
        # Front-Edge-In and Rear-Edge-Out both look back (-y): the one with the subject ahead of its camera
        from lib.studio.geometry.positions.positions import resolve
        from lib.studio.geometry.blocking.view_choice import requested_view
        p = {'panel_index': 1, 'camera_position': 'at front-parapet, looking back at Sniper',
             'drama_requirements': {'shot_scale': 'WS', 'focus_priority': {'primary_target': 'Sniper'}},
             'state': {'actors': [{'name': 'Sniper', 'position': 'at [firing-spot]', 'in_frame': True}]}}
        poses = resolve(p, ANCHORS)
        self.assertEqual(requested_view(p, 'View-Rear-Edge-Out', poses, 'Roof', self.lookup, ANCHORS),
                         'View-Front-Edge-In')

    def test_a_shot_far_from_its_edge_views_camera_takes_no_framing_or_scale_from_it(self):
        # Sniper S2P1: an MS from past the parapet drew a giant on the In view's whole roof, 4 m out and 5 m up
        from lib.studio.geometry.blocking.prompt_block import blocking_block
        def block(scale):
            p = {'panel_index': 1, 'location_references': ['Roof-View-Front-Edge-In'],
                 'drama_requirements': {'shot_scale': scale, 'focus_priority': {'primary_target': 'Sniper'}},
                 'state': {'actors': [{'name': 'Sniper', 'position': 'at [firing-spot]', 'in_frame': True}]}}
            return blocking_block(panel_blocking(p, None, self.lookup, '16:9'))
        self.assertRegex(block('MS'), r'another camera, \d+(\.\d)? m from this one .* never its framing, lens or scale')

    def test_the_screenplay_lists_the_edge_views_it_has_and_no_street_view(self):
        self.assertEqual(_counterpart_slugs(['Roof-View-Primary'], {'Roof-View-Front-Edge-In'}),
                         ['Roof-View-Front-Edge-In'])


class RecastTests(unittest.TestCase):
    def test_a_view_recast_for_its_new_camera_keeps_the_anchors_the_screenplay_stands_on(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Project()
            project.ref_dir = Path(tmp)
            project.character_info = {'Roof-View-Primary': {'name': 'Roof-View-Primary', 'bible_hash': 'h1',
                                                            'anchor_points': ANCHORS, 'qa': {'status': 'passed'}}}
            _save(project, {'name': 'Roof-View-Primary', 'bible_hash': 'h1', 'visual_desc': 'Aerial.'})
            kept = project.character_info['Roof-View-Primary']
            self.assertEqual((kept['anchor_points'], 'qa' in kept), (ANCHORS, False))
            _save(project, {'name': 'Roof-View-Primary', 'bible_hash': 'h2', 'visual_desc': 'Another roof.'})
            self.assertNotIn('anchor_points', project.character_info['Roof-View-Primary'])  # the place changed


class TruthImageTests(unittest.TestCase):
    def test_a_new_aerial_keeps_the_anchors_it_was_drawn_from_a_street_view_drops_them(self):
        from lib.studio.geometry.rooms import room_qa
        with tempfile.TemporaryDirectory() as tmp:
            project = Project()
            project.ref_dir = Path(tmp)
            for base in ('Roof', 'Street'):
                path = Path(tmp) / f'{base.lower()}-view-primary.json'
                path.write_text(json.dumps({'name': f'{base}-View-Primary', 'anchor_points': ANCHORS}))
                room_qa._vfe_changed(project, base, path, room_qa.OUTDOOR_TRUTH)
            self.assertEqual(project.character_info['Roof-View-Primary']['anchor_points'], ANCHORS)
            self.assertNotIn('anchor_points', project.character_info['Street-View-Primary'])


class RemakeTests(unittest.TestCase):
    def test_a_rooftop_cast_with_station_views_gets_its_edge_views(self):
        with tempfile.TemporaryDirectory() as tmp:
            ref_dir = Path(tmp)
            (ref_dir / 'roof-view-primary.json').write_text(json.dumps(
                {'name': 'Roof-View-Primary', 'type': 'Outdoor', 'visual_desc': 'A roof.'}))
            project = Project()
            project.ref_dir = ref_dir
            remake_room_refs(None, project)
            card = json.loads((ref_dir / 'roof-view-left-edge-in.json').read_text())
            self.assertEqual(card['style_reference'], 'Roof-View-Primary')
            self.assertIn("outside the roof's left edge", card['visual_desc'])
            self.assertFalse((ref_dir / 'roof-view-opposite.json').exists())


