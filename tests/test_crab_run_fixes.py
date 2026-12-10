"""Fixes from the CRAB S01E01 run: inserts and points of view captured by the face turn, a seated placement on a
zone, a cut across the 180° line, streetlights relit after a blackout, dealt looks against the bible's age and
build, voices drifting in age, a Ukrainian 'і' in a name, an episode copying another's paragraph; light hair and eyes
dealt in Taiwan, the answer's fields dumped into a look, Lin's trait in Chen's look, the crab's lost leg without a card,
a silent clip told to pause after spoken lines, a P1 clip told of the turn at P4, an episode copied beside the bible."""
import hashlib
import math
import os
import tempfile
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib.studio import panel_lint
from lib.animation.prompt_builder import build_video_prompt
from lib.studio.archivist import _drop_bleed, _undumped, _well_formed, chapter_texts, latin_name, ref_key
from lib.studio.bible_casting import _LIGHT_LOOKS, _misfits, plan, region_text, stated_age
from lib.studio.screenwriter.cast import entries
from lib.studio.blocking import insert_prop, screen_device
from lib.studio.ledger import _repeated_narrative
from lib.studio.positions import prop_holder, resolve, worn_by
from lib.studio.room_blocking import _POV_BACK_M, _axis_flipped, _over_look, blocking_block, panel_blocking
from lib.studio.screenwriter.episodes import _episode_narrative_block
from lib.studio.screenwriter.pipeline import steady_voices
from test_placement_semantics import ROOM_VIEWS, actor, panel

# The cargo hold of Hepin-7, cut down: Chen's chair at the far-wall desk, Guo's case to his right.
HOLD = {'room_m': [6, 8], 'room_height_m': 3, 'objects': [
    {'id': 'far-wall-workstation-desk', 'label': 'Workstation desk', 'x': 0.5, 'y': 0.94, 'width_x': 0.3,
     'depth_y': 0.08, 'height_m': 0.75, 'facing_degrees_y': 0},
    {'id': 'operator-chair', 'label': 'Operator chair', 'x': 0.5, 'y': 0.81, 'width_x': 0.08, 'depth_y': 0.06,
     'height_m': 0.82, 'facing_degrees_y': 180},
    {'id': 'seat-case', 'label': 'Improvised seat case', 'x': 0.63, 'y': 0.81, 'width_x': 0.08, 'depth_y': 0.05,
     'height_m': 0.45, 'facing_degrees_y': 180}],
    'zones': [{'id': 'entrance-threshold', 'x': 0.5, 'y': 0.06}, {'id': 'workstation-floor-zone', 'x': 0.5, 'y': 0.72}]}
HOLD_REFS = {f'Hold-{v}': {'type': 'Room', **({'anchor_points': HOLD} if v == 'View-From-Entrance' else {})}
             for v in ROOM_VIEWS}
CHAIR = {'anchor': 'operator-chair', 'relation': 'on', 'posture': 'seated'}


def chen(gaze='', **extra):
    a = actor('Chen', gaze=gaze, posture='seated', position='seated on [operator-chair] facing the desk', **extra)
    a['placement'] = {**a['placement'], **CHAIR}
    return a


def guo(gaze=''):
    a = actor('Guo', 'workstation-floor-zone', gaze=gaze, posture='seated',
              position='seated on [seat-case] at [workstation-floor-zone], 0.8m to the right of Chen')
    return a


def shot(*actors, scale='ECU', primary='Checklist', props=(), **extra):
    p = panel(*actors, ref='Hold-View-From-Entrance', scale=scale, drama_requirements={
        'shot_scale': scale, 'focus_priority': {'primary_target': primary, 'secondary_target': None}}, **extra)
    p['state']['props'] = list(props)
    return p


CHECKLIST = {'name': 'Checklist', 'position': "resting flat on [far-wall-workstation-desk] under Chen's right hand"}


