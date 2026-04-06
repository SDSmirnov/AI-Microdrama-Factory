"""Artist anchor visibility behavior."""
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from lib.core.project import Project
from lib.studio.geometry.views.anchor_prompt import _anchor_visibility_block, _extract_camera_anchor_labels
from lib.studio.artist.panels import _panel_anchor_context, _panel_camera_xy


ANCHORS = {
    'room_m': [4.0, 6.0],
    'objects': [
        # id ≠ label, as the anchor pass really writes them (CRAB: 'watertight-hatch' / 'Heavy watertight hatch (open)')
        {'id': 'entrance-door', 'label': 'Steel entrance door', 'x': 0.5, 'y': 0.0, 'z': 0.5, 'width_x': 0.2, 'depth_y': 0.0},
        {'id': 'sofa', 'label': 'Grey corner sofa', 'x': 0.2, 'y': 0.5, 'z': 0.2, 'width_x': 0.3, 'depth_y': 0.2},
        {'id': 'window', 'label': 'Panoramic window', 'x': 0.8, 'y': 1.0, 'z': 0.5, 'width_x': 0.3, 'depth_y': 0.0},
    ],
}


def _tmpdir(case):
    path = Path(tempfile.mkdtemp())
    case.addCleanup(shutil.rmtree, path, ignore_errors=True)
    return path


class PanelCameraAnchorBlock(unittest.TestCase):
    def test_canonical_view_keeps_image_x(self):
        block = _anchor_visibility_block(ANCHORS, 'View-From-Entrance')
        self.assertIn('img_x≈0.14', block)
        self.assertIn('H-FOV', block)

    def test_panel_camera_measures_from_itself(self):
        # Camera mid-room, right of the sofa and past it: the sofa is now behind the lens.
        block = _anchor_visibility_block(ANCHORS, 'View-From-Entrance', camera_xy=(0.5, 0.6))
        behind = block.split('OBJECTS BEHIND THE CAMERA')[1]
        self.assertIn('sofa', behind)
        self.assertIn('entrance-door', behind)
        ahead = block.split('OBJECTS BEHIND THE CAMERA')[0]
        self.assertIn('window', ahead)
        self.assertIn('1.2m right of camera axis', ahead)   # (0.8 - 0.5) × 4 m
        self.assertIn('(MG, ~2.4m)', ahead)                  # (1.0 - 0.6) × 6 m, Pass 2 depth band
        self.assertNotIn('img_x', block)
        self.assertNotIn('H-FOV', block)

    def test_side_wall_offset_uses_room_depth_and_mirror(self):
        # From the left wall, an entrance-side object is to the right; lateral span is room depth.
        block = _anchor_visibility_block(ANCHORS, 'View-From-Left-Wall', camera_xy=(0.0, 0.5))
        door_line = block.split('entrance-door')[1].split('\n')[1]
        self.assertIn('3.0m right of camera axis', door_line)  # (0.5 - 0.0) × 6 m

    def test_camera_anchor_at_lens_is_not_banned_from_frame(self):
        block = _anchor_visibility_block(ANCHORS, 'View-From-Entrance',
                                                frozenset({'sofa'}), camera_xy=(0.2, 0.5))
        self.assertIn('lens is at this object', block)
        self.assertNotIn('at/behind camera', block)

    def test_an_anchor_the_known_camera_looks_at_may_be_drawn(self):
        named = frozenset({'window'})
        block = _anchor_visibility_block(ANCHORS, 'View-From-Entrance', named, camera_xy=(0.5, 0.5))
        self.assertIn('window (Panoramic window)', block)
        self.assertNotIn('camera lens is placed here', block)
        self.assertNotIn('do NOT render this object', block)
        self.assertIn('do NOT render this object', _anchor_visibility_block(ANCHORS, 'View-From-Entrance', named))

    def test_panel_block_resolves_anchors_by_id(self):
        # Panels name anchors by id; matching on the display label left every real panel without a block.
        tmp = _tmpdir(self)
        project = Project(output_dir=tmp, ref_dir=tmp, panels_dir=tmp)
        project.character_info = {'Office-View-From-Entrance': {'type': 'Room', 'anchor_points': ANCHORS}}
        panel = {'location_references': ['Office-View-From-Entrance'], 'camera_position': 'near sofa',
                 'camera_x': 0.2, 'camera_y': 0.3, 'state': {'anchor_refs': ['window']}}
        block = _panel_anchor_context(panel, project)
        self.assertIn('window (Panoramic window)', block)
        self.assertIn('sofa (Grey corner sofa)', block)
        self.assertNotIn('entrance-door', block)
        self.assertEqual(_extract_camera_anchor_labels('near sofa', ANCHORS), {'sofa'})

    def test_invalid_panel_camera_falls_back(self):
        self.assertIsNone(_panel_camera_xy({'camera_x': 1.4, 'camera_y': 0.5}))
        self.assertIsNone(_panel_camera_xy({'camera_x': None, 'camera_y': 0.5}))
        self.assertIsNone(_panel_camera_xy({}))
        self.assertEqual(_panel_camera_xy({'camera_x': 0, 'camera_y': 1}), (0.0, 1.0))


class OutdoorAnchorBlock(unittest.TestCase):
    def _project(self):
        tmp = _tmpdir(self)
        project = Project(output_dir=tmp, ref_dir=tmp, panels_dir=tmp)
        (tmp / 'beach-view-primary.json').write_text(json.dumps({'name': 'Beach-View-Primary', 'anchor_points': ANCHORS}))
        project.character_info = {'Beach-View-Primary': {'type': 'Outdoor', 'anchor_points': ANCHORS},
                                  'Beach-View-Opposite': {'type': 'Outdoor'}}
        return project

    def test_opposite_view_uses_primary_anchors_mirrored(self):
        panel = {'location_references': ['Beach-View-Opposite'], 'camera_position': 'near window',
                 'camera_x': 0.5, 'camera_y': 0.9, 'state': {'anchor_refs': ['sofa']}}
        block = _panel_anchor_context(panel, self._project())
        # sofa at x=0.2: left in View-Primary, so right of the axis when the camera turns around
        self.assertIn('1.2m right of camera axis', block)
        self.assertIn('from left edge', block)
        self.assertNotIn('entrance', block.split('OBJECTS')[0].split('Facing')[0])

    def test_switch_drops_the_block(self):
        panel = {'location_references': ['Beach-View-Primary'], 'camera_x': 0.5, 'camera_y': 0.1,
                 'state': {'anchor_refs': ['sofa']}}
        project = self._project()
        self.assertTrue(_panel_anchor_context(panel, project))
        with mock.patch.dict(os.environ, {'AI_PANEL_ANCHOR_BLOCK': '0'}):
            self.assertEqual(_panel_anchor_context(panel, project), '')
