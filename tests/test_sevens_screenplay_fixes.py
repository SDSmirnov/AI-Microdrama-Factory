"""Fixes from the Sevens full-screenplay review: four speeches in one 10 s shot of the cafe talk; Frelaine's thought
'You don't kill the girl you love' said aloud with Janet 3 m off; the cab scene's first line spoken at the curb in
the scene before it."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.core import prompts as prompts_mod
from lib.core.prompts import VOICE_BUDGET, VOICE_CHARS_PER_SEC, WORDS_PER_SEC, video_max_seconds
from lib.studio import panel_lint
from lib.studio.screenwriter import plan_lint


def _plan(*seeds: str) -> dict:
    blocks = '\n'.join(f"P{i} [dialogue_exchange | MS | Cafe]:\nACTION: x\nDIALOGUE SEED: {seed}"
                       for i, seed in enumerate(seeds, 1))
    return {'episodes': [{'episode_id': 6, 'scenes': [{'scene_local_id': 2, 'scene_instructions': blocks}]}]}


class VoiceBudgetTests(unittest.TestCase):
    def test_one_budget_at_natural_speech(self):
        self.assertEqual(VOICE_CHARS_PER_SEC, 15)
        self.assertIn('15 characters a second', VOICE_BUDGET)
        for style in ('vertical_9_16_generic', 'action_movie_16_9_wide', 'vertical_9_16_microdrama'):
            loaded = prompts_mod.load_prompts(style)[0]
            self.assertIn(VOICE_BUDGET, loaded['screenplay'], style)
            self.assertNotIn('24 char', loaded['screenplay'] + loaded.get('pass3_motion_audio', ''), style)

    def test_a_panel_over_the_budget_is_sent_back(self):
        """S3P13: 217 chars of speech in a 10 s clip passed the old 24 chars a second."""
        panel = {'panel_index': 13, 'duration': 10, 'motion_prompt': 'x', 'voiceover': '',
                 'dialogue': 'Janet (f): ' + 'word ' * 40}
        self.assertTrue(any('budget' in i.message for i in panel_lint.motion_issues({'panels': [panel]}, 3)))


class CrowdedSeedTests(unittest.TestCase):
    def test_a_seed_longer_than_any_clip_gets_panels_of_its_own(self):
        cap = round(WORDS_PER_SEC * video_max_seconds())
        long = ' / '.join(f'Janet: “{"word " * 10}”' for _ in range(cap // 10 + 1))
        [issue] = plan_lint.crowded_issues(_plan(long, 'Frelaine: “Janet what?” / Janet: “Janet Patzig.”'))
        self.assertEqual(issue.panel_index, 1)


class NarrationSpokenTests(unittest.TestCase):
    SOURCE = ('But the moment had passed for him, irrevocably. You don’t kill the girl you love.\n\n'
              'She was silent for a moment. “I’ll be sorry to see you go. Send roses to my funeral.”\n\n'
              '“Janet,” he said. “I love you.”')

    def test_a_thought_said_aloud_is_flagged(self):
        """S6.2 P6: 'You don't kill the girl you love' as Frelaine's line."""
        plan = _plan('Frelaine: “You don’t kill the girl you love.”', 'Janet: “I’ll be sorry to see you go.”',
                     'VO: “You don’t kill the girl you love.”', 'Frelaine: “Janet. I love you.”')
        self.assertEqual([i.panel_index for i in plan_lint.narration_spoken_issues(plan, self.SOURCE)], [1])

    def test_a_dashed_line_after_narration_is_speech(self):
        source = '— Ты уезжаешь?\n\nОна помолчала. — Мне будет без тебя грустно.'
        self.assertEqual(plan_lint.narration_spoken_issues(_plan('Джанет: «Мне будет без тебя грустно.»'), source), [])

    def test_a_text_that_marks_no_speech_is_not_checked(self):
        source = 'Моя сестра совершила ошибку.\n\nОн отвернулся к окну.'
        self.assertEqual(plan_lint.narration_spoken_issues(_plan('Марк: «Моя сестра совершила ошибку.»'), source), [])


class ForeignLineTests(unittest.TestCase):
    CURB = 'P2 [action | MS | Street]:\nACTION: x\nDIALOGUE SEED: — silence —'
    CAB = 'P1 [scene_open | MS | Cab]:\nACTION: x\nDIALOGUE SEED: Frelaine: “Drive around the block very slowly.”'

    def test_another_scenes_line_is_sent_back(self):
        """S1P2: the cab scene's first line spoken at the curb, then again as the cab scene opened."""
        p3 = {'panels': [{'panel_index': 2, 'dialogue': 'Frelaine (m): Drive around the block very slowly.'}]}
        [issue] = panel_lint.foreign_line_issues(p3, 1, self.CURB, self.CAB)
        self.assertEqual(issue.panel_index, 2)
        self.assertEqual(panel_lint.foreign_line_issues(p3, 2, self.CAB, self.CURB), [])


if __name__ == '__main__':
    unittest.main()


