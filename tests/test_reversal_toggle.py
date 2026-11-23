"""animation.reversal_pass = false: Pass 3 is never asked to choose reversed panels (no rule, no schema fields)."""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.core.schemas import PASS3_SCHEMA
from lib.studio.screenwriter import reversal
from lib.studio.screenwriter.passes import _pass3_motion_audio

RULES = (Path(__file__).resolve().parents[1] / 'lib/prompting/vertical_9_16_generic/pass3_motion_audio.md').read_text()


class StubLLM:
    def __init__(self):
        self.calls = []

    def make_json(self, prompt, schema):
        self.calls.append((prompt, schema))
        return {'panels': [{'panel_index': 1}], 'nitpicker_report': ''}


def run_pass3(config):
    llm = StubLLM()
    _pass3_motion_audio({'scene_local_id': 1, 'panel_count': 1}, {'panels': []}, None, {'panels': []},
                        {'pass3_motion_audio': RULES}, config, llm)
    return llm.calls[0]


class ReversalToggleTests(unittest.TestCase):
    def test_disabled_pass3_has_no_reversal_rule_or_fields(self):
        prompt, schema = run_pass3({'animation': {'reversal_pass': False}})
        self.assertNotRegex(prompt, re.compile(r'is_reversed|motion_prompt_reversed|IS_REVERSED', re.I))
        panel = schema['properties']['panels']['items']
        for field in reversal.REVERSAL_FIELDS:
            self.assertNotIn(field, panel['properties'])
            self.assertNotIn(field, panel['required'])
        self.assertIn('## MOTION PROMPT', prompt)  # only the reversal rule goes
        self.assertIn('12. **CU/ECU BACKGROUND EXCLUSION CHECK**', prompt)

    def test_enabled_by_default_pass3_keeps_them(self):
        prompt, schema = run_pass3({})
        self.assertIn('## IS_REVERSED', prompt)
        self.assertIs(schema, PASS3_SCHEMA)

    def test_the_shared_schema_is_not_mutated(self):
        run_pass3({'animation': {'reversal_pass': False}})
        self.assertIn('is_reversed', PASS3_SCHEMA['properties']['panels']['items']['properties'])
        self.assertIn('is_reversed', PASS3_SCHEMA['properties']['panels']['items']['required'])


if __name__ == '__main__':
    unittest.main()
