"""
Text-only backends, chosen with AI_TEXT_LLM: make_json / make_text go to a local or OpenAI-style server,
every other job (images, vision judging, speech, video) to the --llm backend they wrap. That backend is
built on first use, so a text-only stage (logic, bible, screenplay) needs no image API key.

AI_TEXT_LLM=openai-compat  POST {AI_TEXT_BASE_URL}/chat/completions — Ollama, LM Studio, vLLM, llama.cpp,
                           any OpenAI-style server. Model AI_TEXT_LLM_MODEL (required), key AI_TEXT_API_KEY
                           (optional). The server enforces the schema (response_format json_schema).
                           AI_TEXT_STREAM=1 streams the reply (SSE), so AI_TEXT_TIMEOUT bounds the wait between
                           chunks, not the whole reply; AI_TEXT_STREAM_DEBUG=1 also echoes it to stdout as it comes.
AI_TEXT_LLM=opencode       A running `opencode serve` (v2 API) at AI_OPENCODE_URL, password
                           OPENCODE_SERVER_PASSWORD (start the server with the same variable). One session,
                           replies from POST /api/session/{id}/generate. That endpoint takes a prompt only —
                           no system prompt, schema, temperature or token cap (v2.2.0; no other endpoint takes a
                           schema for text) — so the system prompt and schema go into the prompt and the reply is
                           checked here. Model AI_TEXT_LLM_MODEL =
                           <provider>/<model> as opencode lists it (server default when unset).
                           AI_TEXT_REASONING_EFFORT = one of the model's variants (GET /api/model), set on the
                           session; an unlisted one is dropped with a warning that names the listed ones.

AI_TEXT_LLM_MODEL is separate from AI_TEXT_MODEL: AI_QA_MODEL and the vision judges fall back to
AI_TEXT_MODEL on the image backend, where a local model name would not exist.
"""
import atexit
import json
import logging
import os
import tempfile
import threading
from abc import abstractmethod
from functools import cached_property, partial
from pathlib import Path
from typing import Callable, Iterator

import requests

from lib.llm.base import JSON_ATTEMPTS, BaseLLM, RateLimiter, parse_json, retry_on_errors
from lib.llm import trace
from lib.llm.openrouter import OpenRouterLLM, _post_json, _raise_with_body

logger = logging.getLogger(__name__)

TEMPERATURE = {True: 0.5, False: 0.7}  # json_mode → temperature, same as OpenRouterLLM
TEXT_RPM = int(os.getenv('AI_TEXT_RPM', '60'))  # local servers queue anyway; a provider's 429 still retries
TEXT_TIMEOUT = int(os.getenv('AI_TEXT_TIMEOUT', '600'))  # seconds: a long chunk on a local model is slow


def _env_flag(name: str) -> bool:
    return os.getenv(name, '').strip().lower() not in ('', '0', 'false', 'no')


def _sse_events(resp: requests.Response) -> Iterator[dict]:
    """The JSON chunks of a server-sent-events body, up to `data: [DONE]`."""
    for line in resp.iter_lines():
        if not line.startswith(b'data:'):
            continue  # blank separators, `: keep-alive` comments, `event:` lines
        data = line[5:].strip()
        if data == b'[DONE]':
            return
        yield json.loads(data)


def _fold_stream(resp: requests.Response, echo: bool = False) -> dict:
    """A streamed chat completion as the unstreamed reply: joined content, last finish_reason, model, usage.
    `echo` prints each content delta to stdout as it arrives (parallel calls interleave)."""
    parts, finish, model, usage = [], None, None, None
    for chunk in _sse_events(resp):
        if error := chunk.get('error'):  # a server failing mid-reply sends it as a chunk, after the 200
            raise RuntimeError(f"stream error: {error}")
        model = chunk.get('model') or model
        usage = chunk.get('usage') or usage
        for choice in chunk.get('choices') or []:  # the include_usage chunk has none
            if text := (choice.get('delta') or {}).get('content'):
                parts.append(text)
                if echo:
                    print(text, end='', flush=True)
            finish = choice.get('finish_reason') or finish
    if echo:
        print(flush=True)
    return {'model': model, 'usage': usage,
            'choices': [{'message': {'content': ''.join(parts)}, 'finish_reason': finish}]}


