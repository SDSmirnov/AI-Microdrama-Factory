"""
Shared infrastructure: RateLimiter, retry_on_errors, BaseLLM ABC, parse_json.
Single definition reused everywhere — no more per-script duplication.
"""
import functools
import inspect
import json
import logging
import os
import random
import re
import time
from abc import ABC, abstractmethod
from pathlib import Path
from threading import Lock

# Optional backend-specific retryable exception types — imported defensively
# so base.py stays usable even without a particular SDK installed.
try:
    import requests.exceptions as _req_exc
    _REQUESTS_RETRYABLE = (
        _req_exc.ConnectionError,
        _req_exc.Timeout,
        _req_exc.ReadTimeout,
        _req_exc.ChunkedEncodingError,
    )
except ImportError:
    _REQUESTS_RETRYABLE = ()

try:
    from google.api_core import exceptions as _gapi_exc
    _GOOGLE_RETRYABLE = (
        _gapi_exc.ServiceUnavailable,   # 503
        _gapi_exc.InternalServerError,  # 500
        _gapi_exc.ResourceExhausted,    # 429
        _gapi_exc.DeadlineExceeded,
    )
except ImportError:
    _GOOGLE_RETRYABLE = ()

_TYPED_RETRYABLE = _REQUESTS_RETRYABLE + _GOOGLE_RETRYABLE

logger = logging.getLogger(__name__)


def fit_schema(result, schema: dict | None):
    """A bare array where the schema wants an object, as weak models reply: a one-item array holding the object is
    unwrapped, else the array goes under the schema's only required array key, else a one-item array's object is
    taken as a partial reply. Anything else that is not an object raises JSONDecodeError, so it is asked again."""
    if not schema or schema.get('type') != 'object' or isinstance(result, dict):
        return result
    if isinstance(result, list):
        required = schema.get('required', [])
        one = result[0] if len(result) == 1 and isinstance(result[0], dict) else None
        if one is not None and all(k in one for k in required):
            return one
        arrays = [k for k in required if schema.get('properties', {}).get(k, {}).get('type') == 'array']
        if len(arrays) == 1:
            return {arrays[0]: result}
        if one is not None:
            return one
    raise json.JSONDecodeError(f"Reply is a {type(result).__name__}, the schema wants an object", str(result)[:200], 0)


def parse_json(text: str, schema: dict | None = None) -> dict:
    """
    Extract and parse JSON from LLM response text, fitted to schema's top level (fit_schema).

    Strategies (in order):
    1. Direct parse — fastest; works when structured-output mode returns clean JSON.
    2. Markdown fence extraction — strips ```json ... ``` wrapper.
    3. Bracket extraction — finds first { or [ and last } or ] to strip preamble/postamble; brackets closed once
       too often after a whole value are dropped.
    4. Trailing-comma fix + retry steps 1–3 — handles a common LLM formatting mistake.

    Raises json.JSONDecodeError if all strategies fail.
    """
    text = text.strip()

    def _try_parse(s: str):
        try:
            return json.loads(s)
        except ValueError:  # bad JSON, or a looped number past int's digit limit (a 53592-digit 'x' from Gemini)
            return None

    def _extract_brackets(s: str):
        # the outer bracket opens first: '{' first would cut a one-item array down to its item
        for open_ch, close_ch in sorted([('{', '}'), ('[', ']')], key=lambda p: s.find(p[0]) if p[0] in s else len(s)):
            start = s.find(open_ch)
            end = s.rfind(close_ch)
            if start != -1 and end > start:
                result = _try_parse(s[start:end + 1])
                if result is not None:
                    return result
                try:
                    result, stop = json.JSONDecoder().raw_decode(s, start)
                except ValueError:
                    continue
                if not s[stop:].strip(' \t\r\n]}`'):
                    return result
        return None

    def _try_all(s: str):
        # 1. Direct
        r = _try_parse(s)
        if r is not None:
            return r
        # 2. Markdown fence (preserve original newlines — do NOT pre-collapse whitespace)
        m = re.search(r'```(?:json)?\s*([\[{].*?[}\]])\s*```', s, re.DOTALL)
        if m:
            r = _try_parse(m.group(1))
            if r is not None:
                return r
        # 3. Bracket extraction
        return _extract_brackets(s)

    result = _try_all(text)
    if result is not None:
        return fit_schema(result, schema)

    # 4. Fix trailing commas and retry all strategies
    cleaned = re.sub(r',(\s*[}\]])', r'\1', text)
    if cleaned != text:
        result = _try_all(cleaned)
        if result is not None:
            return fit_schema(result, schema)

    logger.error("❌ parse_json: all strategies failed. Response head: %s", text)
    raise json.JSONDecodeError("Cannot extract JSON from LLM response", text, 0)


