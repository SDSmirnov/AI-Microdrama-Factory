"""Artist ref contents behavior."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from PIL import Image
from lib.core.project import Project
from lib.studio.artist.panels import _build_ref_contents


def _tmpdir(case):
    path = Path(tempfile.mkdtemp())
    case.addCleanup(shutil.rmtree, path, ignore_errors=True)
    return path


class StableRefOrder(unittest.TestCase):
    def test_refs_keep_declared_order(self):
        tmp = _tmpdir(self)
        project = Project(output_dir=tmp, ref_dir=tmp, panels_dir=tmp)
        names = ['Zed', 'Anna', 'Room-View-From-Entrance', 'Mike']
        for n in names:
            Image.new('RGB', (4, 4)).save(tmp / f'{n}.png')
            project.character_images[n] = str(tmp / f'{n}.png')
        panel = {'references': ['Zed', 'Anna', 'Zed', 'Mike'], 'location_references': ['Room-View-From-Entrance']}
        contents, opened = _build_ref_contents(panel, project)
        for img in opened:
            img.close()
        labels = [c for c in contents[1:] if isinstance(c, str)]
        self.assertEqual([l.split('"')[1] for l in labels], ['Zed', 'Anna', 'Mike', 'Room-View-From-Entrance'])


class DutchRefTests(unittest.TestCase):
    def test_a_dutch_panel_tilts_location_refs_only(self):
        tmp = _tmpdir(self)
        project = Project(output_dir=tmp, ref_dir=tmp, panels_dir=tmp)
        for n, kind in (('Anna', 'Character'), ('Room-View-From-Entrance', 'Room')):
            img = Image.new('RGB', (90, 160), 'white')
            img.paste((0, 0, 0), (0, 0, 45, 160))  # a vertical edge down the middle
            img.save(tmp / f'{n}.png')
            (tmp / f'{n}.json').write_text(json.dumps({'type': kind}))
            project.character_images[n] = str(tmp / f'{n}.png')
        panel = {'references': ['Anna'], 'location_references': ['Room-View-From-Entrance'],
                 'drama_requirements': {'camera_angle': 'Dutch-angle'}}
        contents, opened = _build_ref_contents(panel, project)
        self.addCleanup(lambda: [img.close() for img in opened])
        anna, room = [c for c in contents if isinstance(c, Image.Image)]
        self.assertEqual(room.size, (90, 160))
        top, bottom = (next(x for x in range(90) if room.getpixel((x, y))[0] > 128) for y in (5, 154))
        self.assertGreater(top, bottom + 10)  # the edge leans: clockwise roll
        self.assertTrue(all(room.getpixel(p)[0] > 128 for p in ((89, 0), (89, 159))))  # no black corners
        self.assertEqual(anna.getpixel((44, 5)), (0, 0, 0))
