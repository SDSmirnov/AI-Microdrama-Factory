"""Geometry contract: conflicts, camera intent and geometry-free pass 2."""
import copy
import unittest
from unittest import mock
from lib.core.prompts import actor_line
from lib.studio.continuity.ledger import Issue
from lib.studio.qa.panel_lint import visual_issues
from lib.studio.geometry.blocking.annotation import annotate, with_header
from lib.studio.geometry.blocking.panel_checks import conflicts
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from lib.studio.screenwriter.passes import _pass2_blocking_block
from lib.studio.screenwriter.enforce import _enforce_positions, _position_issues, canonical_refs


ROOM = 'Hall-View-From-Entrance'


DOOR = {'id': 'entrance-door', 'label': 'Door', 'x': 0.5, 'y': 0.0, 'z': 0.4, 'width_x': 0.1, 'depth_y': 0.0}


ANCHORS = {'room_m': [10, 8], 'room_height_m': 3.0, 'objects': [
    DOOR,
    # a long table with a spot in its middle nobody can walk to
    {'id': 'banquet-table', 'label': 'Banquet table', 'x': 0.5, 'y': 0.75, 'z': 0.12, 'width_x': 0.4, 'depth_y': 0.3,
     'height_m': 0.75},
], 'zones': [{'id': 'near-spot', 'label': 'Near spot', 'x': 0.5, 'y': 0.25},
             {'id': 'far-spot', 'label': 'Far spot', 'x': 0.5, 'y': 0.5},
             {'id': 'table-middle', 'label': 'Table middle', 'x': 0.5, 'y': 0.75},
             # in the entrance camera's frame, beside and behind the far-wall camera
             {'id': 'corner-spot', 'label': 'Corner spot', 'x': 0.1, 'y': 0.9}]}


REFS = {ROOM: {'name': ROOM, 'type': 'Room', 'anchor_points': ANCHORS}, 'Ann': {'name': 'Ann'}, 'Max': {'name': 'Max'}}


def at(zone, posture='standing'):
    return {'anchor': zone, 'relation': 'at', 'target': '', 'distance_m': 0, 'posture': posture}


def actor(name, zone, **extra):
    return {'name': name, 'position': f'at [{zone}]', 'in_frame': True, 'visual_ref': name, 'placement': at(zone),
            'gaze_target': None, **extra}


def panel(*actors, focus='Ann', scale='WS', index=1, **extra):
    return {'panel_index': index, 'location_references': [ROOM], 'state': {'actors': list(actors)},
            'drama_requirements': {'shot_scale': scale, 'focus_priority': {'primary_target': focus}}, **extra}


