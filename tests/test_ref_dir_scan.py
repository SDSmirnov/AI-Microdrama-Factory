"""The ref dir also holds room-views' QA summary and the sketches' .scene.json sidecars: neither is a ref."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.core.utils import ROOM_QA_SUMMARY, ref_jsons
from lib.studio import room_qa
from lib.studio.critic import load_ref_catalog


class RefDirScanTests(unittest.TestCase):
    def test_only_ref_jsons_are_listed_and_catalogued(self):
        with tempfile.TemporaryDirectory() as d:
            ref_dir = Path(d)
            (ref_dir / 'groom.json').write_text(json.dumps({'name': 'Groom', 'type': 'Character'}))
            (ref_dir / ROOM_QA_SUMMARY).write_text(json.dumps({'rooms': {}}))
            (ref_dir / 'hall-view-from-left-wall.sketch.scene.json').write_text(json.dumps({'meshes': []}))
            self.assertEqual([p.name for p in ref_jsons(ref_dir)], ['groom.json'])
            self.assertEqual({e['json']['name'] for e in load_ref_catalog(ref_dir).values()}, {'Groom'})
        self.assertEqual(room_qa.QA_SUMMARY_NAME, ROOM_QA_SUMMARY)


if __name__ == '__main__':
    unittest.main()
