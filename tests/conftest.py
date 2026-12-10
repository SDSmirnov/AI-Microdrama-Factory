import os

os.environ["AI_LLM_TRACE"] = ""  # tests post to mocks: keep them out of the working dir's LLM trace