class SketchReviewSeatingTests(unittest.TestCase):
    """The Sevens sketch review: a pair floating over the arena's stands, a couple sat into one spot of a couch,
    Frelaine sat inside the cafe table, the lighter in Janet's hand filmed from behind her shoulder."""

    def test_a_stepped_shape_is_rows_of_seats(self):
        """S5: 'folding seats on concrete tiers', six 1.8 m steps and no count, sat its pair inside the concrete."""
        from lib.studio.room_models import tiers
        steps = {'operations': [{'type': 'box', 'h': 1.8, 'w': 13.0, 'd': 0.75, 'dy': 0.75, 'dz': 1.8, 'count': 6}]}
        stands = {'id': 'stands', 'label': 'Dark-green folding seats on concrete tiers', 'category': 'bench',
                  'custom_shape': steps}
        self.assertEqual(tiers(stands), (6, 1.8))
        moulding = {**stands, 'custom_shape': {'operations': [{**steps['operations'][0], 'dz': 0.02}]}}
        self.assertEqual(tiers(moulding), (0, 0.0))

    def test_the_far_and_entrance_ends_of_a_couch_are_apart(self):
        """S6P2: 'at its entrance end' and 'at the far end of the couch' sat both at its centre."""
        from test_learning_run_fixes import LIVING, on
        from test_placement_semantics import panel
        from lib.studio.positions import resolve
        poses = resolve(panel(on('Martin', 'oatmeal-sofa', position='seated on [oatmeal-sofa] at its entrance end'),
                              on('Eva', 'oatmeal-sofa', position='seated on [oatmeal-sofa] at the far end'),
                              ref='Living-View-From-Entrance'), LIVING)
        self.assertGreater((poses['Eva'].y - poses['Martin'].y) * 5.5, 0.8)

    def test_across_the_table_sits_on_its_other_side(self):
        """S3P4: 'on the street side of [janets-table], 0.8m from Zhanet across the table' sat inside its top."""
        import math
        from test_placement_semantics import CAFE, actor, panel
        from lib.studio.positions import resolve
        poses = resolve(panel(
            actor('Zhanet', 'janets-table', relation='at', posture='seated', position='seated at [janets-table]'),
            actor('Stenton', relation='in-front-of', target='Zhanet', distance=0.8, posture='seated',
                  position='seated on the street side of [janets-table], 0.8m from Zhanet across the table')), CAFE)
        table = next(o for o in CAFE['objects'] if o['id'] == 'janets-table')
        t = (table['x'] * 20, table['y'] * 40)
        s, z = (poses['Stenton'].x * 20, poses['Stenton'].y * 40), (poses['Zhanet'].x * 20, poses['Zhanet'].y * 40)
        self.assertGreater(math.dist(s, t), table['width_x'] * 20 / 2)  # not in the table's top
        self.assertLess((s[0] - t[0]) * (z[0] - t[0]) + (s[1] - t[1]) * (z[1] - t[1]), 0)

    def test_a_prop_in_someones_extended_right_hand_is_held(self):
        """S7P14: 'in Janet's extended right hand' was held by nobody; the insert came over her shoulder."""
        from lib.studio.positions import prop_holder
        state = {'actors': [{'name': 'Janet-Marie-Patzig'}],
                 'props': [{'name': 'Lighter', 'position': "in Janet's extended right hand, base pointed at him"}]}
        self.assertEqual(prop_holder(state, 'Lighter'), 'Janet-Marie-Patzig')


class LostPanelTests(unittest.TestCase):
    """S4: Pass 1 wrote 2 of the plan's 3 panels and lost 'Just for the moment'; a retry fixing the count but adding a
    minor issue lost to it."""

    def test_the_panel_count_outweighs_other_issues_and_earns_a_second_retry(self):
        from lib.studio.ledger import Issue
        from lib.studio.screenwriter.enforce import _enforce_lint
        two, three = {'panels': [{'panel_index': 1}, {'panel_index': 2}]}, {'panels': [{}, {}, {}]}
        replies = iter([two, three])

        def lint(r):
            count = [Issue(4, 'scene', '', '2 panels: write exactly 3')] if len(r['panels']) != 3 else []
            return count + ([Issue(4, 1, '', 'minor')] * (2 if r is three else 0))

        kept = _enforce_lint(two, lambda block: next(replies), lint, 'Pass 1', patch=False,
                             severe=lambda i: i.message.endswith('write exactly 3'))
        self.assertIs(kept, three)


class StoryCarTests(unittest.TestCase):
    def test_a_scene_showing_the_storys_car_has_it_among_its_places(self):
        """S5.2: 'a cab waits at the curb', Frelaine at its open door, in a single-street scene: no car drawn."""
        from lib.studio import ledger
        refs = {'Cab-Interior-From-Entrance': {'type': 'Vehicle'}, 'Street-View-Primary': {'type': 'Outdoor'}}
        curb = {'scene_local_id': 2, 'location': 'Street', 'environment': {'kind': 'single', 'places': ['Street']},
                'scene_instructions': 'P1 [scene_open | WS | Street]:\n  ACTION: a cab waits at the curb; he holds its door.'}
        ride = {'scene_local_id': 1, 'location': 'Cab', 'environment': {'kind': 'area', 'places': ['Cab', 'Street']},
                'scene_instructions': ''}
        plan = {'episodes': [{'episode_id': 5, 'scenes': [ride, curb]}]}
        [issue] = [i for i in ledger.screenplay_issues(plan, refs) if 'vehicle of the story' in i.message]
        self.assertEqual((issue.scene_id, issue.character), ('5.2', 'Cab'))
        curb['environment'] = {'kind': 'area', 'places': ['Street', 'Cab']}
        self.assertFalse([i for i in ledger.screenplay_issues(plan, refs) if 'vehicle of the story' in i.message])


