"""Artist view mirror behavior."""
import unittest
from lib.core.prompts import resolve_style_file
from lib.studio.geometry.views.view_geometry import _project_image_x
from lib.studio.screenwriter import passes


class SideWallMirror(unittest.TestCase):
    """Entrance-side objects (low y) are image-RIGHT from the left wall, image-LEFT from the right wall."""

    def test_renderer_projection(self):
        self.assertGreater(_project_image_x(0.5, 0.1, 'View-From-Left-Wall'), 0.5)
        self.assertLess(_project_image_x(0.5, 0.1, 'View-From-Right-Wall'), 0.5)

    def test_screenwriter_table_agrees_with_renderer(self):
        left = passes._axis_for_panel(['Office-View-From-Left-Wall'])
        right = passes._axis_for_panel(['Office-View-From-Right-Wall'])
        self.assertIn('y>0.65→frame-left', left)
        self.assertIn('y<0.35→frame-right', left)
        self.assertIn('y<0.35→frame-left', right)
        self.assertIn('y>0.65→frame-right', right)

    def test_pass2_prompts_agree_with_renderer(self):
        for style in ('microdrama', 'generic', 'long_arc'):
            text = resolve_style_file(f'vertical_9_16_{style}', 'pass2_visual')
            self.assertIn('| **Image-left-wall** (x≈0, looking toward x=1) | 1 − y | y > 0.65 | y < 0.35 |', text, style)
            self.assertIn('| **Image-right-wall** (x≈1, looking toward x=0) | y | y < 0.35 | y > 0.65 |', text, style)
            self.assertNotIn('entrance side = frame-left). X drives depth', text, style)
