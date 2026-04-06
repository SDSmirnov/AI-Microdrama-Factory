"""Account-level API failures stop the run instead of failing every later call."""
import json
import unittest
from unittest import mock

import requests

from lib.llm import base as base_mod
from lib.llm.base import retry_on_errors


def _raising(message):
    calls = []

    @retry_on_errors(max_retries=3, backoff_factor=0)
    def call():
        calls.append(1)
        raise RuntimeError(message)
    return call, calls


class FatalApiErrorTests(unittest.TestCase):
    def test_payment_required_and_bad_key_exit_without_retry(self):
        for message in ('402 Client Error: Payment Required for url: https://x',
                        '401 Client Error: Unauthorized for url: https://x',
                        '403 Client Error: Forbidden for url: https://x — '
                        '{"error":{"code":403,"message":"Key limit exceeded"}}'):
            call, calls = _raising(message)
            with self.assertRaises(SystemExit):
                call()
            self.assertEqual(len(calls), 1)

    def test_other_client_errors_stay_ordinary_exceptions(self):
        call, calls = _raising('403 Client Error: Forbidden for url: https://x — '
                               '{"error":{"code":403,"message":"Input was flagged"}}')
        with self.assertRaises(RuntimeError):
            call()
        self.assertEqual(len(calls), 1)


class _Resp:
    def __init__(self, status):
        self.status_code = status


def _http_error(status, body):
    return requests.HTTPError(f"{status} Client Error — {body}", response=_Resp(status))


class StatusCodeTests(unittest.TestCase):
    def _calls(self, exc):
        calls = []

        @retry_on_errors(max_retries=3, backoff_factor=2)
        def call():
            calls.append(1)
            raise exc
        return call, calls

    def test_bad_request_mentioning_500_is_not_retried(self):
        call, calls = self._calls(_http_error(400, '{"message":"max_tokens must be <= 500"}'))
        with self.assertRaises(Exception):
            call()
        self.assertEqual(len(calls), 1)

    def test_bad_request_mentioning_402_is_not_fatal(self):
        call, calls = self._calls(_http_error(400, '{"message":"max_tokens must be <= 402"}'))
        with self.assertRaises(requests.HTTPError):
            call()
        self.assertEqual(len(calls), 1)

    def test_status_403_is_fatal_only_at_a_limit(self):
        call, _ = self._calls(_http_error(403, 'Key limit exceeded'))
        with self.assertRaises(SystemExit):
            call()
        call, _ = self._calls(_http_error(403, 'flagged at token 402'))
        with self.assertRaises(requests.HTTPError):
            call()

    def test_a_reply_body_broken_at_character_401_is_not_fatal(self):
        resp = requests.Response()
        resp.status_code, resp._content = 200, ('{"a": "' + 'x' * 392 + '" "b": 1}').encode()
        with self.assertRaises(json.JSONDecodeError) as broken:
            resp.json()
        self.assertIn('char 401', str(broken.exception))
        call, _ = self._calls(broken.exception)
        with self.assertRaises(json.JSONDecodeError):
            call()

    def test_status_503_is_retried(self):
        with mock.patch.object(base_mod.time, 'sleep') as sleep, \
                mock.patch.object(base_mod.random, 'uniform', return_value=0):
            call, calls = self._calls(_http_error(503, 'Service Unavailable'))
            with self.assertRaises(Exception):
                call()
        self.assertEqual(len(calls), 3)
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [2, 4])

    def test_status_504_is_retried(self):
        with mock.patch.object(base_mod.time, 'sleep'), mock.patch.object(base_mod.random, 'uniform', return_value=0):
            call, calls = self._calls(_http_error(504, 'Gateway Timeout'))
            with self.assertRaises(Exception):
                call()
        self.assertEqual(len(calls), 3)

    def test_min_backoff_env_floors_the_factor(self):
        with mock.patch.dict(base_mod.os.environ, {'AI_MIN_BACKOFF': '5'}), \
                mock.patch.object(base_mod.time, 'sleep') as sleep, \
                mock.patch.object(base_mod.random, 'uniform', return_value=0):
            call, _ = self._calls(_http_error(503, 'Service Unavailable'))
            with self.assertRaises(Exception):
                call()
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [5, 25])

    def test_status_402_is_fatal(self):
        call, calls = self._calls(_http_error(402, 'Payment Required'))
        with self.assertRaises(SystemExit):
            call()
        self.assertEqual(len(calls), 1)

    def test_in_flight_budget_402_waits_then_succeeds(self):
        exc = _http_error(402, '{"error":{"metadata":{"reason":"in_flight_budget_exhausted"}}}')
        calls = []

        @retry_on_errors(max_retries=3, backoff_factor=2)
        def call():
            calls.append(1)
            if len(calls) < 3:
                raise exc
            return 'ok'
        with mock.patch.object(base_mod.time, 'sleep') as sleep:
            self.assertEqual(call(), 'ok')
        self.assertEqual(sleep.call_count, 2)

    def test_in_flight_budget_402_stops_after_its_waits(self):
        call, calls = self._calls(_http_error(402, '{"reason":"in_flight_budget_exhausted"}'))
        with mock.patch.object(base_mod.time, 'sleep'), self.assertRaises(SystemExit):
            call()
        self.assertEqual(len(calls), base_mod.IN_FLIGHT_WAITS + 1)


class ErrorBodyTests(unittest.TestCase):
    def test_openrouter_errors_carry_the_response_message(self):
        import requests
        from lib.llm.openrouter import _raise_with_body

        resp = requests.Response()
        resp.status_code, resp.url = 403, 'https://openrouter.ai/api/v1/chat/completions'
        resp._content = b'{"error":{"code":403,"message":"Key limit exceeded"}}'
        with self.assertRaises(requests.HTTPError) as ctx:
            _raise_with_body(resp)
        self.assertIn('Key limit exceeded', str(ctx.exception))