class StandLandingTests(unittest.TestCase):
    def test_a_stand_far_from_the_wall_it_rises_toward_has_no_landing_over_the_arena(self):
        """S5: the arena's rear grandstand, rising toward the field, put its top row's 10.75 m floor under the whole
        arena and sat the couple at the far stands up there."""
        from lib.studio.room_geometry import rake_floor_m
        room = (45.0, 65.0)
        stand = {'id': 'rear-grandstand', 'x': 0.5, 'y': 0.0, 'width_x': 0.9, 'depth_y': 0.1, 'facing_degrees_y': 0,
                 'category': 'bench', 'tiers': 6, 'tier_rise_m': 2.15}
        self.assertIsNone(rake_floor_m(stand, 3.2, 31.9, room))
        self.assertEqual(rake_floor_m(stand, 22.5, 3.0, room), 5 * 2.15)  # its own top row stands


class OneWordAnchorTests(unittest.TestCase):
    def test_a_one_word_anchor_is_where_pass_1a_puts_them(self):
        """S7: Pass 1A sat Janet in [armchair]; '[armchair]' read as no anchor, so carrying her over from S6's
        [kitchenette-doorway] cost nothing and she sat on air at the doorway through P1-P5."""
        from lib.studio import ledger
        panel = {'state': {'actors': [{'name': 'Janet', 'position': 'seated in [armchair] near the far corner'}]}}
        self.assertEqual(ledger.places(panel)['Janet'].anchor, 'armchair')
        self.assertEqual(ledger.ANCHOR.findall('on [couch] toward [couch-side-table], at [P1]'), ['couch', 'couch-side-table'])


class SofaSideTests(unittest.TestCase):
    def test_beside_him_at_the_sofa_end_sits_on_the_cushion_beyond_him(self):
        """S7P6: Frelaine at the couch's entrance end, Janet 'on his left' — off its end; _settle pushed her off it."""
        from lib.studio import positions
        couch = {'id': 'couch', 'x': 0.9182, 'y': 0.5238, 'width_x': 0.1636, 'depth_y': 0.4762,
                 'facing_degrees_y': 270, 'category': 'sofa', 'placement': 'floor'}
        him = positions._Spot(5.05, 1.53, 'couch', (-1.0, 0.0), True)
        her = positions._place({'relation': 'left-of', 'target': 'Him', 'side': -1, 'distance_m': 0.5,
                                'posture': 'seated'}, {'objects': [couch], 'zones': []}, (5.5, 4.2), {'Him': him})
        self.assertEqual(her.anchor, 'couch')
        self.assertAlmostEqual(her.y, 2.03, places=2)


class UnseenWatchersTests(unittest.TestCase):
    def panel(self, **extra):
        watcher = {'name': 'Janet', 'in_frame': False, 'pos': {'x_m': 3.2, 'y_m': 32.5}}
        return {'state': {'actors': [{'name': 'Netman', 'in_frame': True}, watcher]},
                'visual_start': 'MS 36mm eye-level\nNetman: standing\nJanet: seated, gaze:sand-floor',
                'visual_end': 'Netman: falling\nJanet: seated, chin lifted',
                'motion_prompt': '0s Janet: seated.\n2.0s→2.8s: Netman folds; CONCURRENT: Janet chin lifts 5°\n'
                                 '2.8s→4.0s: Netman collapses; Janet chest rises.', **extra}

    def test_a_watcher_the_blocking_leaves_out_stays_out_of_the_clip(self):
        """S5P2: the couple in the stands acted in Pass 3's motion, so the clip took their refs and drew them by the
        fighters the frame held."""
        from lib.animation.prompt_builder import off_screen, without_unseen
        p = self.panel()
        self.assertEqual(off_screen(p), ['Janet'])
        shot = without_unseen(p)
        self.assertNotIn('Janet', shot['visual_start'] + shot['visual_end'] + shot['motion_prompt'])
        self.assertEqual(shot['motion_prompt'], '2.0s→2.8s: Netman folds.\n2.8s→4.0s: Netman collapses.')

    def test_the_blocking_lets_them_walk_in(self):
        from lib.animation.prompt_builder import off_screen
        self.assertEqual(off_screen(self.panel(screen_directions=['Janet enters from the left'])), [])

    def test_walking_into_the_end_frame_still_enters(self):
        from lib.animation.prompt_builder import off_screen
        p = self.panel()
        p['visual_start'] = 'MS 36mm eye-level\nNetman: standing'
        self.assertEqual(off_screen(p), [])


class CafeTerraceTests(unittest.TestCase):
    def test_a_table_against_the_facade_is_a_table(self):
        """S3P5: 'Janet's table against facade' was drawn as a 16 m slab on the building line."""
        from lib.studio.room_models import is_facade
        self.assertFalse(is_facade({'id': 'f-janets-table', 'label': "Janet's table against facade: single chair"}))
        self.assertTrue(is_facade({'id': 'right-facade-01-cafe', 'label': 'cafe frontage, dark-wood storefront'}))

    def test_whom_camera_position_frames(self):
        """S3P5: 'Stanton at the marble table, Janet opposite him, the waiter beyond' framed Janet, whom Pass 1A left
        out; 'out of frame beyond' frames nobody."""
        from lib.studio.room_blocking import _framed_by_camera
        names = {'Stanton-Frelaine', 'Janet-Marie-Patzig', 'Waiter'}
        cam = 'the terrace: Stanton Frelaine at the marble table, Janet-Marie Patzig opposite him, the waiter beyond'
        self.assertEqual(_framed_by_camera({'camera_position': cam}, names), names)
        cam = "at zone-coffee-table-front, Janet-Marie-Patzig's face in the armchair, Stanton-Frelaine out of frame beyond"
        self.assertEqual(_framed_by_camera({'camera_position': cam}, names), {'Janet-Marie-Patzig'})