def _missing_required(result, schema: dict | None) -> list[str]:
    """Top-level required keys the reply lacks: the only check without a jsonschema dependency."""
    if not schema or not isinstance(result, dict):
        return []
    return [k for k in schema.get('required', []) if k not in result]


class TextOnlyLLM(BaseLLM):
    """make_json / make_text through _complete; the rest goes to the --llm backend."""

    def __init__(self, make_delegate: Callable[[], BaseLLM], text_model: str, system_prompt: str = ''):
        self._make_delegate = make_delegate
        self.text_model = text_model  # the model that answers, for logs and QA records
        self.system_prompt = system_prompt
        self.text_limiter = RateLimiter(TEXT_RPM)

    @cached_property
    def delegate(self) -> BaseLLM:
        return self._make_delegate()

    def __getattr__(self, name):  # image_model, generate_video, seeds, … of the wrapped backend
        if name.startswith('_') or name == 'delegate':
            raise AttributeError(name)
        return getattr(self.delegate, name)

    @abstractmethod
    def _complete(self, prompt: str, system_prompt: str, schema: dict | None, json_mode: bool) -> str:
        """One raw reply from the server."""

    def _ask(self, prompt: str, system_prompt: str, schema: dict | None, json_mode: bool) -> str:
        @retry_on_errors(max_retries=3, backoff_factor=2)
        def call():
            self.text_limiter.acquire()
            return self._complete(prompt, system_prompt, schema, json_mode)
        return call()

    def make_json(self, prompt: str, schema: dict = None, max_tokens: int = 32000) -> dict:
        """max_tokens is ignored: see the backends. Missing top-level keys after the last attempt return the
        partial reply, as OpenRouter's non-strict schema mode does; unparseable JSON raises."""
        feedback = ''
        for attempt in range(1, JSON_ATTEMPTS + 1):
            reply = self._ask(prompt + feedback, self.system_prompt, schema, json_mode=True)
            try:
                result = parse_json(reply, schema)
            except json.JSONDecodeError:
                if attempt == JSON_ATTEMPTS:
                    raise
                problem = 'it was not valid JSON'
            else:
                missing = _missing_required(result, schema)
                if not missing or attempt == JSON_ATTEMPTS:
                    return result
                problem = f"it lacked the required keys {', '.join(missing)}"
            logger.warning(f"    ⚠️  {self.text_model}: reply rejected, {problem} ({attempt}/{JSON_ATTEMPTS})")
            feedback = f"\n\nYour previous reply was rejected because {problem}. Reply again in full."

    def make_text(self, prompt: str, system_prompt: str = None, max_tokens: int = 100000) -> str:
        sys_p = self.system_prompt if system_prompt is None else system_prompt
        return self._ask(prompt, sys_p, None, json_mode=False)

    def make_image(self, *args, **kwargs) -> bytes:
        return self.delegate.make_image(*args, **kwargs)

    def edit_image(self, *args, **kwargs) -> bytes:
        return self.delegate.edit_image(*args, **kwargs)

    def analyze_image(self, *args, **kwargs) -> dict:
        return self.delegate.analyze_image(*args, **kwargs)

    def analyze_video(self, *args, **kwargs) -> dict:
        return self.delegate.analyze_video(*args, **kwargs)

    def make_video(self, *args, **kwargs) -> bytes:
        return self.delegate.make_video(*args, **kwargs)

    def make_speech(self, *args, **kwargs) -> bool:
        return self.delegate.make_speech(*args, **kwargs)


