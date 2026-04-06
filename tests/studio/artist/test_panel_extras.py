"""Variations and composites from the screenplay to the image label: what Pass 2 writes is checked, kept by place, and told."""
import argparse
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from lib.commands import variations
from lib.core.schemas import PASS2_SCHEMA, SCENE_SCHEMA, VARIATION_AXES
from lib.studio.artist.render_utils import OPTICAL_FRAME, resolved_label
from lib.studio.geometry.blocking.blocking_sketch import gated
from lib.studio.refs.ref_errors import CompositeError
from lib.studio.refs.ref_resolver import resolve_panel_refs, validate_composite
from lib.studio.screenwriter.enforce import canonical_panel_refs, extras_issues
from lib.studio.refs.variations import DAMAGE_RULE, collect_variation_requests, parse_variation, qa_variant, variation_instruction
from tests.support import make_project, write_variant

REFS = {n: {'type': t} for n, t in (('Yard-View-Primary', 'Outdoor'), ('Yard-View-Opposite', 'Outdoor'),
                                    ('Yard-Shed-View-From-Entrance', 'Room'), ('CCTV-Feed', 'Object'))}


def panel(*views, **extra):
    return {'panel_index': 1, 'references': [], 'location_references': list(views), 'state': {'actors': []}, **extra}


def settled(p):
    canonical_panel_refs({'scene_id': 1, 'location': 'Yard', 'panels': [p]}, REFS)
    return p


class VariationTargets(unittest.TestCase):
    def requested(self, target, *views):
        p = panel(*views, location_variations=[{'place': target, 'variation': 'winter'}])
        return [ref for _, _, ref, _ in collect_variation_requests([{'scene_id': 1, 'panels': [p]}])]

    def test_a_place_means_its_every_view_and_no_other_place(self):
        self.assertEqual(self.requested('Yard', 'Yard-Shed-View-From-Entrance', 'Yard-View-Primary', 'Yard-View-Opposite'),
                         ['Yard-View-Primary', 'Yard-View-Opposite'])

    def test_a_named_view_is_itself_or_the_view_the_camera_turned_to(self):
        self.assertEqual(self.requested('Yard-View-Primary', 'Yard-View-Opposite', 'Yard-View-Primary'), ['Yard-View-Primary'])
        self.assertEqual(self.requested('Yard-View-Primary', 'Yard-View-Opposite'), ['Yard-View-Opposite'])

    def test_both_views_resolve_to_their_variants(self):
        with tempfile.TemporaryDirectory() as tmp:
            views = ('Yard-View-Primary', 'Yard-View-Opposite')
            project = make_project(tmp, [(v, 'Outdoor', None) for v in views])
            for v in views:
                write_variant(project.ref_dir, v, Path(project.character_images[v]), 'winter')
            p = panel(*views, location_variations=[{'place': 'Yard', 'variation': 'winter'}])
            self.assertEqual([r.variation for r in resolve_panel_refs(p, None, project, 'render').refs], ['winter'] * 2)

    def test_the_idea_files_evening_is_a_time(self):
        self.assertEqual(parse_variation('winter+evening+few').key, 'winter+evening+few')