class ConflictTests(unittest.TestCase):
    def test_a_focus_covered_by_another_body_is_a_conflict(self):
        p = panel(actor('Max', 'near-spot'), actor('Ann', 'far-spot'))
        found = conflicts(p, panel_blocking(p, None, REFS.get))
        self.assertEqual([who for who, _ in found], ['Ann'])
        self.assertIn('Max covers their head', found[0][1])

    def test_an_uncovered_focus_is_none(self):
        p = panel(actor('Max', 'near-spot', position='at [near-spot]',
                        placement={**at('near-spot'), 'relation': 'left-of', 'distance_m': 2}),
                  actor('Ann', 'far-spot'))
        self.assertEqual(conflicts(p, panel_blocking(p, None, REFS.get)), [])

    def test_a_move_to_a_spot_no_floor_reaches_is_a_conflict(self):
        p = panel(actor('Ann', 'near-spot', motion_action='walks to [table-middle]'))
        self.assertEqual(conflicts(p, panel_blocking(p, None, REFS.get)),
                         [('Ann', 'moves to [table-middle], which no walkable floor reaches')])
        p['state']['actors'][0]['motion_action'] = 'walks to [far-spot]'
        self.assertEqual(conflicts(p, panel_blocking(p, None, REFS.get)), [])

    def test_annotate_reports_conflicts_per_panel(self):
        p = panel(actor('Max', 'near-spot'), actor('Ann', 'far-spot'), index=3)
        stats = annotate([{'scene_id': 2, 'panels': [p]}], REFS.get)
        self.assertEqual([c[:3] for c in stats['conflicts']], [(2, 3, 'Ann')])

    def test_pass_1b_retries_once_on_a_conflict_and_logs_what_stays(self):
        p1a = {'panels': [panel(actor('Max', 'near-spot'), actor('Ann', 'far-spot'))]}
        p1b = {'panels': [{'panel_index': 1, 'placements': []}]}
        issues = _position_issues(copy.deepcopy(p1a), p1b, {'scene_local_id': 1}, REFS, '9:16')
        self.assertTrue(any('Max covers their head' in i.message for i in issues))
        rerun = mock.Mock(return_value=copy.deepcopy(p1b))
        with self.assertLogs('lib.studio.screenwriter.enforce', 'WARNING') as logs:
            kept = _enforce_positions(p1a, p1b, rerun, {'scene_local_id': 1}, REFS, '9:16')
        rerun.assert_called_once()
        self.assertIn('Max covers their head', rerun.call_args[0][0])
        self.assertIs(kept, p1b)
        self.assertTrue(any('did not reduce' in line or 'Max covers' in line for line in logs.output))


    def test_pass_1b_is_told_of_a_posture_nobody_changed(self):
        p1a = {'panels': [panel(actor('Ann', 'near-spot', placement=at('near-spot', posture)), index=i)
                          for i, posture in enumerate(('standing', 'seated'), 1)]}
        p1b = {'panels': [{'panel_index': i, 'placements': [{'character': 'Ann', **p['state']['actors'][0]['placement']}]}
                          for i, p in enumerate(p1a['panels'], 1)]}
        issues = _position_issues(p1a, p1b, {'scene_local_id': 1}, REFS, '9:16')
        self.assertTrue(any('was standing and starts this panel seated' in i.message for i in issues), issues)

    def test_someone_no_camera_frames_outweighs_other_issues_and_is_retried_twice(self):
        """Sevens.07 S2P4, S5P8, S6P3: must_show people left out of frame after the one retry."""
        found = {'bad': ['is in must_show but no camera on X frames them'], 'worse': ['a', 'b', 'is the focus but no camera on X'],
                 'framed': ['a', 'b', 'c']}
        replies = iter(({'id': 'worse', 'panels': []}, {'id': 'framed', 'panels': []}))
        bad = {'id': 'bad', 'panels': []}
        with mock.patch('lib.studio.screenwriter.enforce._position_issues',
                        side_effect=lambda p1a, r, *_: [Issue(1, 1, 'Ann', m) for m in found[r['id']]]), \
                self.assertLogs('lib.studio.screenwriter.enforce', 'WARNING'):
            kept = _enforce_positions({'panels': []}, bad, lambda _: next(replies), {'scene_local_id': 1}, REFS, '9:16')
        self.assertEqual(kept['id'], 'framed')


VIEWS = {**REFS, 'Hall-View-To-Entrance': {'name': 'Hall-View-To-Entrance', 'type': 'Room'}}


def flags(p):
    return {a['name']: a['in_frame'] for a in p['state']['actors']}


