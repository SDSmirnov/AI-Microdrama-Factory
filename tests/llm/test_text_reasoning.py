"""AI_TEXT_REASONING_EFFORT: how hard the text model thinks."""
import os
import types
import unittest
from unittest import mock

import requests

from lib.llm import text_only
from lib.llm.gemini import GeminiLLM
from lib.llm.openrouter import OpenRouterLLM

REPLY = {'choices': [{'message': {'content': '{}'}, 'finish_reason': 'stop'}]}


def _openrouter(effort: str) -> OpenRouterLLM:
    llm = OpenRouterLLM(api_key='k', text_model='t', image_model='i')
    llm.text_reasoning_effort = effort
    return llm


class OpenRouterTests(unittest.TestCase):
    def _sent(self, effort: str, call) -> list[dict]:
        llm = _openrouter(effort)
        with mock.patch.object(llm, '_post_openrouter', return_value=REPLY) as post:
            call(llm)
        return [c.args[0] for c in post.call_args_list]

    def test_json_and_text_send_the_effort_and_keep_the_reply_budget(self):
        for call in (lambda llm: llm.make_json('P', max_tokens=1000), lambda llm: llm.make_text('P', max_tokens=1000)):
            [sent] = self._sent('high', call)
            self.assertEqual((sent['reasoning'], sent['max_tokens']), ({'effort': 'high'}, 1000))

    def test_unset_sends_nothing(self):
        [sent] = self._sent('', lambda llm: llm.make_json('P'))
        self.assertNotIn('reasoning', sent)

    def test_a_thinking_cap_wins(self):
        [sent] = self._sent('high', lambda llm: llm.make_json('P', reasoning_tokens=300))
        self.assertEqual(sent['reasoning'], {'max_tokens': 300})

    def test_a_model_that_rejects_it_is_called_without_it_from_then_on(self):
        llm = _openrouter('high')
        rejected = requests.HTTPError('400 Client Error — reasoning is not supported',
                                      response=mock.Mock(status_code=400))
        with mock.patch.object(llm, '_post_openrouter', side_effect=[rejected, REPLY, REPLY]) as post:
            llm.make_json('P')
            llm.make_json('P')
        self.assertEqual(['reasoning' in c.args[0] for c in post.call_args_list], [True, False, False])

    def test_the_judge_keeps_its_own_effort(self):
        def judge(llm):
            llm.reasoning_effort = 'low'
            llm.analyze_image(image=b'\x89PNG', prompt='judge', schema={'type': 'object'})
        [sent] = self._sent('high', judge)
        self.assertEqual(sent['reasoning'], {'effort': 'low'})


class OpenCodeTests(unittest.TestCase):
    def _session_model(self, effort: str, model: str = 'openrouter/a/b', **listing) -> dict | None:
        """The model the session is opened with."""
        llm = text_only.OpenCodeLLM(lambda: None, model)
        llm.text_reasoning_effort = effort
        replies = {'/api/model': {'data': [{'providerID': 'openrouter', 'id': 'a/b', **listing}]},
                   '/api/session': {'data': {'id': 'ses_1'}}}
        with mock.patch.object(llm, '_request', side_effect=lambda method, path, *a, **kw: replies[path]) as request:
            llm._open_session()
        return request.call_args.args[2].get('model')

    def test_the_effort_is_the_session_models_variant(self):
        self.assertEqual(self._session_model('xhigh', variants=[{'id': 'low'}, {'id': 'xhigh'}]),
                         {'providerID': 'openrouter', 'id': 'a/b', 'variant': 'xhigh'})

    def test_unset_sends_no_variant(self):
        self.assertNotIn('variant', self._session_model('', variants=[{'id': 'low'}]))

    def test_an_effort_the_model_does_not_list_is_dropped_with_a_warning(self):
        for listing in ({'variants': [{'id': 'low'}]}, {'variants': []}, {}):
            with self.assertLogs(text_only.logger, 'WARNING') as logs:
                self.assertNotIn('variant', self._session_model('high', **listing))
            self.assertIn("'high'", logs.output[0])

    def test_the_server_default_model_takes_no_effort(self):
        with self.assertLogs(text_only.logger, 'WARNING') as logs:
            self.assertIsNone(self._session_model('high', model=''))
        self.assertIn('AI_TEXT_LLM_MODEL', logs.output[0])


class OtherBackendTests(unittest.TestCase):
    def test_gemini_sends_a_thinking_level(self):
        for call in (lambda llm: llm.make_json('P'), lambda llm: llm.make_text('P')):
            for effort, expected in (('high', {'thinking_level': 'HIGH'}), ('', None)):
                llm = GeminiLLM(api_key='k')
                llm.text_reasoning_effort = effort
                with mock.patch.object(llm.client.models, 'generate_content',
                                       return_value=types.SimpleNamespace(text='{}')) as gen:
                    call(llm)
                self.assertEqual(gen.call_args.kwargs['config'].get('thinking_config'), expected)

    def test_openai_compat_sends_reasoning_effort(self):
        with mock.patch.dict(os.environ, {'AI_TEXT_BASE_URL': 'http://localhost:1/v1'}):
            llm = text_only.OpenAICompatLLM(lambda: None, 'local')
        for effort in ('high', ''):
            llm.text_reasoning_effort = effort
            with mock.patch.object(text_only, '_post_json', return_value=REPLY) as post:
                llm.make_text('P')
            self.assertEqual(post.call_args.args[1].get('reasoning_effort', ''), effort)