class InsertTests(unittest.TestCase):
    def test_a_prop_on_the_desk_is_an_insert_over_the_shoulder(self):
        """S2P2/P8: the checklist became a frontal portrait of Chen from the desk."""
        p = shot(chen('Checklist'), props=[CHECKLIST])
        self.assertEqual(insert_prop(p), 'Checklist')
        b = panel_blocking(p, None, HOLD_REFS.get, '16:9')
        self.assertEqual((b.screen, b.insert), (('Checklist', 'Chen'), 'prop'))
        self.assertLess(b.camera.position[1], b.camera.target[1])  # looking the way he reads, toward the desk
        self.assertAlmostEqual(b.camera.target[2], 0.75)  # on the desktop
        self.assertIn('insert over Chen', blocking_block(b))

    def test_a_transliterated_monitor_is_a_screen(self):
        """S2P7: 'Ekran-Chenya' named no device word; the shot turned to Chen's face."""
        monitor = {'name': 'Ekran-Chenya', 'position': 'mounted on [far-wall-workstation-desk]',
                   'prop_change': 'displaying the terminal log'}
        p = shot(chen('Ekran-Chenya'), scale='CU', primary='Ekran-Chenya', props=[monitor])
        self.assertEqual(screen_device(p), 'Ekran-Chenya')
        b = panel_blocking(p, None, HOLD_REFS.get, '16:9')
        self.assertLess(b.camera.position[1], b.camera.target[1])
        self.assertGreater(b.camera.target[2], 0.75)  # above the desktop, not on it

    def test_a_face_or_person_target_is_no_insert(self):
        self.assertIsNone(insert_prop(shot(chen(), primary="Chen's face", props=[CHECKLIST])))
        self.assertIsNone(insert_prop(shot(chen(), primary='Chen', props=[CHECKLIST])))
        self.assertIsNone(insert_prop(shot(chen(), scale='MS', props=[CHECKLIST])))

    def test_a_radio_in_a_pocket_is_filmed_from_the_front_at_the_chest(self):
        """S1P4: the radio in Lin's breast pocket; the camera framed his profile."""
        radio = {'name': 'Radio', 'position': "in L-N-Vey-M-N's right breast pocket",
                 'prop_change': 'screen showing 03-12'}
        lin = actor('L-N-Vey-M-N', 'workstation-floor-zone', gaze='Radio')
        self.assertEqual(worn_by({'actors': [lin], 'props': [radio]}, 'Radio'), 'L-N-Vey-M-N')
        b = panel_blocking(shot(lin, scale='CU', primary='Radio', props=[radio]), None, HOLD_REFS.get, '16:9')
        self.assertEqual(b.insert, 'worn')
        self.assertIsNone(b.ots)
        head = b.poses['L-N-Vey-M-N'].head_z
        self.assertLess(b.camera.target[2], head - 0.3)  # the chest, not the face
        self.assertIn("carried on L-N-Vey-M-N's body", blocking_block(b))

    def test_hyphenated_names_hold_props(self):
        state = {'actors': [{'name': 'L-N-Vey-M-N'}], 'props': [
            {'name': 'R', 'position': "in tactical chest pouch on L-N-Vey-M-N's vest"}]}
        self.assertEqual(prop_holder(state, 'R'), 'L-N-Vey-M-N')


class PointOfViewTests(unittest.TestCase):
    def test_over_their_own_shoulder_toward_an_anchor_looks_past_them(self):
        """S3P8: 'over Lin's shoulder toward the surf' was a frontal portrait."""
        lin = actor('Lin', 'workstation-floor-zone', gaze='[far-wall-workstation-desk]')
        p = shot(lin, scale='MS', primary='Lin', camera_position="over Lin's shoulder toward far-wall-workstation-desk")
        b = panel_blocking(p, None, HOLD_REFS.get, '16:9')
        pose = b.poses['Lin']
        self.assertLess(b.camera.position[1], pose.y * 8)  # behind him
        self.assertGreater(b.camera.target[1], pose.y * 8)  # looking past him at the desk
        self.assertIn('Point of view: past Lin', blocking_block(b))

    def test_watching_an_unplaced_target_looks_past_the_watcher(self):
        """S4P6: the crab beyond the breach was nobody in the panel; the camera looked at Lin."""
        lin = actor('Lin', 'workstation-floor-zone', gaze='[far-wall-workstation-desk]', posture='crouching')
        b = panel_blocking(shot(lin, scale='MS', primary='Krab-04471'), None, HOLD_REFS.get, '16:9')
        self.assertGreater(b.camera.target[1], b.poses['Lin'].y * 8)
        self.assertIn('toward Krab-04471', blocking_block(b))


