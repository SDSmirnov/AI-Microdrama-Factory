"""Style extends: patch directives and inheritance chains."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from lib.core import prompts as prompts_mod
from lib.studio.screenwriter.episodes import _episode_type_block


BASE = "# Title\n\n## A\na-body\n\n---\n\n## B\nb-body\n### B1\nb1-body\n## C\nc-body\n"


class _TempStyles(unittest.TestCase):
    """Style dirs in a temp PROMPTING_DIR; no custom_prompts/ overlay."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        patches = [mock.patch.object(prompts_mod, 'PROMPTING_DIR', root / 'prompting'),
                   mock.patch.object(prompts_mod, 'CUSTOM_PROMPTS_DIR', root / 'custom_prompts')]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self._tmp.cleanup)

    def style(self, name: str, config: dict = None, **files: str) -> None:
        d = prompts_mod.PROMPTING_DIR / name
        d.mkdir(parents=True)
        if config is not None:
            (d / 'config.json').write_text(json.dumps(config), encoding='utf-8')
        for stem, text in files.items():
            (d / f"{stem.replace('__patch', '.patch')}.md").write_text(text, encoding='utf-8')


class PatchTests(unittest.TestCase):
    def test_replace_touches_only_its_section(self):
        out = prompts_mod.apply_patch(BASE, "<!-- replace: ## A -->\n## A2\nnew\n")
        self.assertEqual(out, BASE.replace("## A\na-body\n\n---\n", "## A2\nnew\n"))

    def test_level2_replace_takes_its_subsections_level3_does_not(self):
        out = prompts_mod.apply_patch(BASE, "<!-- replace: ## B -->\n## B\nx\n")
        self.assertNotIn("b1-body", out)
        self.assertIn("## C\nc-body", out)
        out = prompts_mod.apply_patch(BASE, "<!-- replace: ### B1 -->\n### B1\nx\n")
        self.assertIn("## B\nb-body", out)
        self.assertNotIn("b1-body", out)
        self.assertIn("## C\nc-body", out)

    def test_empty_replace_deletes_the_section(self):
        out = prompts_mod.apply_patch(BASE, "<!-- replace: ## B -->\n")
        self.assertNotIn("## B", out)
        self.assertIn("## A\na-body", out)
        self.assertIn("## C\nc-body", out)

    def test_append_adds_at_the_end(self):
        out = prompts_mod.apply_patch(BASE, "<!-- append -->\n## D\nd-body\n")
        self.assertEqual(out, BASE + "\n## D\nd-body\n")

    def test_replacement_text_is_literal(self):
        out = prompts_mod.apply_patch(BASE, "<!-- replace: ## A -->\n## A\nregex \\1 and \\g<0>\n")
        self.assertIn("regex \\1 and \\g<0>", out)

    def test_unknown_or_ambiguous_heading_raises(self):
        with self.assertRaisesRegex(ValueError, "matches 0 sections"):
            prompts_mod.apply_patch(BASE, "<!-- replace: ## Renamed -->\nx\n")
        with self.assertRaisesRegex(ValueError, "matches 2 sections"):
            prompts_mod.apply_patch(BASE + "## A\nagain\n", "<!-- replace: ## A -->\nx\n")

    def test_text_outside_directives_raises(self):
        for patch in ("stray\n<!-- append -->\nx\n", "\n", "<!-- replace: not a heading -->\nx\n"):
            with self.assertRaisesRegex(ValueError, "expected only replace/append"):
                prompts_mod.apply_patch(BASE, patch)


class ChainTests(_TempStyles):
    def test_child_file_wins_and_unlisted_files_are_inherited(self):
        self.style('base', {}, style="base style", casting="base casting")
        self.style('child', {'extends': 'base'}, style="child style")
        loaded, _ = prompts_mod.load_prompts('child')
        self.assertEqual(loaded['style'], "child style")
        self.assertEqual(loaded['casting'], "base casting")

    def test_patches_apply_in_chain_order(self):
        self.style('base', {}, qa=BASE)
        self.style('mid', {'extends': 'base'}, qa__patch="<!-- replace: ## A -->\n## A-mid\nmid\n")
        self.style('leaf', {'extends': 'mid'}, qa__patch="<!-- replace: ## A-mid -->\n## A-leaf\nleaf\n")
        self.assertIn("## A-leaf\nleaf", prompts_mod.load_prompts('leaf')[0]['qa'])
        self.assertIn("## A-mid\nmid", prompts_mod.load_prompts('mid')[0]['qa'])

    def test_placeholders_in_patch_text_are_substituted(self):
        self.style('base', {}, qa=BASE)
        self.style('child', {'extends': 'base'}, qa__patch="<!-- append -->\n## D\nmax {{VIDEO_MAX_SECONDS}} s\n")
        self.assertNotIn("{{VIDEO_MAX_SECONDS}}", prompts_mod.load_prompts('child')[0]['qa'])

    def test_config_deep_merges_and_drops_extends(self):
        self.style('base', {'format': {'a': 1, 'b': 2}, 'keep': True})
        self.style('child', {'extends': 'base', 'format': {'b': 3}})
        _, config = prompts_mod.load_prompts('child')
        self.assertEqual(config['format'], {'a': 1, 'b': 3})
        self.assertTrue(config['keep'])
        self.assertNotIn('extends', config)

    def test_cycle_raises(self):
        self.style('a', {'extends': 'b'})
        self.style('b', {'extends': 'a'})
        with self.assertRaisesRegex(ValueError, "missing or cyclic"):
            prompts_mod.load_prompts('a')

    def test_missing_parent_raises_instead_of_falling_back(self):
        self.style('child', {'extends': 'nope'})
        with self.assertRaisesRegex(ValueError, "missing or cyclic"):
            prompts_mod.load_prompts('child')

    def test_full_file_and_patch_together_raise(self):
        self.style('base', {}, qa=BASE)
        self.style('child', {'extends': 'base'}, qa="x", qa__patch="<!-- append -->\ny\n")
        with self.assertRaisesRegex(ValueError, "needs an inherited"):
            prompts_mod.load_prompts('child')

    def test_patch_without_inherited_file_raises(self):
        self.style('base', {})
        self.style('child', {'extends': 'base'}, qa__patch="<!-- append -->\ny\n")
        with self.assertRaisesRegex(ValueError, "needs an inherited"):
            prompts_mod.load_prompts('child')

    def test_episode_type_files_are_discovered_through_the_chain(self):
        self.style('base', {}, episode_type_heist="base heist")
        self.style('child', {'extends': 'base'}, episode_type_chase="child chase")
        loaded, config = prompts_mod.load_prompts('child')
        self.assertEqual(_episode_type_block('heist', '', loaded, config), "base heist")
        self.assertEqual(_episode_type_block('chase', '', loaded, config), "child chase")
        self.assertEqual(_episode_type_block('standard', '', loaded, config), "")


class ShippedStyleTests(unittest.TestCase):
    def test_only_a_style_whose_plan_counts_episodes_sets_their_count(self):
        """Prize: episodes_count 1 of a style that plans as many as the text needs told a retry '1 configured'."""
        for style in sorted(p.parent.name for p in prompts_mod.PROMPTING_DIR.glob('*/config.json')):
            loaded, config = prompts_mod.load_prompts(style)
            self.assertEqual('episodes_count' in config, '__EPISODES_COUNT__' in loaded['screenplay_episodes'], style)
