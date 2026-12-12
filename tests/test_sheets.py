"""Review sheets: grids side by side, one cell per panel in the same order, rows aligned, missing images grey."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image

from lib.studio.artist.sheets import CAP, GUTTER, _shape, compose


class ComposeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.red = self.tmp / 'red.png'
        Image.new('RGB', (90, 160), (255, 0, 0)).save(self.red)

    def test_grids_sit_side_by_side_with_rows_aligned(self):
        sketches = [(self.red, f'P{i}') for i in range(1, 5)]          # 4 panels: 3 + 1 per row
        views = [(None, f'P{i}') for i in range(1, 5)]
        sheet = compose([sketches, views], [9 / 16, 16 / 9], cols=3, row_h=100)
        self.assertEqual(sheet.size, (3 * 56 + GUTTER + 3 * 178, 2 * (100 + CAP)))
        y = 100 + CAP + CAP + 50                                         # middle of the second row's first cell
        self.assertEqual(sheet.getpixel((28, y)), (255, 0, 0))           # panel 4's sketch
        self.assertEqual(sheet.getpixel((3 * 56 + GUTTER + 89, y)), (225, 225, 225))  # its missing view, same row
        self.assertEqual(sheet.getpixel((56 + 28, y)), (255, 255, 255))  # no fifth panel


    def test_cols_default_by_panel_count(self):
        cells = lambda n: [(None, f'P{i}') for i in range(n)]
        self.assertEqual(compose([cells(4)], [1], row_h=10).width, 2 * 10)
        self.assertEqual(compose([cells(9)], [1], row_h=10).width, 3 * 10)

    def test_widened_sketch_shows_whole(self):
        """A sketch widened to its view keeps its dimmed sides: the column takes its shape, nothing is cropped."""
        wide = self.tmp / 'wide.png'
        img = Image.new('RGB', (160, 90), (0, 0, 255))
        img.paste((0, 255, 0), (0, 0, 20, 90))                          # left margin
        img.save(wide)
        sketches = [(wide, 'P1'), (self.red, 'P2')]
        ratio = _shape(sketches, 9 / 16)
        self.assertAlmostEqual(ratio, 16 / 9)
        sheet = compose([sketches], [ratio], cols=2, row_h=90)
        self.assertEqual(sheet.getpixel((5, CAP + 45)), (0, 255, 0))      # left margin kept
        self.assertEqual(sheet.getpixel((160 + 80, CAP + 45)), (255, 0, 0))  # narrow sketch, letterboxed
        self.assertEqual(sheet.getpixel((160 + 10, CAP + 45)), (255, 255, 255))


class ImportOrderTests(unittest.TestCase):
    def test_room_blocking_imports_first(self):
        """artist re-exports sheets, which needs blocking_sketch → room_blocking → artist: no cycle at import."""
        root = Path(__file__).resolve().parents[1]
        run = subprocess.run([sys.executable, '-c', 'import lib.studio.room_blocking'], cwd=root, capture_output=True)
        self.assertEqual(run.returncode, 0, run.stderr.decode())


if __name__ == '__main__':
    unittest.main()