class SeatingTests(unittest.TestCase):
    def test_a_seated_zone_placement_takes_the_seat_the_position_names(self):
        """S2: Guo placed at the floor zone sat straight behind Chen, on one line with him."""
        poses = resolve(shot(chen(), guo(), scale='MS'), HOLD)
        self.assertAlmostEqual(poses['Guo'].x, 0.63, places=2)
        self.assertEqual(poses['Guo'].anchor, 'seat-case')

    def test_a_dialogue_pair_keeps_its_side_of_the_line(self):
        """S2P4/P5: left-wall then right-wall camera swapped Chen and Guo across the frame."""
        for view in ('View-From-Left-Wall', 'View-From-Right-Wall', 'View-From-Entrance'):
            p = shot(chen('Guo'), guo('Chen'), scale='MS', primary='Guo')
            p['location_references'] = [f'Hold-{view}']
            b = panel_blocking(p, None, HOLD_REFS.get, '16:9')
            self.assertFalse(_axis_flipped(b.camera, 'Chen', 'Guo', b.poses, b.room_m), view)


class LightTests(unittest.TestCase):
    RULES = 'ACTIVE LIGHTING: Pitch-black night; no streetlights.\nSTATE CHANGES THIS EPISODE:\n• Swarm landed.'

    def test_a_streetlight_the_episode_keeps_dark_is_flagged(self):
        p2 = {'lighting_master': 'faint inland sodium streetlight back-scatter', 'panels': [
            {'panel_index': 1, 'visual_start': 'LIGHT: dead streetlamps along the promenade'}]}
        issues = panel_lint.light_issues(p2, 'Pitch-black night; no streetlights.', 3)
        self.assertEqual([i.panel_index for i in issues], ['scene'])

    def test_a_blackout_during_the_episode_lets_them_burn_before_it(self):
        p2 = {'lighting_master': 'sodium-vapor pools on the promenade that extinguish in waves', 'panels': []}
        self.assertEqual(panel_lint.light_issues(p2, 'Total coastal blackout', 1,
                                                 '• Village streetlights extinguished in waves.'), [])

    def test_passes_after_pass_1_get_the_light_state(self):
        block = _episode_narrative_block({'visual_continuity_rules': self.RULES})
        self.assertIn('ACTIVE LIGHTING', block)
        self.assertIn('no streetlights', block)


class CastingTests(unittest.TestCase):
    def test_looks_the_bible_contradicts_are_not_dealt(self):
        lin = {'visual_desc': '', 'refs': [{'fact': 'thirty-four years old, office plumpness from stable salary'}]}
        self.assertEqual(stated_age(lin['refs'][0]['fact']), 34)
        self.assertTrue({'salt-and-pepper hair', 'gaunt hollow-cheeked face', 'lanky and long-limbed, ~190 cm'}
                        <= _misfits(lin))

    def test_a_ukrainian_i_keeps_its_letter(self):
        self.assertEqual(latin_name('Лінь Вэй-мін'), 'Lin-Vey-Min')
        self.assertEqual(ref_key('Лінь'), 'lin')

    def test_the_ref_voice_fixes_age_across_nicks(self):
        refs = {'Chen': {'type': 'Character', 'voice': 'male, 26, soft clear tenor'}}
        scenes = [{'panels': [{'voiceover': 'x', 'voiceover_settings': {'actor': 'Chen', 'gender': 'male', 'age': '28'}},
                              {'voiceover': '', 'voiceover_settings': {'actor': 'Chen', 'gender': 'male', 'age': '48'}}]}]
        steady_voices(scenes, refs)
        self.assertEqual({p['voiceover_settings']['age'] for p in scenes[0]['panels']}, {'26'})


    def test_a_dark_haired_region_deals_no_light_hair_or_eyes(self):
        region = region_text('# World\n\n## Setting\n{"location": "Taiwan Strait; Kaohsiung"}\n\n## Protagonist\n- Lin')
        self.assertIn('Taiwan', region)
        chen = {'role': 'robotics engineer', 'refs': [{'fact': 'twenty-six years old'}]}
        self.assertTrue(set(_LIGHT_LOOKS) <= _misfits(chen, region))
        self.assertFalse(set(_LIGHT_LOOKS) & _misfits({'role': 'American liaison officer'}, region))  # another origin
        self.assertFalse(set(_LIGHT_LOOKS) & _misfits(chen, 'Moscow, 1990s'))
        self.assertFalse(set(_LIGHT_LOOKS) & _misfits(chen, 'корень зла, индивидуальный подход'))  # no country stem

    def test_an_episode_copied_beside_the_bible_keeps_its_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            cwd = os.getcwd()
            os.chdir(tmp)
            try:
                Path('s01e002.txt').write_text('Линь стоял.', encoding='utf-8')
                bible = {'chapters': [{'id': 's01e002', 'path': 'book-split/s01e002.txt',
                                       'sha': hashlib.sha256('Линь стоял.'.encode()).hexdigest()}]}
                self.assertEqual(chapter_texts(bible), {'s01e002': 'Линь стоял.'})
            finally:
                os.chdir(cwd)


