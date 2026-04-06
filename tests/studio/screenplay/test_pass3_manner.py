"""Pass 3 writes motion_prompt with each placed character's habits: the video model acts what motion_prompt says."""
import unittest
from unittest import mock

from lib.studio.screenwriter.passes import MANNER_RULE, _pass3_motion_audio, manner_block

INFO = {"Ruslan-Vikontov": {"behavioral_signature": "Under pressure: dismissive laughter.",
                            "physical_vocabulary": "His gestures are controlled and deliberate."},
        "Alisa-Evening": {"character_ref": "Alisa", "behavioral_signature": "Uses calculated pauses.",
                          "physical_vocabulary": ""},
        "Mihail": {}}
P1A = {"panels": [{"state": {"actors": [{"name": "Ruslan-Vikontov"}, {"name": "Alisa", "visual_ref": "Alisa-Evening"},
                                        {"name": "Mihail"}]}}]}


class MannerBlockTests(unittest.TestCase):
    def test_lists_the_placed_peoples_habits_under_their_look(self):
        block = manner_block(P1A, INFO)
        self.assertTrue(block.startswith(MANNER_RULE))
        self.assertIn("- Ruslan-Vikontov: Under pressure: dismissive laughter. | His gestures are controlled", block)
        self.assertIn("- Alisa-Evening: Uses calculated pauses.", block)
        self.assertNotIn("Mihail", block)  # no habits, no line

    def test_no_habits_no_block(self):
        self.assertEqual(manner_block(P1A, {}), "")
        self.assertEqual(manner_block(None, INFO), "")

    def test_pass3_prompt_carries_it(self):
        llm = mock.Mock()
        llm.make_json.return_value = {"panels": [{}]}
        _pass3_motion_audio({"panel_count": 1}, {"panels": []}, P1A, {"panels": []}, {}, {}, llm,
                            character_info=INFO)
        self.assertIn("His gestures are controlled and deliberate.", llm.make_json.call_args[0][0])

    def test_the_panels_seeds_are_the_coverage_contract(self):
        """Sevens.07 S2P6: held to the whole episode's narrative, Pass 3 gave a one-line panel the source's 80 words."""
        for context in ({}, {'rewritten_condensed_narrative': 'She told him everything.'}):
            llm = mock.Mock()
            llm.make_json.return_value = {"panels": [{}]}
            _pass3_motion_audio({"panel_count": 1}, {"panels": []}, P1A, {"panels": []}, {}, {}, llm, context)
            prompt = llm.make_json.call_args[0][0]
            self.assertIn("each panel voices its own `dialogue_seed`", prompt)
            self.assertEqual("never added here" in prompt, bool(context))