JSON_ATTEMPTS = 3  # a weak model's broken JSON is re-asked; transport errors retry separately


def reask_on_bad_json(call, label: str):
    """call() until it returns parsed JSON: a looping or cut-off reply is often fine on the next sample."""
    for attempt in range(1, JSON_ATTEMPTS + 1):
        try:
            return call()
        except json.JSONDecodeError:
            if attempt == JSON_ATTEMPTS:
                raise
            logger.warning(f"    ⚠️  {label}: reply was not valid JSON, asking again ({attempt}/{JSON_ATTEMPTS})")


class RateLimiter:
    """Thread-safe token-bucket rate limiter."""
    def __init__(self, rpm: int):
        self.rpm = rpm
        self.tokens = float(rpm)
        self.max_tokens = float(rpm)
        self.last_update = time.time()
        self.lock = Lock()

    def acquire(self):
        with self.lock:
            now = time.time()
            elapsed = now - self.last_update
            self.tokens = min(self.max_tokens, self.tokens + elapsed * (self.rpm / 60.0))
            self.last_update = now

            if self.tokens < 1:
                # Reserve a future slot by going negative so each concurrent
                # caller gets a progressively longer wait (staggered release,
                # not thundering herd).
                wait_time = (1 - self.tokens) * (60.0 / self.rpm)
                self.tokens -= 1
            else:
                wait_time = 0
                self.tokens -= 1

        if wait_time > 0:
            time.sleep(wait_time)


# OpenRouter reserves each in-flight request's max cost from the balance; a 402 `in_flight_budget_exhausted`
# clears as concurrent requests finish (text calls run up to 300 s), so it waits apart from the retry budget.
IN_FLIGHT_WAIT_S, IN_FLIGHT_WAITS = 30, 10


def _is_fatal(e: Exception, status: int | None) -> bool:
    """Bad key, no credits, spend limit or disabled key: every later call fails the same way. Numbers in the text count
    only without a status, and never in a JSON error, where they are positions."""
    text = str(e)
    if status is None and not isinstance(e, json.JSONDecodeError):
        status = next((int(code) for code in re.findall(r'\b(401|402|403)\b', text)), None)
    return status in (401, 402) or status == 403 and bool(re.search(r'limit|disabled', text, re.I))