class BibleTextTests(unittest.TestCase):
    DUMP = ('A two-meter robot crab of burnt clay. Features: body-shell (applies_from: T01, refs: [s01e001#001/52]); '
            'Variants: [{"label":"burning","time_context":{"from":"T01"}}]. Conflicts: [].')

    def test_a_dump_of_the_answer_is_cut_from_the_look(self):
        self.assertEqual(_undumped('Krab', self.DUMP), 'A two-meter robot crab of burnt clay.')
        self.assertEqual(_undumped('x', 'A coat: grey wool, 0.5 m long.'), 'A coat: grey wool, 0.5 m long.')
        self.assertFalse(_well_formed({'visual_desc': self.DUMP}))  # a batch entry like it is described alone

    def test_another_persons_trait_is_cut_from_a_look(self):
        lin = {'type': 'Character', 'ref_name': 'Lin', 'chapters': ['c1'], 'visual_desc': 'Plump man in a uniform.',
               'refs': [{'fact': 'wearing uniform one size too big'}, {'fact': 'wearing boots one size too small'}]}
        chen = {'type': 'Character', 'ref_name': 'Chen', 'chapters': ['c1'], 'refs': [{'fact': 'twenty-six years old'}],
                'visual_desc': 'Twenty-six-year-old robotics engineer wearing a uniform that is one size too big, '
                               'with boots one size too small, carrying a paper checklist and pencil.'}
        far = {**chen, 'ref_name': 'Far', 'chapters': ['c9']}  # shares no chapter with Lin: nothing to copy from
        entities = {'lin': lin, 'chen': chen, 'far': far}
        _drop_bleed(entities)
        self.assertEqual(chen['visual_desc'], 'Twenty-six-year-old robotics engineer, carrying a paper checklist and pencil.')
        self.assertEqual(lin['visual_desc'], 'Plump man in a uniform.')
        self.assertIn('one size too big', far['visual_desc'])


class ObjectVariantTests(unittest.TestCase):
    def test_an_object_gets_a_card_per_variant_and_the_screenplay_sees_it(self):
        bible = {'periods': [{'id': 'T01', 'label': 'night'}, {'id': 'T02', 'label': 'day two'}], 'entities': {}}
        krab = {'key': 'krab', 'ref_name': 'Krab-04471', 'type': 'Object', 'variants': [
            {'label': 'severed-leg', 'time_context': {'from': 'T02', 'to': 'T02'}, 'context': 'after the shot',
             'variance': 'one leg gone', 'description': 'seven legs'}]}
        self.assertEqual([s.name for s in plan(bible, krab, None)], ['Krab-04471', 'Krab-04471-Severed-Leg'])
        refs = {'Krab-04471': {'type': 'Object'},
                'Krab-04471-Severed-Leg': {'type': 'Object', 'character_ref': 'Krab-04471', 'context': 'after the shot'}}
        self.assertEqual(entries(refs)['thing'], [{'ref_name': 'Krab-04471', 'variations': [
            {'ref_name': 'Krab-04471-Severed-Leg', 'when': 'after the shot'}]}])


