"""Gen server info behavior."""
import sys
import tempfile
import unittest
from pathlib import Path
from tests.support import ROOT


class GenServerInfoTests(unittest.TestCase):
    def test_lists_every_episode_not_just_30(self):
        import json
        import subprocess
        script = ROOT / 'web' / 'gen_server_info.py'
        with tempfile.TemporaryDirectory() as d:
            cr = Path(d) / 'cinematic_render'
            cr.mkdir()
            for name in ('001', '031', '031_refined', '120'):
                (cr / f'animation_episode_scenes_{name}.json').write_text('{}')
            subprocess.run([sys.executable, str(script)], cwd=d, check=True, capture_output=True)
            info = json.loads((Path(d) / 'web' / 'server-info.json').read_text())
        self.assertEqual(info['scene_files'], [
            {'episode': 1, 'has_refined': False, 'has_raw': True},
            {'episode': 31, 'has_refined': True, 'has_raw': True},
            {'episode': 120, 'has_refined': False, 'has_raw': True}])