class CabDriverTests(unittest.TestCase):
    def test_a_driver_just_past_the_frame_edge_is_drawn(self):
        """S2P2: a CU through the rear window on the rear-right passenger left the driver 5° past the edge; the render
        framed wider and drew the cab with no one at the wheel, or him without his reference."""
        from lib.studio import vehicle_geometry as vg
        from lib.studio.blocking import Camera
        body = vg.BODIES['sedan']
        cam = Camera((0.0, -3.13, 1.08), (0.44, -1.04, 0.96), 28.0, 16.0)
        driver, rear = vg.Occupant('Cab-Driver', 'driver'), vg.Occupant('Stanton', 'rear-right')
        self.assertEqual(vg._placement(cam, driver, body, 'lhd')[:2],
                         ('at the frame-left edge, at the wheel, cut by the frame', True))
        self.assertTrue(vg._placement(cam, rear, body, 'lhd')[2])
        wide_of = Camera((0.0, -3.13, 1.08), (1.6, -1.04, 0.96), 28.0, 16.0)  # far past the edge: still out
        self.assertFalse(vg._placement(wide_of, driver, body, 'lhd')[1])


class PartOfAnotherTests(unittest.TestCase):
    def test_worn_things_and_furniture_get_no_card(self):
        """Sevens: a Protec-Suit jacket card in charcoal fought Frelaine's forest-green suit look; the couch and the
        coffee table had cards beside the room's views."""
        from lib.studio.archivist import needs_ref
        def obj(key): return {'key': key, 'name': key, 'type': 'Object', 'refs': [{}] * 4, 'chapters': ['1']}
        for key in ('protec-suit-special', 'frelaines-belt', 'couch', 'coffee-table', 'largest-armchair'):
            self.assertFalse(needs_ref(obj(key)), key)
        for key in ('revolver', 'cigarette-lighter-weapon', 'suitcase', 'trick-canes'):
            self.assertTrue(needs_ref(obj(key)), key)
        self.assertTrue(needs_ref({**obj('couch'), 'type': 'Character'}))


class StagingTests(unittest.TestCase):
    def test_venues_and_streets_get_their_staging_grammar(self):
        from lib.core.prompts import STREET_STAGING, VENUE_STAGING
        from lib.studio.screenwriter.passes import _staging, staging_block

        def card(kind, desc, *objects):
            return {'type': kind, 'visual_desc': desc,
                    'anchor_points': {'room_m': [20, 30], 'objects': list(objects), 'zones': []}}
        refs = {
            'Arena-View-Primary': card('Outdoor', 'LOCATION TYPE: large oval outdoor stadium arena, 65 m long'),
            'Hall-View-From-Entrance': card('Room', 'Lecture theatre', {
                'id': 'rows', 'label': 'raked rows of seats', 'tiers': 8, 'tier_rise_m': 0.5,
                'facing_degrees_y': 0, 'x': 0.5, 'y': 0.5, 'width_x': 0.8, 'depth_y': 0.5}),
            'Street-View-Primary': card('Outdoor', 'A side street', {
                'id': 'right-facade-01', 'label': 'brick facade', 'x': 0.9, 'y': 0.5}),
            'Park-View-Primary': card('Outdoor', 'An open meadow', {'id': 'oak', 'label': 'oak tree', 'x': 0.5, 'y': 0.5}),
            'Basement-View-From-Entrance': card('Room', 'A wide cinematic shot into a basement shelter'),
            'Roof-View-Primary': card('Outdoor', 'A flat roof', {'id': 'facade', 'label': 'facade', 'x': 0.9, 'y': 0.5}),
        }
        for place, want in (('Arena', VENUE_STAGING), ('Hall', VENUE_STAGING), ('Street', STREET_STAGING),
                            ('Park', ''), ('Basement', ''), ('Roof', '')):
            self.assertEqual(_staging(place, refs.get), want, place)
        both = {'location': 'Street', 'environment': {'kind': 'area', 'places': ['Arena', 'Street']}}
        self.assertEqual(staging_block(both, refs.get), f"{STREET_STAGING}\n\n{VENUE_STAGING}")


