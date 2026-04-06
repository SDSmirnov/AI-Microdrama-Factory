"""spirit: the story guides written from the whole novel, and where the screenwriter and the archivist read them."""
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock


from lib.core import prompts as prompts_mod
from lib.studio.bible import spirit, enrichment, extraction, source_text

GUIDES = {k: "\n".join(f"## {h}\nA murder told as a joke." for h in heads) for k, heads in spirit.SECTIONS.items()}


class FakeLLM:
    def __init__(self, reply=GUIDES):
        self.reply, self.json_prompts, self.text_prompts = reply, [], []

    def make_text(self, prompt, system_prompt=None, max_tokens=0):
        self.text_prompts.append(prompt)
        return f"notes {len(self.text_prompts)}"

    def make_json(self, prompt, schema=None, max_tokens=0):
        self.json_prompts.append(prompt)
        return self.reply


class WriteSpiritTests(unittest.TestCase):
    def test_short_novel_is_read_whole_in_one_call(self):
        llm = FakeLLM()
        with tempfile.TemporaryDirectory() as d:
            written = spirit.write_spirit("The thousand injuries of Fortunato.", llm, Path(d))
            self.assertEqual(written["archivist"].read_text(), GUIDES["archivist"] + "\n")
            self.assertEqual(written["screenwriter"].name, "screenwriter_guide.md")
        self.assertEqual(llm.text_prompts, [])
        self.assertIn("<NOVEL>\nThe thousand injuries of Fortunato.\n</NOVEL>", llm.json_prompts[0])

    def test_long_novel_goes_through_notes(self):
        llm = FakeLLM()
        with tempfile.TemporaryDirectory() as d, mock.patch.object(spirit, "PART_CHARS", 10):
            spirit.write_spirit("first part\n\nsecond part", llm, Path(d))
        self.assertEqual(len(llm.text_prompts), 2)
        self.assertIn('<NOTES part="2">\nnotes 2\n</NOTES>', llm.json_prompts[0])
        self.assertNotIn("first part", llm.json_prompts[0])

    def test_a_missing_guide_writes_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(RuntimeError):
                spirit.write_spirit("text", FakeLLM({"screenwriter": "x", "archivist": " "}), Path(d))
            self.assertEqual(list(Path(d).iterdir()), [])

    def test_a_cut_off_guide_is_asked_again(self):
        """gemini-4-hydrogen ended the archivist guide on a backtick at its third line, finish_reason stop."""
        cut = {**GUIDES, "archivist": "## Essential looks\n- **Martin**: tired dark eyes, and a composed, `"}
        llm = FakeLLM(cut)
        llm.make_json = lambda prompt, schema=None, max_tokens=0: llm.json_prompts.append(prompt) or (
            cut if len(llm.json_prompts) == 1 else GUIDES)
        with tempfile.TemporaryDirectory() as d:
            written = spirit.write_spirit("text", llm, Path(d))
            self.assertEqual(written["archivist"].read_text(), GUIDES["archivist"] + "\n")
        self.assertEqual(len(llm.json_prompts), 2)
        self.assertEqual(spirit.missing_sections(cut), [f"archivist: {h}" for h in spirit.SECTIONS["archivist"][1:]])

    def test_inline_backticks_pass(self):
        ticked = {**GUIDES, "archivist": GUIDES["archivist"].replace("joke.", "`bland, tranquil face`")}
        self.assertEqual(spirit.missing_sections(ticked), [])

    def test_parts_cut_at_paragraph_ends(self):
        self.assertEqual(spirit.parts("aa\n\nbb\n\ncc", 6), ["aa\n\nbb", "cc"])
        self.assertEqual(spirit.parts("a" * 9, 4), ["a" * 9])


class ReadersTests(unittest.TestCase):
    def test_screenwriter_system_prompt_carries_the_guide(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "screenwriter_guide.md").write_text(GUIDES["screenwriter"])
            with mock.patch.object(prompts_mod, "CUSTOM_PROMPTS_DIR", Path(d)):
                prompts, _ = prompts_mod.load_prompts("vertical_9_16_generic")
        self.assertTrue(prompts["screenplay"].endswith(f"{GUIDES['screenwriter']}\n"))
        self.assertIn("STORY SPIRIT", prompts["screenplay"])

    def test_screenwriter_system_prompt_carries_the_canon_after_the_guide(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "screenwriter_guide.md").write_text(GUIDES["screenwriter"])
            (Path(d) / "canon.md").write_text("Pyrrans are broad and wear gun holsters on the forearm.")
            with mock.patch.object(prompts_mod, "CUSTOM_PROMPTS_DIR", Path(d)):
                prompts, _ = prompts_mod.load_prompts("vertical_9_16_generic")
        self.assertTrue(prompts["screenplay"].endswith("gun holsters on the forearm.\n"))
        self.assertLess(prompts["screenplay"].index("STORY SPIRIT"), prompts["screenplay"].index("STORY CANON"))

    def test_no_guide_leaves_the_system_prompt_alone(self):
        with mock.patch.object(prompts_mod, "CUSTOM_PROMPTS_DIR", Path(tempfile.gettempdir()) / "no-such-custom"):
            prompts, _ = prompts_mod.load_prompts("vertical_9_16_generic")
        self.assertNotIn("STORY SPIRIT", prompts["screenplay"])
        self.assertNotIn("STORY CANON", prompts["screenplay"])

    def test_archivist_reads_the_guide_and_keys_its_cache_on_it(self):
        chunk = source_text.Chunk(id="s01e001#000", chapter="s01e001", start=0, text="Fortunato wore motley.")
        guided = replace(chunk, guide=GUIDES["archivist"])
        self.assertIn("STORY GUIDE", extraction._chunk_prompt(guided))
        self.assertNotIn("STORY GUIDE", extraction._chunk_prompt(chunk))
        cache = Path(tempfile.gettempdir())
        self.assertNotEqual(extraction._chunk_entry(chunk, 1, cache)[1], extraction._chunk_entry(guided, 1, cache)[1])
        self.assertIn("## Looks that are variants", enrichment._enrich_prompt("Fortunato", "Character", "victim", "", "p1",
                                                                       [], [], "", guide=GUIDES["archivist"]))


