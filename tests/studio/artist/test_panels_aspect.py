"""Panels aspect behavior."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock


class ExtraPanelAspectTests(unittest.TestCase):
    def test_prompt_uses_the_render_aspect(self):
        from lib.studio.artist import panels
        llm = mock.Mock()
        llm.make_image.return_value = None
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(panels, '_build_ref_contents', return_value=([], [])), \
                mock.patch.object(panels, '_panel_blocking_context', return_value=('', None, False)), \
                mock.patch.object(panels, '_build_panel_prompt', return_value='p') as build:
            try:
                panels.render_extra_panel({}, {}, Path(d) / 'x.png', '16:9', mock.Mock(), llm, {}, {})
            except Exception:
                pass  # only the prompt matters here
        self.assertEqual(build.call_args.args[4], '16:9')