class Sevens07PlanTests(unittest.TestCase):
    @staticmethod
    def plan(header, seed, **scene):
        return {'episodes': [{'episode_id': 1, 'scenes': [{'scene_local_id': 2, 'location': 'Street', 'panel_count': 1,
                                                          'scene_instructions': f"{header}:\n  ACTION: x\n"
                                                                                f"  DIALOGUE SEED: {seed}\n", **scene}]}]}

    def test_a_two_word_speaker_is_named(self):
        from lib.studio.screenwriter import plan_lint
        seed = 'Frelaine: “Janet what?” / Janet-Marie Patzig: “Janet Patzig.”'
        self.assertEqual(plan_lint.speaker_issues(self.plan('P1 [dialogue | MS | Street]', seed)), [])
        self.assertEqual(len(plan_lint.speaker_issues(self.plan('P1 [dialogue | MS | Street]', '“Hi.” / he said: “Go.”'))), 1)

    def test_a_scale_that_is_no_scale_and_a_seed_of_five_turns(self):
        from lib.studio.screenwriter import plan_lint
        five = ' / '.join(f'{n}: “{w}.”' for n, w in zip(['Frelaine', 'Janet', 'Frelaine', 'Janet', 'Frelaine'], 'abcde'))
        issues = [str(x) for x in plan_lint.shot_issues(self.plan('P1 [dialogue_exchange | OTS | Street]', five))]
        self.assertEqual(len(issues), 2)
        self.assertIn("SCALE 'OTS'", issues[0])
        self.assertIn('5 turns', issues[1])
        run = 'Janet: “a.” / Janet: “b.” / Frelaine: “c.” / Janet: “d.” / Frelaine: “e.”'  # one speaker's run is one turn
        self.assertEqual(plan_lint.shot_issues(self.plan('P1 [dialogue | MCU | Street]', run)), [])

    def test_a_car_scene_seen_through_its_window_and_empty_states(self):
        from lib.studio import ledger
        refs = {'Cab-Interior-From-Entrance': {'type': 'Vehicle'}, 'Stanton-Frelaine': {'type': 'Character'}}
        scene = {'scene_local_id': 1, 'location': 'Cab', 'environment': {'kind': 'single', 'places': ['Cab']},
                 'initial_disposition': 'Stanton Frelaine in the rear seat; the cafe through the right-rear window.',
                 'scene_instructions': 'P1 [a | MS | Cab]:\n  ACTION: he waits', 'entry_state': [], 'exit_state': []}
        issues = [str(x) for x in ledger.screenplay_issues({'episodes': [{'episode_id': 1, 'scenes': [scene]}]}, refs)]
        self.assertTrue(any("seen 'through the right-rear window'" in x for x in issues), issues)
        self.assertEqual(sum('is empty' in x for x in issues), 2)
        nobody = {**scene, 'initial_disposition': 'An empty cab at the curb.'}
        issues = [str(x) for x in ledger.screenplay_issues({'episodes': [{'episode_id': 1, 'scenes': [nobody]}]}, refs)]
        self.assertFalse(any('is empty' in x or 'through' in x for x in issues), issues)


class AtTheWheelTests(unittest.TestCase):
    def test_the_cab_driver_takes_the_free_wheel(self):
        """Sevens.07: Cab-Driver sat in front-passenger in every cab scene, nobody at the wheel."""
        from lib.studio.vehicle_geometry import at_the_wheel
        refs = {'Cab-Driver': {'type': 'Character', 'logline_subject_info': 'A sardonic New York cab driver'},
                'Stanton-Frelaine': {'type': 'Character', 'role': 'clothier'}}
        state = [{'character': 'Stanton-Frelaine', 'vehicle_position': 'rear-right'},
                 {'character': 'Cab-Driver', 'vehicle_position': 'front-passenger'}]
        self.assertEqual(at_the_wheel(state, refs), ['Cab-Driver'])
        self.assertEqual(state[1]['vehicle_position'], 'driver')
        taken = [{'character': 'Stanton-Frelaine', 'vehicle_position': 'driver'},
                 {'character': 'Cab-Driver', 'vehicle_position': 'front-passenger'}]  # someone drives: left as written
        self.assertEqual(at_the_wheel(taken, refs), [])

    def test_a_hero_driving_himself_takes_the_wheel_and_no_cabbie_drives_his_car(self):
        from lib.studio.vehicle_geometry import at_the_wheel, driver_ref, said_driving
        refs = {'Cab-Driver': {'type': 'Character', 'logline_subject_info': 'A sardonic New York cab driver'},
                'Stanton-Frelaine': {'type': 'Character', 'role': 'clothier'}}
        state = [{'character': 'Stanton-Frelaine', 'vehicle_position': 'front-passenger'},
                 {'character': 'Janet-Marie-Patzig', 'vehicle_position': 'rear-right'}]
        self.assertEqual(at_the_wheel(state, refs, 'Frelaine sits behind the wheel of his Buick.'), ['Stanton-Frelaine'])
        self.assertFalse(said_driving('Stanton-Frelaine', 'Frelaine watches the cab driving past.'))
        self.assertEqual(driver_ref('Buick', refs, ('Stanton-Frelaine',), 'They ride north.'), 'Driver')
        self.assertEqual(driver_ref('Cab', refs, ('Stanton-Frelaine',)), 'Cab-Driver')