class IntentTests(unittest.TestCase):
    def test_in_frame_follows_the_camera_not_the_authored_flag(self):
        """Lincor S1P3/S2P2: Meta authored out of frame, in the camera's view, was erased."""
        p = panel(actor('Ann', 'far-spot'), actor('Max', 'far-spot', in_frame=False,
                                                    placement={**at('far-spot'), 'relation': 'left-of', 'distance_m': 0.5}),
                  scale='MS', **{'camera_position': 'near entrance-door'})
        p['state']['must_show'] = []
        annotate([{'scene_id': 1, 'panels': [p]}], REFS.get, '16:9')
        self.assertEqual(flags(p), {'Ann': True, 'Max': True})
        self.assertEqual(p['references'], ['Ann', 'Max'])

    def test_a_person_the_camera_misses_goes_out_and_loses_their_ref(self):
        """Max 2 m from Ann: beyond arm's reach an ECU of her does not widen to a room (room_blocking._REACH_M)."""
        p = panel(actor('Ann', 'far-spot'), actor('Max', 'near-spot'), scale='ECU', references=['Max'])
        p['state']['must_show'] = ['Max']
        stats = annotate([{'scene_id': 1, 'panels': [p]}], REFS.get)
        self.assertEqual(flags(p), {'Ann': True, 'Max': False})
        self.assertEqual(p['references'], ['Ann'])
        self.assertEqual(p['drama_requirements']['shot_scale'], 'ECU')
        self.assertIn('is in must_show but no camera', ' '.join(c[3] for c in stats['conflicts']))

    def test_the_camera_is_built_on_the_intent_alone(self):
        """A medium shot groups only its focus and must_show, never whoever in_frame says."""
        pair = [actor('Ann', 'far-spot'),
                actor('Max', 'far-spot', placement={**at('far-spot'), 'relation': 'right-of', 'distance_m': 1})]
        alone, group = panel(*copy.deepcopy(pair), scale='MS'), panel(*copy.deepcopy(pair), scale='MS')
        alone['state']['must_show'], group['state']['must_show'] = [], ['Max']
        self.assertNotEqual(panel_blocking(alone, None, REFS.get).camera, panel_blocking(group, None, REFS.get).camera)

    def test_must_hide_turns_the_camera_away(self):
        p = panel(actor('Ann', 'far-spot'), actor('Max', 'corner-spot'), scale='WS')
        p['state'].update(must_show=[], must_hide=['Max'])
        self.assertIn('Max', panel_blocking(p, None, REFS.get).hidden)  # the entrance view shows him
        b = panel_blocking(p, None, VIEWS.get)
        self.assertEqual(b.suffix, 'View-To-Entrance')
        self.assertIn('whom the story keeps unseen', b.turned)
        self.assertNotIn('Max', b.framed)
        self.assertIn('Ann', b.framed)

    def test_must_hide_with_no_view_to_turn_to_is_a_conflict_and_never_drawn(self):
        p = panel(actor('Ann', 'far-spot'), actor('Max', 'corner-spot'), scale='WS')
        p['state'].update(must_show=[], must_hide=['Max'])
        b = panel_blocking(p, None, REFS.get)
        self.assertIn('Max', b.hidden)
        self.assertEqual([(who, msg.split(' but')[0]) for who, msg in conflicts(p, b)], [('Max', 'is in must_hide')])

    def test_old_metadata_keeps_its_story_framing_across_runs(self):
        """No must_show: the authored flags are the intent, written once, so a re-run frames the same."""
        p = panel(actor('Ann', 'far-spot'), actor('Max', 'near-spot', in_frame=False, out_of_shot=True), scale='ECU')
        annotate([{'scene_id': 1, 'panels': [p]}], REFS.get)
        self.assertEqual(p['state']['must_show'], ['Ann', 'Max'])  # out_of_shot restored Max's authored flag
        first = copy.deepcopy(p)
        annotate([{'scene_id': 1, 'panels': [p]}], REFS.get)
        self.assertEqual(p, first)

    def test_panels_without_blocking_keep_the_authored_flag(self):
        car = panel(actor('Ann', 'far-spot', in_frame=False), focus='Ann')
        car['location_references'] = ['Taxi-Interior-From-Entrance']
        annotate([{'scene_id': 1, 'panels': [car]}], REFS.get)
        self.assertEqual(flags(car), {'Ann': False})
        self.assertNotIn('must_show', car['state'])

    def test_must_show_and_must_hide_take_ref_names(self):
        refs = {'Ann': {'name': 'Ann', 'aliases': ['Анна']}}
        p1a = {'panels': [{'panel_index': 1, 'state': {'actors': [], 'props': [], 'must_show': ['Ann'],
                                                        'must_hide': ['Nobody']}}]}
        canonical_refs(p1a, refs)
        self.assertEqual(p1a['panels'][0]['state']['must_hide'], ['Nobody'])
        self.assertEqual(p1a['panels'][0]['state']['must_show'], ['Ann'])


