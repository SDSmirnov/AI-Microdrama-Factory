"""Text-only backends (AI_TEXT_LLM): text goes to the local server, everything else to the --llm backend,
which is built only when needed. HTTP is mocked; the opencode API shapes were measured on opencode v2.2.0."""
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.commands import common
from lib.core.project import Project
from lib.llm import text_only
from lib.llm.debug import LogDebugLLM
from lib.llm.text_only import EMPTY_DIR, OpenAICompatLLM, OpenCodeLLM, make_text_llm

SCHEMA = {'type': 'object', 'properties': {'a': {'type': 'integer'}}, 'required': ['a']}


def _resp(payload=None, status=200):
    r = requests.Response()
    r.status_code = status
    r._content = b'' if payload is None else json.dumps(payload).encode()
    return r


def _chat(text):
    return _resp({'choices': [{'message': {'content': text}}]})


def _sse(*chunks) -> requests.Response:
    """A streamed chat completion: a keep-alive comment, an `event:` line, each chunk as `data:`, then [DONE]."""
    lines = [': keep-alive', 'event: message', *(f'data: {json.dumps(c)}' for c in chunks), 'data: [DONE]']
    r = _resp()
    r._content, r._content_consumed = '\n\n'.join(lines).encode(), True
    return r


def _delta(text=None, finish=None):
    return {'model': 'qwen3:32b', 'choices': [{'delta': {'content': text} if text else {}, 'finish_reason': finish}]}


STREAMED = (_delta('{"a": '), _delta('1}'), _delta(finish='stop'),
            {'model': 'qwen3:32b', 'choices': [], 'usage': {'prompt_tokens': 5, 'completion_tokens': 3}})


def _traced(llm_call) -> list[dict]:
    """The trace events `llm_call()` writes."""
    log = Path(tempfile.mkdtemp()) / 'trace.jsonl'
    with mock.patch.dict(os.environ, {'AI_LLM_TRACE': str(log)}):
        llm_call()
    return [json.loads(line) for line in log.read_text().splitlines()]


class _FakeServer:
    """opencode v2: model list, session create/delete, generate replies in order."""

    def __init__(self, *replies, models=(('opencode', 'free'),)):
        self.replies, self.models, self.calls = list(replies), models, []

    def __call__(self, method, url, json=None, auth=None, timeout=None):
        self.calls.append((method, url, json))
        if url.endswith('/api/model'):
            return _resp({'data': [{'providerID': p, 'id': m} for p, m in self.models]})
        if url.endswith('/api/session'):
            return _resp({'data': {'id': 'ses_1'}})
        if url.endswith('/generate'):
            return _resp({'data': {'text': self.replies.pop(0)}})
        return _resp(status=204)

    def prompts(self):
        return [body['prompt'] for _, url, body in self.calls if url.endswith('/generate')]