class OpenAICompatLLM(TextOnlyLLM):
    """Any server with an OpenAI-style /chat/completions."""

    def __init__(self, make_delegate, text_model: str, system_prompt: str = ''):
        if not text_model:
            raise SystemExit("❌ AI_TEXT_LLM=openai-compat needs AI_TEXT_LLM_MODEL (the server's model name)")
        base = os.getenv('AI_TEXT_BASE_URL', '').rstrip('/')
        if not base:
            raise SystemExit("❌ AI_TEXT_LLM=openai-compat needs AI_TEXT_BASE_URL (e.g. http://localhost:11434/v1)")
        super().__init__(make_delegate, text_model, system_prompt)
        self.url = f'{base}/chat/completions'
        key = os.getenv('AI_TEXT_API_KEY', '')
        self.headers = {'Authorization': f'Bearer {key}'} if key else {}
        self.echo = _env_flag('AI_TEXT_STREAM_DEBUG')
        self.stream = self.echo or _env_flag('AI_TEXT_STREAM')  # nothing to echo without a stream

    def _complete(self, prompt, system_prompt, schema, json_mode):
        messages = [{'role': 'system', 'content': system_prompt}] if system_prompt else []
        messages.append({'role': 'user', 'content': prompt})
        # No max_tokens: callers' caps (32k–100k) exceed most local context windows, and vLLM rejects a cap
        # larger than what the prompt leaves; every server's default is "until the context ends".
        payload = {'model': self.text_model, 'messages': messages, 'temperature': TEMPERATURE[json_mode]}
        if schema:
            payload['response_format'] = {'type': 'json_schema',
                                          'json_schema': {'name': 'response', 'schema': schema, 'strict': False}}
        elif json_mode:
            payload['response_format'] = {'type': 'json_object'}
        fold = None
        if self.stream:
            payload |= {'stream': True, 'stream_options': {'include_usage': True}}  # usage for the trace stats
            fold = partial(_fold_stream, echo=self.echo)
        data = self._with_text_reasoning(lambda effort: _post_json(
            self.url, payload | ({'reasoning_effort': effort} if effort else {}), self.headers, TEXT_TIMEOUT, fold))
        return OpenRouterLLM._extract_text(data)


# Sessions start here, not in the series dir: opencode reads AGENTS.md / CLAUDE.md from a session's
# directory into the prompt (checked 2026-11-29: a session in this repo saw CLAUDE.md, one here did not).
# Global ~/.config/opencode/AGENTS.md still applies, and so does opencode's own agent prompt ahead of ours:
# this API cannot turn it off. The server accepts a path it does not have (Docker).
EMPTY_DIR = Path(tempfile.gettempdir()) / 'ai-microdrama-opencode'


def _compose(prompt: str, system_prompt: str, schema: dict | None, json_mode: bool) -> str:
    parts = [f"## SYSTEM PROMPT\n{system_prompt}"] if system_prompt else []
    parts.append(f"## PROMPT\n{prompt}" if system_prompt else prompt)
    if json_mode:
        rule = "Reply with one JSON value only: no prose, no Markdown fence."
        if schema:
            rule += f" It must match this JSON Schema:\n{json.dumps(schema, ensure_ascii=False)}"
        parts.append(rule)
    return "\n\n".join(parts)


