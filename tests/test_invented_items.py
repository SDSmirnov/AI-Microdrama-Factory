"""Casting draws only the carried and worn items the source gives: no prompt lists items to add, and code flags
an item a ref draws that neither the bible nor the source names (a watch on every man: Lincor, Doppelganger)."""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.core import prompts as prompts_mod
from lib.core.schemas import CHARACTER_SCHEMA, UPDATED_REF_SCHEMA
from lib.studio.bible_casting import ITEMS, unsourced_items

STYLES = sorted(d.name for d in prompts_mod.PROMPTING_DIR.iterdir() if d.is_dir())
ITEM_WORD = re.compile(rf"\b(?:{'|'.join(en for en, _ in ITEMS.values())})\b", re.I)


class PromptsListNoItems(unittest.TestCase):
    def test_casting_infers_nothing(self):
        for style in STYLES:
            text = prompts_mod.resolve_style_file(style, 'casting') or ''
            with self.subTest(style=style):
                self.assertNotRegex(text, r'Infer realistic carried|Everyday Carry|Contemporary (?:luxury )?attire')
                self.assertIn('Carried and worn items', text)

    def test_qa_requires_only_documented_tells(self):
        for style in STYLES:
            with self.subTest(style=style):
                self.assertNotRegex(prompts_mod.resolve_style_file(style, 'qa') or '', r'e\.g\. a specific ring')

    def test_carry_field_descriptions_name_no_item(self):
        for schema in (CHARACTER_SCHEMA['items'], UPDATED_REF_SCHEMA):
            desc = schema['properties']['video_visual_desc']['description']
            self.assertIsNone(ITEM_WORD.search(desc), desc)


class UnsourcedItems(unittest.TestCase):
    DESC = "steel mechanical wristwatch on his left wrist, tan leather wallet in the back pocket"

    def test_invented_items_flagged(self):
        self.assertEqual(unsourced_items(self.DESC, "Ясон, тощий, в мятом пиджаке."), ['watch', 'wallet'])

    def test_source_or_bible_clears_them(self):
        self.assertEqual(unsourced_items(self.DESC, "Ясон взглянул на часы и сунул бумажник в карман."), [])
        self.assertEqual(unsourced_items(self.DESC, "- Yason: a steel watch; a worn wallet"), [])

    def test_lookalike_words_are_no_items(self):
        self.assertEqual(unsourced_items("cold watchful eyes, dark bags under his eyes, earrings", "серьги"), [])
        self.assertEqual(unsourced_items("keys on a ring", "включил свет"), ['ring', 'keys'])


if __name__ == '__main__':
    unittest.main()