class InsertsBlockTests(unittest.TestCase):
    def test_pass3_hears_which_close_panels_hold_no_face(self):
        """Sevens S2P6: ECU FRAME LAW wrote Janet's hands on the lighter as a face."""
        from lib.studio.screenwriter.passes import inserts_block
        p1 = {'panels': [
            {'panel_index': 1, 'scale': 'ECU', 'drama_requirements': {'focus_priority': {
                'primary_target': "Janet's hands on the lighter", 'secondary_target': None}}},
            {'panel_index': 2, 'scale': 'ECU', 'drama_requirements': {'focus_priority': {
                'primary_target': "Frelaine's eyes", 'secondary_target': None}}},
            {'panel_index': 3, 'scale': 'MS', 'drama_requirements': {'focus_priority': {
                'primary_target': "Janet's hands", 'secondary_target': None}}}]}
        block = inserts_block(p1, {'panels': []})
        self.assertIn('- P1: a close shot of hands, no face', block)
        self.assertNotIn('P2', block)
        self.assertNotIn('P3', block)
        self.assertEqual(inserts_block({'panels': p1['panels'][1:]}, None), '')

    def test_a_face_held_behind_a_hand_or_prop_is_no_insert(self):
        """Sevens.07 S3P17: 'Janet's set jaw' with Frelaine's finger in the foreground; S7P14: the lighter with Janet's
        face behind it."""
        from lib.studio.blocking import insert_prop, part_shot
        jaw = {'scale': 'CU', 'drama_requirements': {'focus_priority': {
            'primary_target': "Janet-Marie Patzig's set jaw",
            'secondary_target': "Stanton Frelaine's raised finger in the foreground"}}}
        self.assertIsNone(part_shot(jaw))
        lighter = {'scale': 'CU', 'state': {'props': [{'name': 'Lighter', 'position': "in Janet's right hand"}]},
                   'drama_requirements': {'focus_priority': {'primary_target': 'Lighter'}, 'movement_intent': {
                       'target_trajectory': "Creep toward the raised lighter's base and Janet's face behind it"}}}
        self.assertIsNone(insert_prop(lighter))
        lighter['drama_requirements']['movement_intent']['target_trajectory'] = 'Creep toward the raised base'
        self.assertEqual(insert_prop(lighter), 'Lighter')


class CafeTableTests(unittest.TestCase):
    """Sevens.07 S3/S4: Janet at her table with her back to the cafe facade, the Waiter 'behind' her."""
    ANCHORS = {'room_m': [18, 45], 'zones': [], 'objects': [
        {'id': 'right-facade-01-cafe', 'x': 1.0, 'y': 0.284, 'width_x': 0.01, 'depth_y': 0.08, 'facing_degrees_y': 180,
         'category': 'panel', 'placement': 'floor', 'height_m': 4},
        {'id': 'f-janets-table', 'x': 0.95, 'y': 0.316, 'width_x': 0.039, 'depth_y': 0.016, 'facing_degrees_y': 180,
         'category': 'table', 'placement': 'floor', 'height_m': 0.75}]}

    def _panel(self, *actors):
        return {'state': {'actors': [{'in_frame': True, **a} for a in actors]}}

    def test_back_to_the_facade_she_faces_the_street(self):
        from lib.studio import positions
        janet = {'name': 'Janet', 'position': 'seated in the chair at [f-janets-table] against [right-facade-01-cafe]',
                 'placement': {'anchor': 'f-janets-table', 'relation': 'on', 'posture': 'seated'}}
        pose = positions.resolve(self._panel(janet), self.ANCHORS)['Janet']
        self.assertGreater(pose.x * 18, 17.1)  # between the table and the facade
        self.assertEqual(round(pose.facing_deg), 270)  # toward the street

    def test_someone_pushed_off_another_at_a_bound_steps_aside(self):
        from lib.studio import positions
        points = {'Janet': [17.75, 14.22], 'Waiter': [17.75, 14.22]}
        positions._settle(points, {'room_m': [18, 45], 'objects': [], 'zones': []}, (18, 45), {})
        self.assertGreaterEqual(abs(points['Waiter'][1] - 14.22), positions._PERSONAL_M - 1e-6)


class CarHeaderTests(unittest.TestCase):
    def test_a_car_panel_without_a_seat_camera_loses_the_placeholder_brackets(self):
        """Sevens.07 S2P7: only Janet outside in frame, no seat camera; '[ECU] [100]mm [eye-level] cam@[…]' stayed."""
        from lib.studio import room_blocking
        panel = {'visual_start': '[ECU] [100]mm [eye-level] cam@[Cab-Rear-Side-Window]\nJanet: lighter', 'state': {}}
        room_blocking._car_shot(panel, {}, lambda _: None, '16:9')
        self.assertEqual(panel['visual_start'], 'ECU 100mm eye-level cam@Cab-Rear-Side-Window\nJanet: lighter')