class ScreenplayExtras(unittest.TestCase):
    def test_the_schemas_list_every_word(self):
        for panels in (SCENE_SCHEMA['properties']['scenes']['items']['properties']['panels'], PASS2_SCHEMA['properties']['panels']):
            text = panels['items']['properties']['location_variations']['items']['properties']['variation']['description']
            for word in sum(VARIATION_AXES.values(), ()):
                self.assertIn(word, text)

    def test_a_variation_is_kept_by_place_in_canonical_order(self):
        p = settled(panel('Yard-View-Primary', location_variations=[{'ref': 'Yard-View-Primary', 'variation': 'Crowd+winter'}]))
        self.assertEqual(p['location_variations'], [{'place': 'Yard', 'variation': 'winter+crowd'}])

    def test_a_night_panel_turns_a_sunlit_place_to_night(self):
        """Sevens.07 S3: a night street rendered from the golden-hour plate."""
        def variations(light, plate='late-afternoon sunlight', daytime='', **extra):
            refs = {**REFS, 'Yard-View-Primary': {'type': 'Outdoor', 'visual_desc': plate},
                    'Yard-Shed-View-From-Entrance': {'type': 'Room', 'visual_desc': 'daylight through a window'}}
            p = panel('Yard-View-Opposite', 'Yard-Shed-View-From-Entrance', **extra)
            canonical_panel_refs({'scene_id': 1, 'location': 'Yard', 'lighting_master': light, 'panels': [p]}, refs, daytime)
            return p.get('location_variations')

        night = 'streetlamps in deep night shadow'
        self.assertEqual(variations(night), [{'place': 'Yard', 'variation': 'night'}])
        self.assertEqual(variations(night, location_variations=[{'place': 'Yard', 'variation': 'winter+snow'}]),
                         [{'place': 'Yard', 'variation': 'winter+snow+night'}])
        self.assertEqual(variations(night, location_variations=[{'place': 'Yard', 'variation': 'dusk'}]),
                         [{'place': 'Yard', 'variation': 'dusk'}])
        self.assertIsNone(variations('late-afternoon sun'))
        self.assertEqual(variations('soft key', daytime='evening'), [{'place': 'Yard', 'variation': 'evening'}])
        self.assertIsNone(variations(night, plate='floodlights under a night sky'))
        self.assertIsNone(variations(night, plate='a train tunnel, concrete walls'))

    def test_unusable_ones_are_dropped_and_good_ones_stay(self):
        with self.assertLogs('lib.studio.screenwriter.enforce', 'WARNING') as logs:
            p = settled(panel('Yard-View-Primary', composite={'kind': 'screen', 'mode': 'screen', 'inner_ref': 'Nowhere'},
                              location_variations=[{'place': 'Yard', 'variation': 'winter'}, {'place': 'Moon', 'variation': 'night'},
                                                   {'place': 'Yard', 'variation': 'gloomy'}, {'place': 'Yard', 'variation': 'summer'}]))
        self.assertEqual(p['location_variations'], [{'place': 'Yard', 'variation': 'winter'}])
        self.assertNotIn('composite', p)
        self.assertEqual(len(logs.output), 4)

    def test_the_inner_ref_is_no_prop_of_the_place(self):
        comp = {'kind': 'screen', 'mode': 'screen', 'inner_ref': 'CCTV-Feed'}
        p = panel('Yard-View-Primary', composite=comp)
        p['references'] = ['CCTV-Feed']
        self.assertEqual(settled(p)['references'], [])
        self.assertEqual(p['composite'], comp)

    def test_a_plain_panel_gets_no_extras(self):
        p = settled(panel('Yard-View-Primary', location_variations=[], composite={}))
        self.assertFalse({'location_variations', 'composite'} & p.keys())

    def test_the_lint_judges_the_views_pass_1b_computed(self):
        p2 = {'panels': [panel('Moon-View-Primary', location_variations=[{'place': 'Yard', 'variation': 'winter'}])]}
        p1b = {'panels': [{'panel_index': 1, 'location_references': ['Yard-View-Primary']}]}
        self.assertEqual(extras_issues(p2, p1b, REFS, 1), [])
        self.assertEqual(len(extras_issues(p2, None, REFS, 1)), 1)