class OpenCodeTests(unittest.TestCase):
    def _llm(self, server, model='opencode/free', system_prompt='SYS', delegate=None):
        env = {'AI_TEXT_LLM_MODEL': model, 'AI_OPENCODE_URL': 'http://oc:1', 'OPENCODE_SERVER_PASSWORD': 'pw'}
        with mock.patch.dict(os.environ, env):
            llm = make_text_llm('opencode', delegate or mock.Mock(side_effect=AssertionError('built')),
                                system_prompt)
        mock.patch.object(text_only.requests, 'request', side_effect=server).start()
        return llm

    def setUp(self):
        mock.patch.object(text_only.atexit, 'register').start()  # no session-delete hooks at test exit
        self.addCleanup(mock.patch.stopall)

    def test_generate_is_traced_and_session_calls_are_not(self):
        llm = self._llm(_FakeServer('{"a": 1}'))
        events = _traced(lambda: llm.make_json('Do it', schema=SCHEMA))
        self.assertEqual([e['type'] for e in events], ['request', 'response'])
        self.assertEqual(events[0]['url'], 'http://oc:1/api/session/ses_1/generate')
        self.assertEqual(events[1]['data'], {'data': {'text': '{"a": 1}'}})

    def test_json_prompt_carries_system_prompt_and_schema(self):
        server = _FakeServer('{"a": 1}')
        self.assertEqual(self._llm(server).make_json('Do it', schema=SCHEMA), {'a': 1})
        prompt = server.prompts()[0]
        self.assertIn('## SYSTEM PROMPT\nSYS', prompt)
        self.assertIn('## PROMPT\nDo it', prompt)
        self.assertIn(json.dumps(SCHEMA), prompt)

    def test_session_is_opened_once_in_an_empty_dir_with_the_model(self):
        server = _FakeServer('one', 'two')
        llm = self._llm(server)
        llm.make_text('x')
        llm.make_text('y')
        sessions = [body for method, url, body in server.calls if url.endswith('/api/session')]
        self.assertEqual(sessions, [{'title': 'ai-microdrama-factory', 'location': {'directory': str(EMPTY_DIR)},
                                     'model': {'providerID': 'opencode', 'id': 'free'}}])

    def test_model_id_may_contain_slashes(self):
        server = _FakeServer('ok', models=(('openrouter', 'google/gemini-x'),))
        self._llm(server, model='openrouter/google/gemini-x').make_text('x')
        self.assertIn({'providerID': 'openrouter', 'id': 'google/gemini-x'},
                      [body.get('model') for _, url, body in server.calls if url.endswith('/api/session')])

    def test_unknown_model_stops_before_any_generate(self):
        server = _FakeServer(models=(('opencode', 'other'),))
        with self.assertRaises(SystemExit):
            self._llm(server).make_text('x')
        self.assertEqual(server.prompts(), [])

    def test_no_model_uses_server_default_without_listing(self):
        server = _FakeServer('ok')
        self._llm(server, model='').make_text('x')
        self.assertFalse(any(url.endswith('/api/model') for _, url, _ in server.calls))

    def test_missing_required_key_is_reasked_with_the_reason(self):
        server = _FakeServer('{"b": 1}', '{"a": 2}')
        self.assertEqual(self._llm(server).make_json('Do it', schema=SCHEMA), {'a': 2})
        self.assertIn('lacked the required keys a', server.prompts()[1])

    def test_invalid_json_on_every_attempt_raises(self):
        server = _FakeServer(*['not json'] * text_only.JSON_ATTEMPTS)
        with self.assertRaises(json.JSONDecodeError):
            self._llm(server).make_json('Do it', schema=SCHEMA)

    def test_partial_reply_is_returned_after_last_attempt(self):
        server = _FakeServer(*['{"b": 1}'] * text_only.JSON_ATTEMPTS)
        self.assertEqual(self._llm(server).make_json('Do it', schema=SCHEMA), {'b': 1})

    def test_wrong_password_stops(self):
        llm = self._llm(lambda *a, **kw: _resp({'message': 'Authentication required'}, 401), model='')
        with self.assertRaises(SystemExit):
            llm.make_text('x')

    def test_no_server_stops_with_hint(self):
        def refuse(*a, **kw):
            raise requests.ConnectionError('Connection refused')
        with self.assertRaises(SystemExit) as cm:
            self._llm(refuse, model='').make_text('x')
        self.assertIn('opencode serve', str(cm.exception))

    def test_model_without_provider_is_rejected(self):
        with mock.patch.dict(os.environ, {'AI_TEXT_LLM_MODEL': 'free'}), self.assertRaises(SystemExit):
            make_text_llm('opencode', mock.Mock())

    def test_images_go_to_the_delegate_built_once(self):
        backend = mock.Mock()
        backend.make_image.return_value = b'png'
        factory = mock.Mock(return_value=backend)
        llm = self._llm(_FakeServer(), delegate=factory)
        self.assertEqual(llm.make_image('p', refs=[1]), b'png')
        backend.make_image.assert_called_once_with('p', refs=[1])
        self.assertIs(llm.image_model, backend.image_model)
        factory.assert_called_once_with()