class ArenaAndRugTests(unittest.TestCase):
    """Sevens.07 S5 (stands, high wire, animals) and S7P20 (lying on the rug)."""

    def test_a_high_wire_is_walked_at_its_height_and_along_it(self):
        from lib.studio import positions
        anchors = {'room_m': [45, 65], 'room_height_m': 18, 'zones': [], 'objects': [
            {'id': 'near-highwire-tower', 'x': 0.5, 'y': 0.05, 'z': 0, 'height_m': 15, 'width_x': 0.05, 'depth_y': 0.05},
            {'id': 'far-highwire-tower', 'x': 0.5, 'y': 0.9, 'z': 0, 'height_m': 15, 'width_x': 0.05, 'depth_y': 0.05},
            {'id': 'highwire-cable', 'label': 'Braided steel cable 12m above sand', 'x': 0.5, 'y': 0.475, 'z': 0.67,
             'height_m': 0.05, 'width_x': 0.01, 'depth_y': 0.85, 'category': 'generic'}]}
        duel = {'state': {'actors': [
            {'name': 'Duelist', 'in_frame': True,
             'position': 'on [highwire-cable], 10m from [near-highwire-tower] toward [far-highwire-tower]',
             'placement': {'anchor': 'highwire-cable', 'relation': 'on', 'posture': 'standing'}},
            {'name': 'Second', 'in_frame': True, 'position': 'on [highwire-cable], 20m from Duelist toward [far-highwire-tower]',
             'placement': {'target': 'Duelist', 'relation': 'behind', 'distance_m': 20, 'posture': 'standing'}}]}}
        poses = positions.resolve(duel, anchors)
        self.assertAlmostEqual(poses['Duelist'].y * 65, 13.25, delta=0.5)
        self.assertGreater(poses['Duelist'].floor_m, 11)
        self.assertGreater(poses['Second'].floor_m, 11)
        self.assertAlmostEqual(poses['Second'].x, 0.5, delta=0.01)  # on the wire, not beside it
        self.assertGreater(poses['Second'].y * 65 - poses['Duelist'].y * 65, 15)

    def test_a_seat_named_after_from_is_a_landmark(self):
        from lib.studio import positions
        actor = {'position': 'lying on his back on the [area-rug] on the side of the [coffee-table] away from the [couch]'}
        anchors = {'objects': [{'id': 'couch', 'category': 'sofa'}, {'id': 'area-rug', 'category': 'patch'},
                               {'id': 'coffee-table', 'category': 'table'}], 'zones': []}
        placement = {'anchor': 'area-rug', 'relation': 'at', 'posture': 'lying'}
        self.assertEqual(positions._named_seat(actor, placement, anchors), placement)

    def test_an_animal_actor_is_sketched_four_legged(self):
        from lib.studio.room_models import animal_size_m
        self.assertEqual(animal_size_m('Lion'), (0.5, 2.0, 1.1))
        self.assertIsNotNone(animal_size_m('Black-Bull'))
        self.assertIsNone(animal_size_m('Dog-Walker'))
        self.assertIsNone(animal_size_m('Swordsman'))

    def test_a_wall_inside_raked_stands_does_not_lift_a_seated_body_a_row(self):
        """S5P1: the announcer wall the plan stood in the stands pushed Janet two rows above Frelaine beside her."""
        from lib.studio import positions
        anchors = {'room_m': [45, 65], 'zones': [], 'objects': [
            {'id': 'stands', 'label': 'folding seats', 'category': 'bench', 'tiers': 6, 'x': 0.03, 'y': 0.5,
             'height_m': 12, 'width_x': 0.1, 'depth_y': 0.2, 'facing_degrees_y': 90},
            {'id': 'announcer-wall', 'label': 'grandstand wall', 'category': 'panel', 'placement': 'floor', 'x': 0.043,
             'y': 0.5, 'height_m': 14, 'width_x': 0.007, 'depth_y': 0.06}]}
        points = {'Janet': [1.88, 33.3]}
        positions._settle(points, anchors, (45, 65), {'Janet': 'stands'})
        self.assertEqual(points['Janet'], [1.88, 33.3])

    def test_on_the_right_side_of_someone_is_their_own_right(self):
        """S5P4 'on the right side of Stanton Frelaine' sat Janet on his left; P11's "on Stanton-Frelaine's right" not."""
        from lib.studio import seating
        names = ['Stanton-Frelaine', 'Janet']
        self.assertEqual(seating.person_side('on the right side of Stanton Frelaine, facing [sand]', 'Stanton-Frelaine',
                                             names), 1)
        self.assertEqual(seating.person_side("on Stanton-Frelaine's left", 'Stanton-Frelaine', names), -1)
        self.assertEqual(seating.person_side('to the left of the door', 'Stanton-Frelaine', names), 0)

    def test_a_gaze_at_nobody_placed_faces_the_stated_way(self):
        """S5P4: 'her own hands' turned Janet from the arena she was 'facing [sand-floor]'."""
        from lib.studio import positions
        anchors = {'room_m': [10, 10], 'zones': [], 'objects': [
            {'id': 'sand-floor', 'category': 'patch', 'x': 0.9, 'y': 0.5, 'width_x': 0.1, 'depth_y': 0.5},
            {'id': 'pillar', 'category': 'column', 'placement': 'floor', 'x': 0.1, 'y': 0.5, 'width_x': 0.05,
             'depth_y': 0.05}]}
        janet = {'name': 'Janet', 'in_frame': True, 'gaze_target': 'her own hands',
                 'position': 'standing at [pillar], facing [sand-floor]',
                 'placement': {'anchor': 'pillar', 'relation': 'at', 'posture': 'standing'}}
        pose = positions.resolve({'state': {'actors': [janet]}}, anchors)['Janet']
        self.assertAlmostEqual(pose.facing_deg % 360, 90, delta=15)  # toward +x, the sand

    def test_no_two_people_in_one_frame_share_a_colour(self):
        """S5P11: twelve names over eight colours drew Frelaine and the Woman-Spectator both blue."""
        from lib.studio.vehicle_geometry import palette
        cast = ('Archer', 'Bull', 'Crowd', 'High-Wire-Duelist', 'Janet', 'Lion', 'Netman', 'Rhino', 'Second-Duelist',
                'Stanton-Frelaine', 'Swordsman', 'Woman-Spectator')
        shown = ['Stanton-Frelaine', 'Janet', 'Woman-Spectator']
        colours = palette(cast, shown)
        self.assertEqual(len({colours[n] for n in shown}), 3)
        self.assertEqual(colours['Stanton-Frelaine'], palette(cast)['Stanton-Frelaine'])  # the first keeps the scene's


