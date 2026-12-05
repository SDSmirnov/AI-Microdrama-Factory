"""analyze_video sends each item as what it is: a data URL as media, a path by its type, anything else as text."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.llm.openrouter import OpenRouterLLM

REPLY = {'choices': [{'message': {'content': '{"ok": true}'}, 'finish_reason': 'stop'}]}


class AnalyzeVideoPartsTests(unittest.TestCase):
    def _parts(self, video, refs=None):
        llm = OpenRouterLLM(api_key='k', text_model='t', image_model='i')
        with mock.patch.object(llm, '_post_openrouter', return_value=REPLY) as post:
            self.assertEqual(llm.analyze_video(video, 'judge it', refs=refs), {'ok': True})
        return [(p['type'], p.get('text')) for p in post.call_args.args[0]['messages'][0]['content']]

    def test_data_urls_in_a_list_are_media_not_text(self):
        parts = self._parts(['data:video/mp4;base64,AAAA', 'data:image/png;base64,AAAA'])
        self.assertEqual(parts, [('input_video', None), ('image_url', None), ('text', 'judge it')])

    def test_paths_go_by_their_type_and_prose_stays_text(self):
        prose = 'Compare the faces.\n' + 'x' * 5000  # an overlong name made Path.exists raise on Python 3.13
        with tempfile.TemporaryDirectory() as d:
            clip, still = Path(d) / 'clip.mp4', Path(d) / 'ref.png'
            clip.write_bytes(b'mp4')
            still.write_bytes(b'png')
            parts = self._parts([str(clip), prose], refs=[str(still), 'y' * 5000])
        self.assertEqual([t for t, _ in parts], ['image_url', 'text', 'input_video', 'text', 'text'])
        self.assertEqual(parts[3][1], prose)


if __name__ == '__main__':
    unittest.main()