def retry_on_errors(max_retries=3, backoff_factor=2):
    """Retry decorator on 429/500/502/503 / rate limit / server errors.
    Waits backoff ** retry s; AI_MIN_BACKOFF (2) floors backoff for slow-recovering
    rate limits (OpenRouter free models need 5). Read per call, so a changed env applies."""
    def decorator(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            retries = in_flight = 0
            backoff = max(backoff_factor, float(os.getenv('AI_MIN_BACKOFF', '2')))
            while retries < max_retries:
                try:
                    return func(*args, **kwargs)
                except Exception as e:
                    error_str = str(e)
                    if 'in_flight_budget' in error_str and in_flight < IN_FLIGHT_WAITS:
                        in_flight += 1
                        wait_time = IN_FLIGHT_WAIT_S + random.uniform(0, IN_FLIGHT_WAIT_S)  # desync the workers
                        logger.warning(f"    ⏳ Credits reserved by in-flight requests; waiting {wait_time:.0f}s "
                                       f"({in_flight}/{IN_FLIGHT_WAITS})")
                        time.sleep(wait_time)
                        continue
                    status = getattr(getattr(e, 'response', None), 'status_code', None)
                    # A known status wins: the error body may quote any number.
                    retryable = status in (429, 500, 502, 503, 504) if status is not None else (
                        # Type-safe check for known SDK exception types
                        (_TYPED_RETRYABLE and isinstance(e, _TYPED_RETRYABLE)) or
                        # Regex fallback for HTTP status codes wrapped in generic exceptions.
                        # Word boundaries prevent matching codes inside URLs or longer numbers.
                        bool(re.search(r'\b(429|500|502|503|504)\b', error_str)) or
                        'Too Many Requests' in error_str or 'Rate limit' in error_str or
                        'Internal Server Error' in error_str or 'Bad Gateway' in error_str or 'Service Unavailable' in error_str or 'Gateway Timeout' in error_str or
                        'timed out' in error_str.lower() or
                        'connection refused' in error_str.lower() or
                        'connection reset' in error_str.lower() or
                        'Unexpected image response format' in error_str or
                        'Unexpected edit-image response format' in error_str
                    )
                    if retryable:
                        retries += 1
                        if retries >= max_retries:
                            logger.error(f"    ❌ Max retries reached: {e}")
                            raise
                        wait_time = backoff ** retries + random.uniform(0, 1)
                        logger.warning(f"    ⚠️  Retrying in {wait_time:.1f}s... ({retries}/{max_retries})")
                        time.sleep(wait_time)
                    elif _is_fatal(e, status):
                        raise SystemExit(f"❌ Fatal API error, stopping: {e}") from e
                    else:
                        raise
        return wrapper
    return decorator


def accepted(fn, **kwargs) -> dict:
    """The keyword arguments fn takes: reply and thinking budgets reach only the backends that know them."""
    params = inspect.signature(fn).parameters
    return {k: v for k, v in kwargs.items() if k in params}


# Thinking for image renders and edits: low | medium | high, '' = off (AI_IMAGE_REASONING_EFFORT).
IMAGE_REASONING_EFFORT = os.getenv('AI_IMAGE_REASONING_EFFORT', 'medium').strip().lower()
# Thinking for text calls that set no reasoning_tokens cap: low | medium | high, '' = the model's default.
TEXT_REASONING_EFFORT = os.getenv('AI_TEXT_REASONING_EFFORT', '').strip().lower()
_REASONING_REJECTED = re.compile(r'reasoning|thinking', re.I)


def _with_reasoning(llm, setting: str, call):
    """call(effort) with the effort the backend holds in `setting`; a model that rejects the parameter is called again
    without it, and that backend stops sending it."""
    if not (effort := getattr(llm, setting)):
        return call('')
    try:
        return call(effort)
    except Exception as e:
        if not _REASONING_REJECTED.search(str(e)):
            raise
        logger.warning(f"⚠️  {setting} {effort!r} rejected by the model ({str(e)[:160]}): sending none")
        setattr(llm, setting, '')
        return call('')


class BaseLLM(ABC):
    """Abstract base class for all LLM backends."""

    image_reasoning_effort: str = IMAGE_REASONING_EFFORT
    text_reasoning_effort: str = TEXT_REASONING_EFFORT

    def _with_image_reasoning(self, call):
        return _with_reasoning(self, 'image_reasoning_effort', call)

    def _with_text_reasoning(self, call):
        return _with_reasoning(self, 'text_reasoning_effort', call)

    @abstractmethod
    def make_json(self, prompt: str, schema: dict = None, max_tokens: int = 32000) -> dict:
        """Generate structured JSON from a text prompt."""
        ...

    @abstractmethod
    def make_text(self, prompt: str, system_prompt: str = None, max_tokens: int = 100000) -> str:
        """Generate plain text from a prompt. system_prompt overrides instance default if given."""
        ...

    @abstractmethod
    def make_image(self, prompt: str, refs: list = None,
                   aspect_ratio: str = '9:16', image_size: str = '2K',
                   temperature: float = None) -> bytes:
        """Generate an image. Returns raw PNG bytes."""
        ...

    def make_video(self, prompt: str, start_image=None, refs=None, config=None) -> bytes:
        raise NotImplementedError(f"{self.__class__.__name__} does not support make_video")

    def edit_image(self, src_img, prompt: str, refs=None,
                   aspect_ratio: str = None, image_size: str = None) -> bytes:
        raise NotImplementedError(f"{self.__class__.__name__} does not support edit_image")

    def analyze_image(self, image, prompt: str, refs=None, schema: dict = None) -> dict:
        raise NotImplementedError(f"{self.__class__.__name__} does not support analyze_image")

    def analyze_video(self, video, prompt: str, refs=None, schema: dict = None) -> dict:
        raise NotImplementedError(f"{self.__class__.__name__} does not support analyze_video")

    def make_speech(self, text: str, voice: str, output_path: Path, tone: str = "neutral") -> bool:
        """Generate speech audio to output_path. Returns True on success."""
        raise NotImplementedError(f"{self.__class__.__name__} does not support make_speech")