class SevensSeventhRunTests(unittest.TestCase):
    """Sevens.07's last screenplay: facades facing along the street, plain-word anchors, cab riders as cargo."""

    def test_a_facade_flush_with_a_side_faces_into_the_street(self):
        from lib.studio.positions import _flush_side
        self.assertEqual(_flush_side({'x': 1.0, 'y': 0.3, 'width_x': 0.01, 'depth_y': 0.2, 'facing_degrees_y': 180}),
                         (-1, 0))
        self.assertEqual(_flush_side({'x': 0.0, 'y': 0.3, 'width_x': 0.01, 'depth_y': 0.2}), (1, 0))
        self.assertIsNone(_flush_side({'x': 0.5, 'y': 0.5, 'width_x': 0.1, 'depth_y': 0.1}))

    def test_an_anchor_said_in_words_is_found(self):
        from lib.studio.positions import _BACK_TO, _said
        anchors = {'objects': [{'id': 'right-facade-01-cafe'}, {'id': 'right-facade-01b-cafe-gap'},
                               {'id': 'janets-table'}, {'id': 'curb-table'}]}
        said = lambda text: (_said(_BACK_TO.search(text), anchors) or {}).get('id')
        self.assertEqual(said('seated at [janets-table] against the cafe facade, facing the sidewalk'),
                         'right-facade-01-cafe')
        self.assertIsNone(said('her back to the table'))  # one word: any table

    def test_cab_riders_stowed_as_cargo_take_the_kerb_seats(self):
        from lib.studio.vehicle_geometry import seated_riders
        refs = {'Cab-Exterior': {'type': 'Vehicle'}, 'Stan': {'type': 'Character'}, 'Jan': {'type': 'Character'}}
        state = [{'character': 'Stan', 'vehicle_position': 'cargo'}, {'character': 'Jan', 'vehicle_position': 'cargo'},
                 {'character': 'Cab-Driver', 'vehicle_position': 'driver'}]
        self.assertEqual(seated_riders(state, refs, 'They ride home.', 'Cab'), ['Stan', 'Jan'])
        self.assertEqual([i['vehicle_position'] for i in state], ['rear-right', 'rear-left', 'driver'])
        stowed = [{'character': 'Stan', 'vehicle_position': 'trunk'}]
        self.assertEqual(seated_riders(stowed, refs, 'Stan is bound in the trunk.', 'Cab'), [])
        self.assertEqual(seated_riders([{'character': 'Stan', 'vehicle_position': 'cargo'}], refs, '', 'Street'), [])


class KerbSideTests(unittest.TestCase):
    def test_a_rider_the_text_sits_on_the_sidewalk_side_sits_there(self):
        """Sevens.07 S2: 'on the sidewalk side' with rear-left; the cab passed the cafe with him at the far window."""
        from lib.studio.vehicle_geometry import kerb_riders as seated_riders
        refs = {'Cab-Exterior': {'type': 'Vehicle'}}
        state = [{'character': 'Stanton-Frelaine', 'vehicle_position': 'rear-left'},
                 {'character': 'Cab-Driver', 'vehicle_position': 'driver'}]
        text = 'Frelaine sits in the rear seat of the cab, on the sidewalk side. The Cab-Driver sits at the wheel.'
        self.assertEqual(seated_riders(state, refs, text, 'Cab'), ['Stanton-Frelaine'])
        self.assertEqual(state[0]['vehicle_position'], 'rear-right')
        pair = [{'character': 'Stan', 'vehicle_position': 'rear-right'}, {'character': 'Janet', 'vehicle_position': 'rear-left'}]
        seated_riders(pair, refs, 'Stan sits on the road side, Janet on the sidewalk side.', 'Cab')
        self.assertEqual([i['vehicle_position'] for i in pair], ['rear-left', 'rear-right'])


class ArenaCameraTests(unittest.TestCase):
    def test_a_focus_flagged_out_of_frame_is_framed(self):
        from lib.studio.room_blocking import _frame_focus
        panel = {'drama_requirements': {'focus_priority': {'primary_target': 'Swordsman'}},
                 'state': {'actors': [{'name': 'Swordsman', 'in_frame': False}, {'name': 'Netman', 'in_frame': True}]}}
        _frame_focus(panel)
        self.assertTrue(panel['state']['actors'][0]['in_frame'])
        panel['state']['must_hide'] = ['Netman']
        panel['drama_requirements']['focus_priority']['primary_target'] = 'Netman'
        panel['state']['actors'][1]['in_frame'] = False
        _frame_focus(panel)
        self.assertFalse(panel['state']['actors'][1]['in_frame'])

    def test_a_camera_at_ring_stands_stands_on_their_first_row(self):
        from lib.studio.room_blocking import _front_row
        from lib.studio.room_geometry import ring_share
        ring = {'x': 0.5, 'y': 0.5, 'width_x': 0.9, 'depth_y': 0.9, 'inner_x': 0.6, 'inner_y': 0.6, 'tiers': 10}
        x, y = _front_row(ring, (50.0, 50.0, 1.6), (-1.0, 0.0), (100, 100))
        self.assertEqual(y, 50.0)
        self.assertLess(ring_share(ring, x, y, (100, 100)), 0.2)  # the first rows, not the sand nor the top
        self.assertGreater(x, 50 + 27)  # back from the subject, past the opening's edge (27 m)