class OpenAICompatTests(unittest.TestCase):
    ENV = {'AI_TEXT_LLM_MODEL': 'qwen3:32b', 'AI_TEXT_BASE_URL': 'http://localhost:11434/v1/',
           'AI_TEXT_API_KEY': 'k'}

    def _post(self, *replies):
        post = mock.patch.object(text_only.requests, 'post', side_effect=[_chat(r) for r in replies]).start()
        self.addCleanup(mock.patch.stopall)
        with mock.patch.dict(os.environ, self.ENV):
            return make_text_llm('openai-compat', mock.Mock(), 'SYS'), post

    def test_json_payload_uses_server_schema_and_no_token_cap(self):
        llm, post = self._post('{"a": 1}')
        self.assertEqual(llm.make_json('Do it', schema=SCHEMA, max_tokens=100000), {'a': 1})
        (url,), kw = post.call_args
        self.assertEqual(url, 'http://localhost:11434/v1/chat/completions')
        self.assertEqual(kw['headers'], {'Authorization': 'Bearer k'})
        payload = kw['json']
        self.assertEqual(payload['model'], 'qwen3:32b')
        self.assertEqual(payload['messages'], [{'role': 'system', 'content': 'SYS'},
                                               {'role': 'user', 'content': 'Do it'}])
        self.assertEqual(payload['response_format']['json_schema']['schema'], SCHEMA)
        self.assertNotIn('max_tokens', payload)

    def test_request_and_reply_are_traced(self):
        llm, _ = self._post('{"a": 1}')
        events = _traced(lambda: llm.make_json('Do it', schema=SCHEMA))
        self.assertEqual([e['type'] for e in events], ['request', 'response'])
        self.assertEqual(events[0]['url'], 'http://localhost:11434/v1/chat/completions')
        self.assertEqual(events[0]['schema'], SCHEMA)
        self.assertEqual(events[1]['status'], 200)

    def test_text_has_no_response_format(self):
        llm, post = self._post('Привет')
        self.assertEqual(llm.make_text('Hi', system_prompt=''), 'Привет')
        payload = post.call_args.kwargs['json']
        self.assertNotIn('response_format', payload)
        self.assertEqual(payload['messages'], [{'role': 'user', 'content': 'Hi'}])

    def _stream(self, *responses, **env):
        post = mock.patch.object(text_only.requests, 'post', side_effect=responses).start()
        self.addCleanup(mock.patch.stopall)
        with mock.patch.dict(os.environ, {**self.ENV, **env}):
            return make_text_llm('openai-compat', mock.Mock(), 'SYS'), post

    def test_stream_is_joined_and_traced_as_one_reply(self):
        llm, post = self._stream(_sse(*STREAMED), AI_TEXT_STREAM='1')
        events = _traced(lambda: self.assertEqual(llm.make_json('Do it', schema=SCHEMA), {'a': 1}))
        kw = post.call_args.kwargs
        self.assertTrue(kw['stream'])
        self.assertEqual((kw['json']['stream'], kw['json']['stream_options']), (True, {'include_usage': True}))
        self.assertEqual(events[1]['data'], {
            'model': 'qwen3:32b', 'usage': {'prompt_tokens': 5, 'completion_tokens': 3},
            'choices': [{'message': {'content': '{"a": 1}'}, 'finish_reason': 'stop'}]})

    def test_unstreamed_by_default(self):
        llm, post = self._post('{"a": 1}')
        llm.make_json('Do it', schema=SCHEMA)
        self.assertNotIn('stream', post.call_args.kwargs)
        self.assertNotIn('stream', post.call_args.kwargs['json'])

    def test_error_chunk_after_200_raises_and_is_traced(self):
        llm, _ = self._stream(_sse(_delta('{"a"'), {'error': {'message': 'out of memory'}}), AI_TEXT_STREAM='1')
        log = Path(tempfile.mkdtemp()) / 'trace.jsonl'
        with mock.patch.dict(os.environ, {'AI_LLM_TRACE': str(log)}), \
                self.assertRaisesRegex(RuntimeError, 'out of memory'):
            llm.make_text('Hi')
        response = json.loads(log.read_text().splitlines()[-1])
        self.assertEqual(response['status'], 200)
        self.assertIn('out of memory', response['error'])

    def test_stream_debug_echoes_and_implies_stream(self):
        llm, post = self._stream(_sse(*STREAMED), AI_TEXT_STREAM_DEBUG='1')
        with mock.patch('sys.stdout', new_callable=io.StringIO) as out:
            self.assertEqual(llm.make_text('Hi'), '{"a": 1}')
        self.assertEqual(out.getvalue(), '{"a": 1}\n')
        self.assertTrue(post.call_args.kwargs['stream'])

    def test_required_settings(self):
        for missing in ('AI_TEXT_LLM_MODEL', 'AI_TEXT_BASE_URL'):
            env = {**self.ENV, missing: ''}
            with self.subTest(missing), mock.patch.dict(os.environ, env), self.assertRaises(SystemExit):
                OpenAICompatLLM(mock.Mock(), os.environ['AI_TEXT_LLM_MODEL'])


class FactoryTests(unittest.TestCase):
    def _project(self, text_llm):
        p = Project()
        p.text_llm, p.openrouter_api_key = text_llm, ''
        return p

    def test_text_llm_wraps_without_needing_the_image_key(self):
        with mock.patch.dict(os.environ, {'AI_TEXT_LLM_MODEL': 'opencode/free'}):
            llm = common._make_llm('openrouter', self._project('opencode'), system_prompt='S')
        self.assertIsInstance(llm, OpenCodeLLM)
        self.assertEqual(llm.system_prompt, 'S')
        with self.assertRaises(SystemExit):  # the missing key surfaces only when an image is asked for
            llm.make_image('p')

    def test_debug_and_manual_are_not_wrapped(self):
        self.assertIsInstance(common._make_llm('debug', self._project('opencode')), LogDebugLLM)

    def test_vision_judge_stays_on_the_image_backend(self):
        project = self._project('opencode')
        project.qa_model = project.text_model
        self.assertIsInstance(common._make_vision_llm('debug', project), LogDebugLLM)
        with mock.patch.object(common, 'OpenRouterLLM') as backend:
            project.openrouter_api_key = 'k'
            self.assertIs(common._make_vision_llm('openrouter', project), backend.return_value)

    def test_unknown_name_stops(self):
        with self.assertRaises(SystemExit):
            make_text_llm('ollama', mock.Mock())


if __name__ == '__main__':
    unittest.main()
