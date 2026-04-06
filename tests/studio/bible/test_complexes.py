"""Shared room style: places grouped into complexes, one design text, one style-anchor image per complex."""
import io
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image


from lib.core.project import Project
from lib.core.schemas import BIBLE_COMPLEX_SCHEMA
from lib.studio.geometry.rooms import room_qa, view_qa_loop
from lib.studio.bible.archivist import build_bible
from lib.studio.bible.complexes import check_complexes
from lib.studio.bible.bible_query import load_bible, place_block, place_design, shared_design
from lib.studio.artist.ref_render import _render_single_ref
from lib.studio.artist.room_detail import _build_view_critique_prompt, _build_view_prompt
from lib.studio.casting.bible_casting import Slot, complex_link, entity_hash, entry_prompt
from tests.studio.bible.test_bible_casting import CastLLM, FakeLLM, write_chapters

VFE = 'View-From-Entrance'


def place(key, etype='Room', refs=1, chapter='c1', offset=0):
    return {'key': key, 'ref_name': key.title(), 'type': etype, 'aliases': [], 'role': '', 'chapters': [chapter],
            'refs': [{'chapter': chapter, 'offset': offset + i} for i in range(refs)], 'visual_desc': ''}


def png(colour=(90, 90, 90)):
    buf = io.BytesIO()
    Image.new('RGB', (32, 32), colour).save(buf, format='PNG')
    return buf.getvalue()


class CheckComplexesTests(unittest.TestCase):
    def setUp(self):
        self.entities = {e['key']: e for e in (
            place('bridge', refs=2, offset=50), place('corridor', refs=5, offset=10), place('hold', refs=5, offset=0),
            place('ship', 'Vehicle'), place('flat-kitchen'), place('flat-hall'), place('ivan', 'Character'))}

    def check(self, raw, fixed=None):
        return check_complexes(raw, self.entities, ['c1'], fixed)

    def test_members_exist_land_once_and_a_lone_member_is_dropped(self):
        with self.assertLogs('lib.studio.bible', level='INFO') as logs:
            out = self.check([
                {'name': 'Nerazrushimyy', 'kind': 'ship', 'members': ['bridge', 'corridor', 'ghost', 'ivan', 'ship'],
                 'design': 'Grey steel decks [corridor]. Signage is not described.'},
                {'name': 'Hold-Annex', 'kind': 'spaceship', 'members': ['corridor', 'hold'], 'design': 'x'},
                {'name': 'Flat', 'kind': 'castle', 'members': ['flat-kitchen', 'flat-hall'], 'design': 'Plaster.'}])
        self.assertEqual(['nerazrushimyy', 'flat'], list(out))
        ship = out['nerazrushimyy']
        self.assertEqual(['bridge', 'corridor', 'ship'], ship['members'])  # ghost unknown, ivan no place
        self.assertEqual('ship', ship['vehicle'])
        self.assertEqual('Grey steel decks [corridor].', ship['design'])  # _said drops "not described"
        self.assertEqual('other', out['flat']['kind'])
        self.assertTrue(any('corridor already in another complex' in m for m in logs.output))
        self.assertTrue(any('Hold-Annex: 1 member(s)' in m for m in logs.output))

    def test_anchor_is_the_room_with_most_references_ties_by_story_order(self):
        out = self.check([{'name': 'Ship', 'kind': 'ship', 'members': ['ship', 'bridge', 'hold', 'corridor'],
                           'design': 'd'}])
        self.assertEqual('hold', out['ship']['anchor'])  # 5 refs as corridor, read first

    def test_a_hand_set_group_wins_with_its_anchor(self):
        out = self.check([{'name': 'Ship', 'kind': 'ship', 'members': ['bridge', 'corridor', 'hold'], 'design': 'd'}],
                         {'Ship': {'members': ['bridge', 'corridor'], 'anchor': 'bridge'}})
        self.assertEqual(['bridge', 'corridor'], out['ship']['members'])
        self.assertEqual('bridge', out['ship']['anchor'])
        self.assertEqual('d', out['ship']['design'])  # the model's text for the hand-set group

    def test_a_hand_set_group_never_borrows_an_unrelated_design(self):
        out = self.check([{'name': 'Ship', 'kind': 'ship', 'members': ['bridge', 'corridor'], 'design': 'd'}],
                         {'Flat': {'members': ['flat-kitchen', 'flat-hall'], 'anchor': ''}})
        self.assertEqual('', out['flat']['design'])


