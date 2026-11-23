"""GrokAnimator (xai_sdk) sends its own settings and each panel's duration."""
import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.animation import grok


class _Video:
    def __init__(self):
        self.calls = []

    async def generate(self, **kw):
        self.calls.append(kw)
        return SimpleNamespace(url='https://cdn/x.mp4')


class GrokAnimatorParamsTests(unittest.TestCase):
    def _send(self, animator, meta):
        client = SimpleNamespace(video=_Video())
        with tempfile.TemporaryDirectory() as d:
            img = Path(d) / '001_01_static.png'
            img.write_bytes(b'png')
            task = animator._task(meta, img, Path(d) / 'clip.mp4')
            asyncio.run(grok._generate_batch(client, [task], animator.model, animator.aspect_ratio, animator.resolution))
        return client.video.calls[0]

    def test_constructor_settings_reach_the_api(self):
        a = grok.GrokAnimator(api_key='k', model='grok-x', aspect_ratio='16:9', resolution='480p')
        call = self._send(a, {'motion_prompt': 'go'})
        self.assertEqual((call['model'], call['aspect_ratio'], call['resolution']),
                         ('grok-x', '16:9', '480p'))

    def test_panel_duration_wins_and_is_clamped(self):
        a = grok.GrokAnimator(api_key='k', duration=6)
        self.assertEqual(self._send(a, {'duration': 4})['duration'], 4)
        self.assertEqual(self._send(a, {'duration': 30})['duration'], 15)  # image-to-video cap, no refs
        self.assertEqual(self._send(a, {})['duration'], 6)


    def test_prompt_comes_from_shared_builder(self):
        a = grok.GrokAnimator(api_key='k')
        prompt = self._send(a, {'motion_prompt': 'Anna turns her head 30 deg', 'duration': 4})['prompt']
        self.assertIn('Anna turns her head 30 deg', prompt)
        self.assertNotIn('Filming Action Movie', prompt)
        self.assertIn('4', prompt.split('ACTION TIMING:')[1].split('LIGHTING:')[0])



class GrokTakesTests(unittest.TestCase):
    """The default provider also leaves the prompt beside the clip and one takes.jsonl line per attempt."""

    def _animate(self, download):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = Path(tmp.name)
        img = d / '001_01_static.png'
        img.write_bytes(b'png')
        client = SimpleNamespace(video=_Video())
        with mock.patch.object(grok.xai_sdk, 'AsyncClient', return_value=client), \
                mock.patch.object(grok, '_download', side_effect=download):
            grok.GrokAnimator(api_key='k').animate(img, None, {'motion_prompt': 'go', 'duration': 4}, 1, d / 'clips')
        clips = d / 'clips'
        return clips, [json.loads(line) for line in (clips / 'takes.jsonl').read_text().splitlines()]

    def test_success(self):
        clips, (take,) = self._animate(lambda url, out: out.write_bytes(b'mp4'))
        self.assertEqual((take['clip'], take['status'], take['seconds']), ('clip_01_001.mp4', 'ok', 4))
        self.assertEqual((clips / 'clip_01_001.prompt.txt').read_text(), take['prompt'])

    def test_failed_download_is_an_error_take(self):
        def fail(url, out):
            raise OSError('connection reset')
        _, (take,) = self._animate(fail)
        self.assertEqual(take['status'], 'error')
        self.assertIn('connection reset', take['error'])

if __name__ == '__main__':
    unittest.main()