class GeometryFreePass2Tests(unittest.TestCase):
    def test_annotate_writes_the_camera_header_from_the_computed_camera(self):
        p = panel(actor('Ann', 'far-spot'), scale='MS',
                  visual_start='Ann: standing, gaze:entrance-door, hands at her sides\nBG: far wall',
                  visual_end='[MS] [85]mm [low-angle] cam@near banquet-table\nAnn: standing, arms crossed')
        p['drama_requirements']['camera_angle'] = 'Low-angle'
        annotate([{'scene_id': 1, 'panels': [p]}], REFS.get)
        header = p['visual_start'].splitlines()[0]
        self.assertRegex(header, r'^MS \d+mm low-angle cam@[a-z-]+$')
        self.assertEqual(p['visual_end'].splitlines(), [header, 'Ann: standing, arms crossed'])  # Pass 2's replaced
        first = copy.deepcopy(p)
        annotate([{'scene_id': 1, 'panels': [p]}], REFS.get)
        self.assertEqual(p, first)

    def test_with_header_keeps_text_without_one(self):
        self.assertEqual(with_header('Ann: standing', 'CU 50mm eye-level cam@door'), 'CU 50mm eye-level cam@door\nAnn: standing')

    def test_pass_2_is_told_to_write_no_geometry_on_blocked_panels(self):
        p1 = {'panels': [panel(actor('Ann', 'far-spot'))]}
        p1a = {'panels': [{'panel_index': 1, 'state': p1['panels'][0]['state']}]}
        text = _pass2_blocking_block({'location': ROOM}, p1, p1a, None, REFS, {})
        self.assertIn('P1: GEOMETRY-FREE', text)
        self.assertIn('no frame-left/center/right', text)
        self.assertNotIn('vehicle_shot', text)

    def test_lint_flags_geometry_only_on_blocked_panels(self):
        p2 = {'panels': [{'panel_index': 1, 'visual_start': 'Ann: frame-left MG, standing, 2.5 m from the lens\n'
                                                           'PROP: Gun, a 9mm pistol in her right hand'}]}
        blocked = [i.message for i in visual_issues(p2, None, 1, {1: ('Ann', set())})]
        self.assertEqual(len(blocked), 1)
        self.assertIn("['2.5 m from the lens', 'frame-left']", blocked[0])  # the calibre is no lens
        self.assertEqual(visual_issues(p2, None, 1), [])

    def test_lint_takes_no_micro_motion_for_a_lens(self):
        # Doppelganger S3P4: 'lips part 2 mm' failed Pass 2 as a lens; millimetres are a lens beside a lens word or a
        # shot size only
        moves = {'panels': [{'panel_index': 1, 'visual_end': 'Dima: lips part 2 mm, head turns 10 mm left, jaw 15mm'}]}
        self.assertEqual(visual_issues(moves, None, 1, {1: ('Dima', set())}), [])
        for lens in ('an 8mm fisheye', 'a 35 mm lens', '85mm prime', 'MCU 50mm eye-level', '[MS] [85mm] low-angle'):
            p2 = {'panels': [{'panel_index': 1, 'visual_end': f'Dima: seen through {lens}'}]}
            self.assertEqual(len(visual_issues(p2, None, 1, {1: ('Dima', set())})), 1, lens)

    def test_lint_takes_the_blocks_framing_over_pass_1a(self):
        """Pass 1A put Max out of frame; the block draws him, so his ACTOR line is right."""
        p1a = {'panels': [{'panel_index': 1, 'state': {'actors': [{'name': 'Max', 'in_frame': False}]}}]}
        p2 = {'panels': [{'panel_index': 1, 'visual_start': 'Ann: standing\nMax: seated, gaze:Ann'}]}
        self.assertEqual(visual_issues(p2, p1a, 1, {1: ('Ann', set())}), [])
        self.assertTrue(visual_issues(p2, p1a, 1))  # unblocked: Pass 1A's flag stands

    def test_a_placed_actor_faces_where_the_blocking_turned_them(self):
        a = {'pose': 'standing', 'chest_direction': 'toward the door', 'frame_facing': 'in profile, facing frame-left'}
        self.assertIn('body facing toward the door', actor_line(a, 'Ann'))
        self.assertNotIn('body facing', actor_line({**a, 'pos': {'x_m': 1}}, 'Ann'))