class BibleComplexTests(unittest.TestCase):
    GROUP = {'name': 'Petrov-Estate', 'kind': 'estate', 'members': ['detective-office', 'petrovich-car'],
             'design': 'Brown oak panelling and brass lamps [detective-office].'}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.paths = write_chapters(self.root)
        self.bible_dir = self.root / 'bible'

    def build(self, llm=None):
        llm = llm or FakeLLM(complexes=[self.GROUP])
        bible, _ = build_bible(self.paths, llm, self.bible_dir, workers=1)
        return bible, llm

    def test_bible_groups_places_and_lists_them(self):
        bible, llm = self.build()
        c = bible['complexes']['petrov-estate']
        self.assertEqual(('detective-office', 'petrovich-car'), (c['anchor'], c['vehicle']))
        self.assertEqual('petrov-estate', bible['entities']['detective-office']['complex'])
        self.assertNotIn('complex', bible['entities']['ivan-petrov'])
        prompt = next(p for s, p in llm.calls if s is BIBLE_COMPLEX_SCHEMA)
        self.assertIn('detective-office | Room | Detective-Office', prompt)
        self.assertNotIn('ivan-petrov |', prompt)
        self.assertIn('| Petrov-Estate | estate | detective-office |',
                      (self.bible_dir / 'story_bible.md').read_text(encoding='utf-8'))
        self.assertEqual(c, load_bible(self.bible_dir)['complexes']['petrov-estate'])

    def test_unchanged_places_hit_the_cache(self):
        self.build()
        _, llm = self.build(FakeLLM(complexes=[]))
        self.assertEqual(0, llm.count(BIBLE_COMPLEX_SCHEMA))

    def test_a_complex_never_changes_the_entity_hash(self):
        bible, _ = self.build()
        office = bible['entities']['detective-office']
        bare = {k: v for k, v in office.items() if k != 'complex'}
        self.assertEqual(entity_hash(bare), entity_hash(office))

    def test_detail_rooms_and_casting_prompts_carry_the_design(self):
        bible, _ = self.build()
        design = shared_design(bible['complexes']['petrov-estate'])
        self.assertIn('Brown oak panelling', design)
        self.assertIn(design, place_block(bible, 'Detective-Office'))
        self.assertIn(design, _build_view_prompt('Detective-Office', VFE, 'Office.', [], design))
        critique = _build_view_critique_prompt('Detective-Office', VFE, 'cam', 'Office.', 'Office.', [], [], design)
        self.assertIn('departs from the SHARED DESIGN is a defect', critique)
        office = bible['entities']['detective-office']
        self.assertIn(design, entry_prompt(bible, office, [Slot('detective-office', '', VFE, 'X')], {}, []))
        self.assertNotIn('SHARED DESIGN', entry_prompt(bible, bible['entities']['ivan-petrov'], [], {}, []))

    def test_casting_takes_a_characters_open_look_from_the_guide(self):
        """Learning to Be Me: the guide's lean dark-haired insomniac was cast as a red-haired boy."""
        bible, _ = self.build()
        guide = {'archivist_guide': '## Essential looks\n- Ivan: lean, dark hair, insomnia circles.\n## Do not\n- x'}
        ivan, office = bible['entities']['ivan-petrov'], bible['entities']['detective-office']
        prompt = entry_prompt(bible, ivan, [], guide, [])
        self.assertIn('insomnia circles', prompt)
        self.assertNotIn('## Do not', prompt)
        self.assertNotIn('STORY GUIDE', entry_prompt(bible, office, [], guide, []))
        self.assertNotIn('STORY GUIDE', entry_prompt(bible, ivan, [], {}, []))

    def test_a_variation_keeps_face_and_hair_not_the_outfit(self):
        bible, _ = self.build()
        prompt = entry_prompt(bible, bible['entities']['ivan-petrov'], [], {}, [])
        self.assertIn('nothing of the base outfit, its colour included', prompt)

    def test_casting_links_a_current_card_without_rewriting_it(self):
        from lib.studio.casting.bible_casting import cast_from_bible
        bible, _ = self.build()
        project = Project()
        project.ref_dir, project.bible_dir, project.max_workers = self.root / 'refs', self.bible_dir, 1
        project.ref_dir.mkdir()
        before = json.loads(json.dumps(bible))  # cast before the grouping
        before['complexes'] = {}
        for e in before['entities'].values():
            e.pop('complex', None)
        cast_from_bible(before, None, {}, CastLLM(), project)
        path = project.ref_dir / 'detective-office-view-to-entrance.json'
        card = json.loads(path.read_text()) | {'room_vocabulary': [{'id': 'desk'}]}
        path.write_text(json.dumps(card))
        result = cast_from_bible(bible, None, {}, CastLLM(), project)
        self.assertEqual([], result['written'])
        linked = json.loads(path.read_text())
        self.assertEqual(([{'id': 'desk'}], card['visual_desc']), (linked['room_vocabulary'], linked['visual_desc']))
        self.assertEqual('petrov-estate', linked['complex'])
        self.assertEqual('', linked['style_anchor'])  # the anchor room itself
        self.assertIn('Brown oak panelling', linked['complex_design'])
        self.assertIn('Detective-Office-View-To-Entrance', result['complex_links'])


