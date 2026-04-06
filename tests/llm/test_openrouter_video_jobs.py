"""Openrouter video jobs behavior."""
import unittest
from unittest import mock
import requests
import lib.llm.base as base_mod
import lib.llm.openrouter as or_mod
from lib.llm.openrouter import OpenRouterLLM


class _Resp:
    def __init__(self, payload=None, status=200, content=b''):
        self._payload, self.status_code, self.content, self.text = payload, status, content, 'body'

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f'{self.status_code} Server Error', response=self)

    def json(self):
        return self._payload


class VideoJobTests(unittest.TestCase):
    def _run(self, gets):
        llm = OpenRouterLLM(api_key='sk-test', text_model='t', image_model='')
        urls = []

        def fake_get(url, headers=None, timeout=None):
            urls.append((url, headers.get('Authorization')))
            return gets.pop(0)

        job = {'id': 'j', 'polling_url': 'https://openrouter.ai/api/v1/videos/j', 'status': 'pending'}
        with mock.patch.object(or_mod.requests, 'post', return_value=_Resp(job)), \
                mock.patch.object(or_mod.requests, 'get', side_effect=fake_get), \
                mock.patch.object(or_mod.time, 'sleep'), mock.patch.object(base_mod.time, 'sleep'):
            return llm.generate_video('p', b'\x89PNG', poll_interval=0), urls

    def test_transient_poll_error_does_not_lose_the_paid_job(self):
        content = 'https://openrouter.ai/api/v1/videos/j/content?index=0'
        video, urls = self._run([_Resp(status=502),
                                 _Resp({'status': 'completed', 'unsigned_urls': [content]}),
                                 _Resp(content=b'mp4')])
        self.assertEqual(video, b'mp4')
        # unsigned_urls are not presigned: the download carries the API key
        self.assertEqual(urls[-1], (content, 'Bearer sk-test'))

    def test_submit_error_keeps_the_body(self):
        llm = OpenRouterLLM(api_key='sk-test', text_model='t', image_model='')
        with mock.patch.object(or_mod.requests, 'post', return_value=_Resp(status=400)):
            with self.assertRaisesRegex(requests.HTTPError, 'body'):
                llm.generate_video('p', b'\x89PNG')