class CompositeLabels(unittest.TestCase):
    def label(self, kind, mode, **extra):
        with tempfile.TemporaryDirectory() as tmp:
            project = make_project(tmp, [('Yard-View-Primary', 'Outdoor', None), ('CCTV-Feed', 'Object', None)])
            comp = {'kind': kind, 'mode': mode, 'inner_ref': 'CCTV-Feed', **extra}
            inset = resolve_panel_refs(panel('Yard-View-Primary', composite=comp), None, project, 'render').refs[-1]
            return resolved_label(inset, 'desc')

    def test_each_kind_says_what_it_is(self):
        self.assertIn('on the screen (guard desk monitor)', self.label('screen', 'screen', device_anchor='guard-desk-monitor'))
        self.assertIn('what is seen through the window from indoors', self.label('window', 'inside_out'))
        self.assertIn('the interior seen through the window from outside', self.label('window', 'outside_in'))
        self.assertIn('optical device', self.label('optical', 'inside_out'))

    def test_optics_may_frame_the_panels_own_view(self):
        comp = {'kind': 'optical', 'mode': 'outside_in', 'inner_ref': 'Yard-View-Primary'}
        self.assertEqual(settled(panel('Yard-View-Primary', composite=comp))['composite'], comp)
        with tempfile.TemporaryDirectory() as tmp:
            project = make_project(tmp, [('Yard-View-Primary', 'Outdoor', None)])
            write_variant(project.ref_dir, 'Yard-View-Primary', Path(project.character_images['Yard-View-Primary']), 'winter')
            p = panel('Yard-View-Primary', composite=comp, location_variations=[{'place': 'Yard', 'variation': 'winter'}])
            ref, = resolve_panel_refs(p, None, project, 'render').refs
            label = resolved_label(ref, 'desc')
        self.assertEqual(ref.variation, 'winter')
        self.assertIn(OPTICAL_FRAME, label)
        self.assertIn('the variation wins', label)
        with self.assertRaises(CompositeError):
            validate_composite(panel('Yard-View-Primary', composite={**comp, 'kind': 'window'}))

    def test_optics_never_render_through_the_open_gate(self):
        with mock.patch.dict(os.environ, {'AI_SKETCH_CROP': 'all'}):
            self.assertTrue(gated({'composite': {'kind': 'window'}}, '9:16'))
            self.assertFalse(gated({'composite': {'kind': 'optical'}}, '9:16'))

    def test_a_mode_must_fit_its_kind(self):
        for kind, mode in (('window', 'screen'), ('screen', 'inside_out'), (['screen'], 'screen')):
            with self.subTest(kind=kind), self.assertRaises(CompositeError):
                validate_composite({'composite': {'kind': kind, 'mode': mode, 'inner_ref': 'X'}})


class DamagePrompts(unittest.TestCase):
    def test_edit_and_judge_share_the_damage_rule(self):
        spec, llm = parse_variation('ruined'), mock.Mock()
        llm.analyze_image.return_value = {'passed': True, 'summary': ''}
        with self.assertLogs('lib.studio.refs.variations', 'WARNING'):  # no pictures on disk
            qa_variant(llm, 'v.png', 'b.png', spec)
        self.assertIn(DAMAGE_RULE, llm.analyze_image.call_args.kwargs['prompt'])
        self.assertIn(DAMAGE_RULE, variation_instruction(spec))
        self.assertNotIn(DAMAGE_RULE, variation_instruction(parse_variation('winter')))


class EditPrompt(unittest.TestCase):
    def test_the_old_light_goes_only_when_time_or_weather_change(self):
        for key, goes in (('winter+snow+evening', True), ('night', True), ('crowd', False), ('winter', False)):
            with self.subTest(key=key):
                text = variation_instruction(parse_variation(key))
                self.assertEqual('light and weather go' in text, goes)
                self.assertEqual('Keep the light as it is' in text, not goes)

    def test_people_are_told_of_only_with_a_density(self):
        self.assertIn('Add no people', variation_instruction(parse_variation('winter')))
        self.assertNotIn('Add no people', variation_instruction(parse_variation('crowd')))


class VariantAspect(unittest.TestCase):
    def test_a_wide_view_of_a_vertical_film_stays_wide(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = make_project(tmp, [('Yard-View-Primary', 'Outdoor', None)])
            Image.new('RGB', (1344, 768)).save(project.character_images['Yard-View-Primary'])
            scenes = [{'scene_id': 1, 'panels': [panel('Yard-View-Primary',
                                                       location_variations=[{'place': 'Yard', 'variation': 'winter'}])]}]
            args = argparse.Namespace(llm='debug', style='', scene='all', views='all', write=True, force=False)
            vertical = {'image_generation': {'aspect_ratio': '9:16'}}
            with mock.patch.multiple(variations, load_project=mock.Mock(return_value=(project, {}, vertical)),
                                     load_character_refs=mock.DEFAULT, _load_scenes=mock.Mock(return_value=scenes),
                                     _make_vision_llm=mock.DEFAULT, _make_llm=mock.DEFAULT) as llms:
                llms['_make_llm'].return_value.edit_image.return_value = b'PNG'
                llms['_make_vision_llm'].return_value.analyze_image.return_value = {'passed': True, 'summary': ''}
                variations.cmd_render_variations(args)
            self.assertEqual(llms['_make_llm'].return_value.edit_image.call_args.kwargs['aspect_ratio'], '16:9')
            sent = str(llms['_make_llm'].return_value.edit_image.call_args)
            self.assertNotIn('wide view', sent)  # make_project's visual_desc