class ComplexLinkTests(unittest.TestCase):
    def test_only_a_place_of_the_anchors_type_takes_its_image(self):
        entities = {e['key']: {**e, 'complex': 'ship'} for e in (
            place('bridge'), place('corridor'), place('deck', 'Outdoor'), place('hull', 'Vehicle'))}
        bible = {'entities': entities, 'complexes': {'ship': {
            'name': 'Ship', 'kind': 'ship', 'members': list(entities), 'vehicle': 'hull', 'design': 'Steel.',
            'anchor': 'bridge'}}}

        def link(key, view):
            return complex_link(bible, entities[key], Slot(key, '', view, ''), lambda a: f"{a['ref_name']}-{VFE}")

        self.assertEqual(f'Bridge-{VFE}', link('corridor', VFE)['style_anchor'])
        self.assertEqual('', link('bridge', VFE)['style_anchor'])
        self.assertEqual('', link('deck', 'View-Primary')['style_anchor'])
        self.assertEqual(('ship', ''), (link('hull', 'Exterior')['complex'], link('hull', 'Exterior')['style_anchor']))
        self.assertIn('Steel.', link('deck', 'View-Primary')['complex_design'])


class StyleAnchorRenderTests(unittest.TestCase):
    class LLM:
        def __init__(self):
            self.renders, self.judged = [], []

        def make_image(self, prompt, refs=None, **kwargs):
            self.renders.append((prompt, [getattr(r, 'filename', r) for r in refs or []]))
            return png()

        def analyze_image(self, image, prompt, schema=None):
            self.judged.append((prompt, image))
            return {'style_score': 10, 'architecture_score': 10, 'geometry_score': 10, 'issues': [],
                    'regeneration_prompt': '', 'edit_instructions': [], 'edit_prompt': ''}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ref_dir = Path(tmp.name)
        self.project = Project()
        self.project.ref_dir = self.ref_dir
        link = {'complex': 'ship', 'complex_design': 'SHARED DESIGN — Ship (ship): grey steel.'}
        self.anchor = self.write('Bridge', **link, style_anchor='')
        self.member = self.write('Corridor', **link, style_anchor=f'Bridge-{VFE}', floor_plan={'issues': []})
        self.loner = self.write('Shop')
        (self.ref_dir / f'corridor-{VFE.lower()}.sketch.png').write_bytes(png())
        self.pass_anchor()

    def write(self, base, **extra):
        data = {'name': f'{base}-{VFE}', 'type': 'Room', 'visual_desc': f'{base}.', **extra}
        (self.ref_dir / f'{base.lower()}-{VFE.lower()}.json').write_text(json.dumps(data))
        return data

    def pass_anchor(self, colour=(1, 2, 3), status='passed'):
        path = self.ref_dir / f'bridge-{VFE.lower()}.png'
        path.write_bytes(png(colour))
        self.anchor['qa'] = {'status': status, 'png_sha256': room_qa._png_sha256(path)}
        (self.ref_dir / f'bridge-{VFE.lower()}.json').write_text(json.dumps(self.anchor))

    def render(self, data):
        llm = self.LLM()
        _render_single_ref(data, {}, self.project, llm, force=True)
        return llm.renders[0]

    def test_a_member_vfe_gets_the_anchor_image_after_its_sketch(self):
        prompt, refs = self.render(self.member)
        images = [r for r in refs if not str(r).startswith('IMAGE')]
        self.assertEqual(['corridor-view-from-entrance.sketch.png', 'bridge-view-from-entrance.png'],
                         [Path(r).name for r in images])
        self.assertIn('IMAGE 2 — STYLE ANCHOR (Bridge-View-From-Entrance', refs[3])
        self.assertIn('SHARED DESIGN — Ship (ship): grey steel.', prompt)
        self.assertIn('GEOMETRY CONTRACT', prompt)

    def test_the_anchor_itself_and_a_non_member_get_no_style_image(self):
        self.assertEqual([], self.render(self.anchor)[1])
        prompt, refs = self.render(self.loner)
        self.assertEqual([], refs)
        self.assertNotIn('SHARED DESIGN', prompt)

    def test_an_unverified_anchor_styles_nobody(self):
        self.pass_anchor(status='failed')
        with self.assertLogs('lib.studio.artist.ref_render', level='WARNING'):
            _, refs = self.render(self.member)
        self.assertEqual(['corridor-view-from-entrance.sketch.png'],
                         [Path(r).name for r in refs if not str(r).startswith('IMAGE')])

    def test_the_judge_sees_the_anchor_and_the_pass_records_it(self):
        live = self.ref_dir / f'corridor-{VFE.lower()}.png'
        live.write_bytes(png((9, 9, 9)))
        llm = self.LLM()
        result = view_qa_loop.run_view_qa_loop(self.project, llm, f'Corridor-{VFE}', config={})
        self.assertEqual('passed', result['status'])
        prompt, images = llm.judged[0]
        self.assertIn('STYLE ANCHOR: the room must look like the attached anchor', prompt)
        self.assertIn('# STYLE ANCHOR (another room of the same ship: its look only)\n', images)
        qa = json.loads((self.ref_dir / f'corridor-{VFE.lower()}.json').read_text())['qa']
        anchor_png = self.ref_dir / f'bridge-{VFE.lower()}.png'
        self.assertEqual(room_qa._png_sha256(anchor_png), qa['style_anchor_sha256'])
        self.assertEqual([], room_qa.style_drift(self.project, ['Corridor'], VFE))
        self.pass_anchor(colour=(200, 0, 0))  # the anchor re-rendered later
        self.assertEqual(['Corridor'], room_qa.style_drift(self.project, ['Corridor'], VFE))


class StyleWaveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Project()
        self.project.ref_dir, self.project.image_workers = Path(tmp.name), 4
        anchor = f'Bridge-{VFE}'
        self.infos = {
            'Bridge': {'name': anchor, 'style_anchor': ''},
            'Corridor': {'name': f'Corridor-{VFE}', 'style_anchor': anchor},
            'Hold': {'name': f'Hold-{VFE}', 'style_anchor': anchor},
            'Shop': {'name': f'Shop-{VFE}'},
        }
        self.project.character_info = {i['name']: i for i in self.infos.values()}

    def run_waves(self, bases, step):
        return room_qa._truth_waves(self.project, [(b, self.infos[b]) for b in bases], VFE, step)

    def test_members_wait_for_their_anchors_pass(self):
        anchor_done, order = threading.Event(), []

        def step(t):
            if t[0] == 'Bridge':
                anchor_done.wait(0.2)  # members would run now if they did not wait
                anchor_done.set()
            else:
                order.append((t[0], anchor_done.is_set()))
            return {'base': t[0]}

        targets, entries = self.run_waves(['Corridor', 'Hold', 'Bridge', 'Shop'], step)
        self.assertEqual(['Corridor', 'Hold', 'Bridge', 'Shop'], [b for b, _ in targets])
        self.assertEqual([{'base': b} for b, _ in targets], entries)
        self.assertTrue(all(done for b, done in order if b != 'Shop'))

    def test_an_anchor_outside_the_run_without_a_passed_image_joins_it(self):
        seen = []
        targets, _ = self.run_waves(['Corridor'], lambda t: seen.append(t[0]))
        self.assertEqual(['Corridor', 'Bridge'], [b for b, _ in targets])
        self.assertEqual(['Bridge', 'Corridor'], seen)

    def test_a_crashed_anchor_still_lets_its_members_render(self):
        def step(t):
            if t[0] == 'Bridge':
                raise RuntimeError('boom')
            return t[0]

        with mock.patch.object(room_qa.logger, 'exception'):
            _, entries = self.run_waves(['Bridge', 'Corridor'], step)
        self.assertEqual([None, 'Corridor'], entries)


class SeenFromTests(unittest.TestCase):
    def test_a_place_that_shows_a_complex_gets_its_design_without_joining_it(self):
        entities = {e['key']: e for e in (place('nave'), place('steps', 'Outdoor'), place('woods', 'Outdoor'),
                                          place('kitchen'))}
        out = check_complexes([{'name': 'White-Church', 'kind': 'building', 'members': ['nave', 'steps'],
                                'design': 'Whitewashed clapboard, 8 m wide.',
                                'seen_from': ['woods', 'steps', 'kitchen', 'ghost']}], entities, ['c1'])
        self.assertEqual(['woods'], out['white-church']['seen_from'])  # an outdoor place of the bible, no member
        entities['nave']['complex'] = 'white-church'
        bible = {'entities': entities, 'complexes': out}
        self.assertIn('SEEN FROM HERE — White-Church', place_design(bible, entities['woods']))
        self.assertIn('8 m wide', place_design(bible, entities['woods']))
        self.assertTrue(place_design(bible, entities['nave']).startswith('SHARED DESIGN'))
        self.assertEqual('', place_design(bible, entities['kitchen']))