class VideoPromptTests(unittest.TestCase):
    SCENE = {'location': 'Post', 'scene_logline': 'Lin watches; the lights die at P4.', 'turn_panel': 4}

    def test_a_silent_clip_is_not_told_to_pause_after_spoken_lines(self):
        silent = build_video_prompt({'motion_intent': 'Lin waits.'}, [], [], 4)
        self.assertNotIn('silence after each spoken line', silent)
        self.assertIn('Silence lock', silent)
        self.assertIn('silence after each spoken line', build_video_prompt({'voiceover': 'Тишина.'}, [], [], 4))

    def test_only_the_turn_panel_is_told_of_the_turn(self):
        p1 = build_video_prompt({'motion_intent': 'Lin waits.', 'panel_index': 1}, [], [], 4, scene=self.SCENE)
        self.assertNotIn('turns at P', p1)
        self.assertNotIn("scene's turn", p1)
        p4 = build_video_prompt({'motion_intent': 'The lights die.', 'panel_index': 4}, [], [], 4, scene=self.SCENE)
        self.assertIn("This shot is the scene's turn.", p4)


class EpisodeTests(unittest.TestCase):
    def test_a_paragraph_copied_into_the_next_episode_is_flagged(self):
        para = ('Он поставил галочку в пункте шестнадцать и подумал, что после смены нужно будет купить свежих '
                'овощей, потому что надоела лапша из пластикового контейнера. Надоела лапша. ')
        eps = [{'episode_id': 4, 'raw_narrative': 'Начало четвёртого. ' + para},
               {'episode_id': 5, 'raw_narrative': 'Начало пятого эпизода, совсем другое. ' + para}]
        self.assertEqual([i.scene_id for i in _repeated_narrative(eps)], [5])
        self.assertEqual(_repeated_narrative(eps[:1]), [])



class PovOverParapetTests(unittest.TestCase):
    """Sniper S1P1: a prone man's point of view 0.75 m behind a 1 m parapet framed nothing but brick; S1P4: the lens
    backed off over the parapet he lay against, out over the street."""
    HEAD, TARGET = (20.0, 8.25, 0.35), (20.0, 16.25, 0.3)
    PARAPET = ('front-brick-parapet', 20.0, 8.6, 3.5, 0.3, 1.0)  # (id, x, y, half x, half y, top)

    def test_rises_over_the_parapet_and_backs_off_to_keep_the_head(self):
        bx, by, z = _over_look(self.HEAD, (0.0, 1.0), 0.4, self.TARGET, 36.0, [self.PARAPET])
        self.assertAlmostEqual(z, 1.2)
        self.assertLess(by, -2.0)  # back onto the deck behind him

    def test_a_solid_behind_the_subject_is_no_obstacle_to_the_look(self):
        bx, by, z = _over_look(self.HEAD, (0.0, -1.0), 0.4, (20.0, 4.0, 0.3), 36.0, [self.PARAPET])
        self.assertEqual(z, 0.4)
        self.assertAlmostEqual(math.hypot(bx, by), _POV_BACK_M)

    def test_a_high_lens_slides_along_the_parapet_instead_of_over_it(self):
        u = (-0.82, -0.57)  # toward the far party edge, diagonally away from the parapet he lies against
        bx, by, z = _over_look(self.HEAD, u, 1.1, (16.8, 6.05, 0.3), 36.0, [self.PARAPET])
        self.assertGreater(bx, 2.0)       # back along his body
        self.assertEqual(by, 0.0)         # not through the parapet
        self.assertEqual(z, 1.1)

    def test_a_clear_look_keeps_the_shoulder_camera(self):
        bx, by, z = _over_look(self.HEAD, (0.0, 1.0), 0.4, self.TARGET, 36.0, [])
        self.assertEqual((z, round(math.hypot(bx, by), 3)), (0.4, _POV_BACK_M))

if __name__ == '__main__':
    unittest.main()
