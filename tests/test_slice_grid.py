"""critic.slice_grid cuts a grid by its panels' aspect: a 16:9 12-grid is 3 wide, 4 high."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image

from lib.studio.critic import slice_grid


class SliceGridTests(unittest.TestCase):
    def test_landscape_twelve_is_three_by_four(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'grid.png'
            Image.new('RGB', (3 * 160, 4 * 90)).save(path)
            self.assertEqual({p.size for p in slice_grid(path, 12, '16:9')}, {(158, 88)})  # 160×90 less the 1% inset
            self.assertEqual({p.size for p in slice_grid(path, 12)}, {(118, 118)})  # portrait default: 4×3 of 120×120


if __name__ == '__main__':
    unittest.main()
