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
from lib.studio.director import align_scene_prompts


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


class AlignWithoutVideoDescTests(unittest.TestCase):
    def test_a_ref_without_video_visual_desc_falls_back_to_its_visual_desc(self):
        """A ref whose enrichment failed has no video_visual_desc: the KeyError dropped the scene's alignment."""
        class LLM:
            def make_json(self, prompt, schema=None):
                self.prompt = prompt
                return {'panels': []}
        llm = LLM()
        scene = {'scene_id': 1, 'panels': [{'panel_index': 1, 'references': ['Groom']}]}
        align_scene_prompts(scene, {'groom': {'visual_desc': 'tall, grey suit'}}, llm)
        self.assertIn('tall, grey suit', llm.prompt)


class AlignKeepsTheCameraHeaderTests(unittest.TestCase):
    """consistency rewrites visual text after annotate wrote its camera header."""
    HEADER = 'MCU 50mm eye-level cam@bar-counter'

    def _align(self, start, end):
        class LLM:
            def make_json(self, prompt, schema=None):
                return {'panels': [{'panel_index': 1, 'visual_start': start, 'visual_end': end,
                                    'lights_and_camera': 'warm key'}]}
        panel = {'panel_index': 1, 'references': ['Alisa'],
                 'visual_start': f'{self.HEADER}\nAlisa: grey eyes.', 'visual_end': f'{self.HEADER}\nAlisa: sits.'}
        align_scene_prompts({'scene_id': 1, 'panels': [panel]}, {}, LLM())
        return panel

    def test_the_header_is_restored(self):
        panel = self._align('Alisa: green eyes.', 'MS 35mm high-angle\nAlisa: sits, green eyes.')
        self.assertEqual(panel['visual_start'], f'{self.HEADER}\nAlisa: green eyes.')
        self.assertEqual(panel['visual_end'], f'{self.HEADER}\nAlisa: sits, green eyes.')
        self.assertEqual(panel['lights_and_camera'], 'warm key')

    def test_added_geometry_is_kept_out(self):
        with self.assertLogs('lib.studio.director', 'WARNING'):
            panel = self._align('Alisa: frame-left, green eyes.', 'Alisa: sits 1.2 m from the camera.')
        self.assertEqual(panel['visual_start'], f'{self.HEADER}\nAlisa: grey eyes.')
        self.assertEqual(panel['visual_end'], f'{self.HEADER}\nAlisa: sits.')


if __name__ == '__main__':
    unittest.main()
