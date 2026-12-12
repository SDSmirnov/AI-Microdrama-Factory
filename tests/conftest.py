import os

os.environ["AI_LLM_TRACE"] = ""  # tests post to mocks: keep them out of the working dir's LLM trace

import lib.llm.image_models as _image_models  # noqa: E402

_image_models._listing = {}  # no network, no ~/.cache: image routing as with no listing; tests set their own

import lib.llm.text_models as _text_models  # noqa: E402

_text_models._inputs = dict  # no listing: every model is taken to see images; tests set their own