class OpenCodeLLM(TextOnlyLLM):
    """A running `opencode serve`: models of every provider configured in opencode."""

    def __init__(self, make_delegate, text_model: str, system_prompt: str = ''):
        if text_model and '/' not in text_model:
            raise SystemExit(f"❌ AI_TEXT_LLM_MODEL={text_model!r}: opencode needs <provider>/<model>")
        super().__init__(make_delegate, text_model or 'opencode-default', system_prompt)
        self.model = text_model
        self.base = os.getenv('AI_OPENCODE_URL', 'http://127.0.0.1:4096').rstrip('/')
        self.auth = ('opencode', os.getenv('OPENCODE_SERVER_PASSWORD', ''))
        self._sid = ''
        self._lock = threading.Lock()

    def _request(self, method: str, path: str, body: dict = None, timeout: int = TEXT_TIMEOUT) -> dict:
        resp = requests.request(method, f'{self.base}{path}', json=body, auth=self.auth, timeout=timeout)
        _raise_with_body(resp)
        return resp.json() if resp.content else {}

    def _session(self) -> str:
        """One session for the whole run: generate does not touch its history, so threads share it."""
        with self._lock:
            if not self._sid:
                self._sid = self._open_session()
                atexit.register(self._close_session)
            return self._sid

    def _open_session(self) -> str:
        body = {'title': 'ai-microdrama-factory', 'location': {'directory': str(EMPTY_DIR)}}
        try:
            if self.model:
                provider, _, model = self.model.partition('/')
                known = {(m['providerID'], m['id']): m
                         for m in self._request('GET', '/api/model', timeout=30)['data']}
                if (provider, model) not in known:  # else every call 503s "Model unavailable" after retries
                    raise SystemExit(f"❌ opencode has no model {self.model}; `opencode models` lists them")
                body['model'] = {'providerID': provider, 'id': model} | self._variant(known[provider, model])
            elif self.text_reasoning_effort:
                logger.warning("⚠️  AI_TEXT_REASONING_EFFORT needs AI_TEXT_LLM_MODEL under opencode: sending none")
            EMPTY_DIR.mkdir(exist_ok=True)
            return self._request('POST', '/api/session', body, timeout=30)['data']['id']
        except requests.ConnectionError as e:
            raise SystemExit(f"❌ No opencode server at {self.base}: run "
                             f"`OPENCODE_SERVER_PASSWORD=… opencode serve --port 4096` or set AI_OPENCODE_URL") from e
        except requests.HTTPError as e:
            if getattr(e.response, 'status_code', None) == 401:
                raise SystemExit("❌ opencode refused the password: set OPENCODE_SERVER_PASSWORD to the one "
                                 "the server was started with") from e
            raise

    def _variant(self, model: dict) -> dict:
        """The reasoning effort as a model variant. The server takes an unlisted one, then 503s every generate."""
        if not (effort := self.text_reasoning_effort):
            return {}
        listed = [v['id'] for v in model.get('variants') or []]
        if effort in listed:
            return {'variant': effort}
        logger.warning(f"⚠️  {self.model} has no reasoning effort {effort!r} "
                       f"(it lists: {', '.join(listed) or 'none'}): sending none")
        return {}

    def _close_session(self):
        try:
            self._request('DELETE', f'/api/session/{self._sid}', timeout=5)
        except requests.RequestException as e:
            logger.debug(f"opencode session {self._sid} not deleted: {e}")

    def _complete(self, prompt, system_prompt, schema, json_mode):
        path = f'/api/session/{self._session()}/generate'
        body = {'prompt': _compose(prompt, system_prompt, schema, json_mode)}
        rid = trace.request(f'{self.base}{path}', body)  # only generate: session bookkeeping is not a model call
        try:
            data = self._request('POST', path, body)
        except Exception as e:
            trace.response(rid, getattr(getattr(e, 'response', None), 'status_code', None), error=str(e))
            raise
        trace.response(rid, 200, data)
        return data['data']['text']


TEXT_BACKENDS = {'openai-compat': OpenAICompatLLM, 'opencode': OpenCodeLLM}


def make_text_llm(name: str, make_delegate: Callable[[], BaseLLM], system_prompt: str = '') -> TextOnlyLLM:
    if name not in TEXT_BACKENDS:
        raise SystemExit(f"❌ AI_TEXT_LLM={name!r}: choose one of {', '.join(TEXT_BACKENDS)}")
    return TEXT_BACKENDS[name](make_delegate, os.getenv('AI_TEXT_LLM_MODEL', ''), system_prompt)
