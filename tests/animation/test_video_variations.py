"""A clip gets its panel's location variants, not the base views; an unusable variant fails its panel alone."""
import copy
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock


from PIL import Image

from lib.animation import veo
from lib.animation.grok_openrouter import GrokOpenRouterAnimator
from lib.animation.refs import assemble_refs
from lib.studio.refs.ref_errors import MissingRefAsset

from tests.support import StubLLM, make_ref_project
from tests.support import write_variant

VIEW, TURN = 'Yard-View-Primary', 'Yard-View-Opposite'


class VideoVariationTests(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for k in ('DRY', 'AI_VARIANT_FALLBACK', 'VIDEO_EXTRA_TURN_REFS', 'VIDEO_PROMPT_SIMPLE', 'VIDEO_PROMPT',
                  'AI_VIDEO_MODEL', 'AI_VIDEO_MAX_REFS'):
            os.environ.pop(k, None)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.project = make_ref_project(self.root, ((VIEW, 'Outdoor'), (TURN, 'Outdoor')))
        self.panels_dir, self.out_dir = self.root / 'panels', self.root / 'clips'
        self.panels_dir.mkdir()
        self.panel = {'panel_index': 1, 'duration': 4, 'location_references': [VIEW], 'references': [],
                      'state': {'actors': []}, 'motion_prompt': 'Snow falls.',
                      'visual_start': 'WS 24mm eye-level cam@[gate]',
                      'location_variations': [{'place': 'Yard', 'variation': 'winter+night'}]}

    def _variant(self, view=VIEW, **kw):
        return write_variant(self.project.ref_dir, view, Path(self.project.character_images[view]), 'winter+night', **kw)[0]

    def _locations(self, **kw):
        return [b for b in assemble_refs(self.panel, {'scene_id': 1}, self.panels_dir, self.project, **kw) if b.is_location]

    def test_the_variant_png_goes_with_its_state_in_words(self):
        png, before = self._variant(), copy.deepcopy(self.panel)
        bite, = self._locations()
        self.assertEqual((bite.name, bite.png), (VIEW, png))
        self.assertIn('winter, night', bite.descriptor)
        self.assertIn(f'{VIEW} visuals.', bite.descriptor)
        self.assertEqual(self.panel, before)

    def test_a_panel_without_a_variation_keeps_the_base_view(self):
        self._variant()
        del self.panel['location_variations']
        bite, = self._locations()
        self.assertEqual(bite.png, Path(self.project.character_images[VIEW]))
        self.assertEqual(bite.descriptor, f'{VIEW} visuals.')

    def test_a_missing_variant_raises_unless_the_fallback_is_asked(self):
        with self.assertRaises(MissingRefAsset):
            self._locations()
        with mock.patch.dict(os.environ, {'AI_VARIANT_FALLBACK': '1'}):
            bite, = self._locations()
        self.assertEqual(bite.png, Path(self.project.character_images[VIEW]))
        self.assertIn('winter, night', bite.descriptor)

    def test_a_varied_panel_takes_no_base_turn_view(self):
        self._variant()
        with mock.patch('lib.animation.refs.video_extra_turn_refs_enabled', return_value=True), \
                mock.patch('lib.animation.refs.panel_video_turn_refs', return_value=([TURN], {TURN: 'pan right'})):
            self.assertEqual([b.name for b in self._locations()], [VIEW])
            self.panel['location_variations'] = []
            self.assertEqual([b.name for b in self._locations()], [VIEW, TURN])

    def _run(self, *panels):
        for p in panels:
            (self.panels_dir / f"001_{p['panel_index']:02d}_static.png").write_bytes(b'PNG')
        meta = self.root / 'animation_metadata.json'
        meta.write_text(json.dumps({'scenes': [{'scene_id': 1, 'panels': panels}]}))
        self.llm = StubLLM()
        animator = GrokOpenRouterAnimator(api_key='k', llm=self.llm, project=self.project)
        return animator, lambda: animator.run_all(meta, self.panels_dir, self.out_dir)

    def test_an_unusable_variant_fails_its_panel_alone(self):
        good = {**self.panel, 'panel_index': 2, 'location_variations': []}
        _, run = self._run(self.panel, good)
        with self.assertRaisesRegex(RuntimeError, r'1/2 clip\(s\) failed: clip_01_001'):
            run()
        self.assertEqual(len(self.llm.calls), 1)
        self.assertTrue((self.out_dir / 'clip_01_002.mp4').exists())

    def test_the_only_panel_failing_fails_the_run(self):
        with self.assertRaisesRegex(RuntimeError, '1/1'):
            self._run(self.panel)[1]()

    def test_the_master_shot_keeps_the_first_frames_variation(self):
        png = self._variant()
        later = {**self.panel, 'panel_index': 2, 'location_variations': []}
        animator, _ = self._run(self.panel, later)
        animator.master_shot({'scene_id': 1, 'panels': [self.panel, later]}, self.panels_dir, self.out_dir)
        self.assertEqual(self.llm.calls[0]['reference_images'], [png])

    def test_veo_is_not_sent_the_base_view_of_a_varied_place(self):
        with mock.patch.object(veo.genai, 'Client'):
            animator = veo.VeoAnimator(api_key='k', ref_dir=self.project.ref_dir)
        animator._need_references = lambda meta, img: [VIEW]
        animator.client.models.generate_videos.side_effect = RuntimeError('stop')
        start = self.panels_dir / '001_01_static.png'
        Image.new('RGB', (4, 4)).save(start)
        for variations, refs in ((self.panel['location_variations'], 0), ([], 1)):
            with mock.patch.object(veo, '_load_image', return_value=Image.new('RGB', (4, 4))) as load:
                animator.animate(start, None, {**self.panel, 'location_variations': variations}, 1, self.out_dir)
            self.assertEqual(load.call_count, 1 + refs)


