import copy
import os

os.environ["AI_LLM_TRACE"] = ""  # tests post to mocks: keep them out of the working dir's LLM trace

import pytest  # noqa: E402

import lib.llm.image_models as _image_models  # noqa: E402
import lib.llm.text_models as _text_models  # noqa: E402
from lib.core import style_limits  # noqa: E402

_image_models._listing = {}  # no network, no ~/.cache: image routing as with no listing; tests set their own
_text_models._inputs = dict  # no listing: every model is taken to see images; tests set their own

_PANEL_DEFAULTS = (style_limits.DIALOGUE_WORDS, style_limits.CAPTIONS)
_SCALE_DEFAULTS = copy.deepcopy(style_limits.SCALE_FRAME)


@pytest.fixture(autouse=True)
def _restore_style_globals():
    yield
    style_limits.DIALOGUE_WORDS, style_limits.CAPTIONS = _PANEL_DEFAULTS
    for side, table in _SCALE_DEFAULTS.items():
        style_limits.SCALE_FRAME[side].clear()
        style_limits.SCALE_FRAME[side].update(table)
