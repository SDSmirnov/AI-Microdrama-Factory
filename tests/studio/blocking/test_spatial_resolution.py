"""Multi-pass spatial resolution: dependency-ordered actor claims, across-table rules,
carried chains, prop disposition claims and conflicts surfaced through the existing paths."""
import math
import threading
import unittest
from unittest import mock


from lib.studio.geometry.positions.spatial_claims import SpatialClaim, extract_claims, ungrounded
from lib.studio.geometry.positions.positions import resolve, spatial_conflicts
from lib.studio.geometry.blocking.panel_props import PropClaim, prop_claim, prop_claims, prop_conflicts, resting_props
from lib.studio.geometry.blocking.panel_checks import conflicts
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from lib.studio.geometry.blocking.room_model import subject

ROOM = 'Room-View-From-Entrance'
ANCHORS = {'room_m': [12, 15], 'room_height_m': 4, 'objects': [
    {'id': 'threshold', 'label': 'Threshold', 'x': 0.5, 'y': 0.08, 'width_x': 0.2, 'depth_y': 0.05},
    {'id': 'dining-table', 'label': 'Dining Table', 'x': 0.5, 'y': 0.5, 'width_x': 0.25, 'depth_y': 0.1,
     'height_m': 0.75, 'facing_degrees_y': 0},
    {'id': 'reading-chair', 'label': 'Reading Chair', 'x': 0.2, 'y': 0.4, 'width_x': 0.08, 'depth_y': 0.08,
     'height_m': 0.8, 'facing_degrees_y': 90},
    {'id': 'far-door', 'label': 'Door', 'x': 0.5, 'y': 0.0, 'z': 0.3, 'width_x': 0.1, 'depth_y': 0.02,
     'height_m': 3, 'opens': 'single-inward', 'leaf_state': 'closed'}],
    'zones': [{'id': 'floor-zone', 'label': 'Floor Zone', 'x': 0.5, 'y': 0.3},
              {'id': 'window-zone', 'label': 'Window Zone', 'x': 0.9, 'y': 0.5}]}
REFS = {ROOM: {'name': ROOM, 'type': 'Room', 'anchor_points': ANCHORS}}


def actor(name, anchor='', relation='at', target='', distance=0, position='', pose='', posture='standing',
          in_frame=True, gaze='', **extra):
    a = {'name': name, 'visual_ref': name, 'in_frame': in_frame, 'gaze_target': gaze,
         'vehicle_position': 'none'}
    if anchor or target or relation != 'at' or distance:
        a['placement'] = {'anchor': anchor, 'relation': relation, 'target': target,
                          'distance_m': distance, 'posture': posture}
    if position:
        a['position'] = position
    if pose:
        a['pose'] = pose
    a.update(extra)
    return a


def panel(*actors, ref=ROOM, scale='MS', **extra):
    return {'panel_index': 1, 'scale': scale, 'location_references': [ref],
            'state': {'actors': list(actors), 'props': []}, **extra}


def text_actor(name, position, **extra):
    return {'name': name, 'visual_ref': name, 'in_frame': True, 'vehicle_position': 'none',
            'position': position, **extra}


class ClaimExtractionTests(unittest.TestCase):
    def test_actor_claims_record_normalized_spatial_fields(self):
        claim = resolve_claim(actor('Ann', 'floor-zone', relation='left-of', distance=0.8,
                                    position='standing at [floor-zone] left of the door'))
        self.assertIsInstance(claim, SpatialClaim)
        self.assertEqual((claim.subject, claim.source), ('Ann', 'placement'))
        self.assertEqual({k: claim.placement[k] for k in ('anchor', 'relation', 'distance_m')},
                         {'anchor': 'floor-zone', 'relation': 'left-of', 'distance_m': 0.8})


def resolve_claim(actor_record):
    """The normalized claim extraction pass for one actor (no coordinates yet)."""
    claims, _ = extract_claims(panel(actor_record), ANCHORS)
    return claims[0] if claims else None


class DependencyOrderTests(unittest.TestCase):
    def test_relative_targets_resolve_in_dependency_order_regardless_of_list_order(self):
        ava = actor('Ava', target='Bea', relation='left-of', distance=0.7)
        bea = actor('Bea', target='Cara', relation='beside', distance=0.8)
        cara = actor('Cara', 'floor-zone')
        poses = resolve(panel(ava, bea, cara), ANCHORS)
        self.assertEqual(set(poses), {'Ava', 'Bea', 'Cara'})
        self.assertLess(math.dist((poses['Bea'].x * 12, poses['Bea'].y * 15),
                                  (poses['Cara'].x * 12, poses['Cara'].y * 15)), 1.5)
        self.assertLess(math.dist((poses['Ava'].x * 12, poses['Ava'].y * 15),
                                  (poses['Bea'].x * 12, poses['Bea'].y * 15)), 1.5)

    def test_mutual_relative_refs_without_an_anchor_stay_unresolved_and_conflict(self):
        ann = actor('Ann', target='Bob', relation='in-front-of', distance=0.5)
        bob = actor('Bob', target='Ann', relation='in-front-of', distance=0.5)
        p = panel(ann, bob)
        self.assertEqual(resolve(p, ANCHORS), {})
        found = spatial_conflicts(p, ANCHORS)
        self.assertEqual({who for who, _ in found}, {'Ann', 'Bob'})
        self.assertEqual(dict(found), {
            'Ann': "placement 'Bob' matches no ROOM ANCHOR id and no actor placed on one",
            'Bob': "placement 'Ann' matches no ROOM ANCHOR id and no actor placed on one"})

    def test_mutual_refs_resolve_when_the_text_anchors_one_side(self):
        ann = actor('Ann', target='Bob', relation='in-front-of', distance=0.5,
                    position='standing at [floor-zone] facing Bob')
        bob = actor('Bob', target='Ann', relation='in-front-of', distance=0.5)
        p = panel(ann, bob)
        poses = resolve(p, ANCHORS)
        self.assertEqual(set(poses), {'Ann', 'Bob'})
        self.assertEqual(spatial_conflicts(p, ANCHORS), [])

    def test_mutual_refs_resolve_when_the_text_names_an_anchor_in_plain_words(self):
        ann = text_actor('Ann', 'standing at the dining table facing Bob')
        bob = text_actor('Bob', 'standing in front of Ann')
        p = panel(ann, bob)
        poses = resolve(p, ANCHORS)
        self.assertEqual(set(poses), {'Ann', 'Bob'})
        self.assertEqual(poses['Ann'].anchor, 'dining-table')
        self.assertEqual(spatial_conflicts(p, ANCHORS), [])

    def test_a_missing_anchor_and_a_missing_target_are_reported_not_guessed(self):
        p = panel(actor('Lost', 'not-in-this-room'),
                  actor('Orphan', target='Nobody', relation='beside', distance=0.5))
        self.assertEqual(resolve(p, ANCHORS), {})
        found = dict(spatial_conflicts(p, ANCHORS))
        self.assertEqual(found['Lost'], "placement 'not-in-this-room' matches no ROOM ANCHOR id and no actor placed on one")
        self.assertEqual(found['Orphan'], "placement 'Nobody' matches no ROOM ANCHOR id and no actor placed on one")

    def test_two_actors_of_one_name_remain_distinct_subjects_and_terminate(self):
        twin = actor('Twin', 'floor-zone')
        relative = actor('Twin', target='Twin', relation='left-of', distance=0.6)
        done = threading.Event()
        result = {}

        def run():
            result['poses'] = resolve(panel(twin, relative), ANCHORS)
            done.set()

        threading.Thread(target=run, daemon=True).start()
        self.assertTrue(done.wait(5))
        self.assertIn('Twin', result['poses'])


    def test_ungrounded_keeps_two_actors_of_one_name_apart(self):
        plans = {0: {'anchor': 'floor-zone'}, 1: {'anchor': 'not-in-this-room'}, 2: {'target': 'Guard'}}
        self.assertEqual(ungrounded(plans, ANCHORS, {0: 'Guard', 1: 'Guard', 2: 'Ann'}), [1])
        self.assertEqual(ungrounded({1: {'anchor': 'nowhere'}, 2: {'target': 'Guard'}}, ANCHORS,
                                    {1: 'Guard', 2: 'Ann'}), [1, 2])


class AcrossTableTests(unittest.TestCase):
    def test_across_the_table_from_someone_at_a_table_resolves_to_opposite_sides(self):
        janet = text_actor('Janet', 'seated at [dining-table]')
        bob = text_actor('Bob', 'seated across the table from Janet')
        p = panel(janet, bob)
        poses = resolve(p, ANCHORS)
        self.assertEqual(set(poses), {'Janet', 'Bob'})
        table = (0.5 * 12, 0.5 * 15)
        j = (poses['Janet'].x * 12, poses['Janet'].y * 15)
        b = (poses['Bob'].x * 12, poses['Bob'].y * 15)
        self.assertLess((j[0] - table[0]) * (b[0] - table[0]) + (j[1] - table[1]) * (b[1] - table[1]), 0)

    def test_across_the_table_without_a_table_anchor_is_unresolved_not_beside(self):
        bob = text_actor('Bob', 'seated at [floor-zone]')
        ann = text_actor('Ann', 'seated across the table from Bob')
        p = panel(bob, ann)
        poses = resolve(p, ANCHORS)
        self.assertNotIn('Ann', poses)
        found = dict(spatial_conflicts(p, ANCHORS))
        self.assertIn('across', found.get('Ann', '').lower())

    def test_across_the_table_falls_back_only_to_a_supported_person_relative_cue(self):
        bob = text_actor('Bob', 'seated at [floor-zone]')
        ann = text_actor('Ann', 'seated across the table, beside Bob')
        p = panel(bob, ann)
        poses = resolve(p, ANCHORS)
        self.assertIn('Ann', poses)
        self.assertEqual(spatial_conflicts(p, ANCHORS), [])

    def test_an_explicit_table_anchor_on_the_actor_satisfies_across_table(self):
        bob = text_actor('Bob', 'standing at [window-zone]')
        ann = text_actor('Ann', 'seated at [dining-table], across the table from Bob')
        p = panel(bob, ann)
        poses = resolve(p, ANCHORS)
        self.assertIn('Ann', poses)
        self.assertEqual(poses['Ann'].anchor, 'dining-table')


class CarriedChainTests(unittest.TestCase):
    def test_a_carried_chain_resolves_carrier_before_carried(self):
        ava = actor('Ava', target='Bea', relation='in-front-of', distance=0.2,
                    pose='cradled in his arms, resting')
        bea = actor('Bea', target='Cara', relation='in-front-of', distance=0.2,
                    pose='cradled in her arms while cradling Ava')
        cara = actor('Cara', 'threshold', pose='standing, cradling Bea')
        p = panel(ava, bea, cara)
        poses = resolve(p, ANCHORS)
        self.assertEqual(set(poses), {'Ava', 'Bea', 'Cara'})
        self.assertEqual(poses['Bea'].carried_by, 'Cara')
        self.assertEqual(poses['Ava'].carried_by, 'Bea')
        self.assertIsNone(poses['Cara'].carried_by)
        # each carried body is in the carrier's arms, within reach
        for carried, carrier in (('Bea', 'Cara'), ('Ava', 'Bea')):
            self.assertLess(math.dist((poses[carried].x * 12, poses[carried].y * 15),
                                      (poses[carrier].x * 12, poses[carrier].y * 15)), 0.5)

    def test_a_carried_actor_with_an_unplaced_carrier_falls_back_to_their_own_placement(self):
        ava = actor('Ava', 'floor-zone', target='Ghost', relation='in-front-of', distance=0.2,
                    pose='cradled in his arms')
        poses = resolve(panel(ava), ANCHORS)
        self.assertIn('Ava', poses)
        self.assertIsNone(poses['Ava'].carried_by)


class ExclusionConflictTests(unittest.TestCase):
    def test_an_offstage_actor_also_placed_is_reported_but_not_drawn_inside(self):
        p = panel(actor('Ann', 'floor-zone', position='outside the room but at [floor-zone]'))
        found = spatial_conflicts(p, ANCHORS)
        self.assertEqual([who for who, _ in found], ['Ann'])
        self.assertIn('offstage', found[0][1].lower())

    def test_a_departed_actor_is_excluded_and_contradiction_is_reported(self):
        p = panel(actor('Ann', 'floor-zone', position='departed, not in scene'))
        self.assertEqual(resolve(p, ANCHORS), {})
        found = spatial_conflicts(p, ANCHORS)
        self.assertEqual([who for who, _ in found], ['Ann'])
        self.assertIn('departed', found[0][1].lower())

    def test_a_normally_off_frame_actor_outside_has_no_conflict(self):
        p = panel(actor('Ann', 'floor-zone', in_frame=False, position='waiting outside the room'))
        self.assertEqual(spatial_conflicts(p, ANCHORS), [])


class PropDispositionTests(unittest.TestCase):
    def test_prop_claim_normalizes_state_holder_wear_and_resting_anchor(self):
        state = {'actors': [{'name': 'Max'}], 'props': [
            {'name': 'Coin', 'position': 'lying at [floor-zone]', 'state': ''},
            {'name': 'Radio', 'position': "in Max's right breast pocket", 'state': 'worn'},
            {'name': 'Staff', 'position': "resting on [dining-table]", 'state': 'resting'}]}
        claims = {c.name: c for c in prop_claims(state, ANCHORS)}
        self.assertIsInstance(claims['Coin'], PropClaim)
        self.assertEqual(prop_claim(state, 'Coin', ANCHORS), claims['Coin'])
        self.assertEqual((claims['Coin'].resting, claims['Coin'].resting_anchor), (True, 'floor-zone'))
        self.assertEqual((claims['Radio'].resting, claims['Radio'].wearer), (False, 'Max'))
        self.assertEqual((claims['Staff'].resting, claims['Staff'].resting_anchor), (True, 'dining-table'))
        self.assertEqual(resting_props(state, ANCHORS), (('Coin', 'floor-zone'), ('Staff', 'dining-table')))

    def test_explicit_prop_state_precedence_matches_rendering(self):
        state = {'actors': [{'name': 'Eve'}], 'props': [
            {'name': 'Coin', 'position': "held in Eve's left hand, rolling at [floor-zone]", 'state': 'resting'},
            {'name': 'Dress', 'position': 'lying on [floor-zone]', 'state': 'held'}]}
        claims = {c.name: c for c in prop_claims(state, ANCHORS)}
        self.assertTrue(claims['Coin'].resting)
        self.assertFalse(claims['Dress'].resting)
        self.assertEqual(resting_props(state, ANCHORS), (('Coin', 'floor-zone'),))
        self.assertEqual(prop_claims(state, ANCHORS), prop_claims({'state': state}, ANCHORS))


class PropFocusTests(unittest.TestCase):
    def test_a_focus_target_that_names_a_prop_in_a_phrase_frames_its_holder(self):
        p = panel(actor('Eve', 'floor-zone'), actor('Max', 'window-zone'), scale='CU')
        p['drama_requirements'] = {'shot_scale': 'CU', 'focus_priority': {
            'primary_target': 'the screen on the Phone', 'secondary_target': ''}}
        p['state']['props'] = [{'name': 'Phone', 'position': "in Max's right hand"}]
        b = panel_blocking(p, None, REFS.get)
        self.assertEqual(subject(p, b), 'Max')


class PropConflictTests(unittest.TestCase):
    def test_contradictory_door_state_and_text_is_a_prop_conflict(self):
        p = panel()
        p['state']['props'] = [{'name': 'Far-Door', 'position': 'sealed shut', 'state': 'open'}]
        found = prop_conflicts(p, ANCHORS)
        self.assertEqual([who for who, _ in found], ['Far-Door'])
        self.assertIn('door', found[0][1].lower())

    def test_resting_and_moving_or_held_cues_conflict(self):
        p = panel()
        p['state']['props'] = [
            {'name': 'Ball', 'position': 'rolling across [floor-zone]', 'state': 'resting'},
            {'name': 'Coin', 'position': "held in Eve's left hand, lying at [floor-zone]", 'state': 'resting'}]
        found = {who: msg for who, msg in prop_conflicts(p, ANCHORS)}
        self.assertIn('moving', found['Ball'].lower())
        self.assertIn('held', found['Coin'].lower())

    def test_a_prop_beside_a_hand_is_not_in_it(self):
        """Sevens.07 S6P11: 'beside Stanton-Frelaine's limp right hand' put the dropped revolver back in it."""
        p = panel(actor('Max', 'floor-zone'))
        for position, holder in (("resting flat on [floor-zone] beside Max's limp right hand", None),
                                 ("resting on [floor-zone], 10cm from the Max's hands", None),
                                 ("hanging from Max's left hand", 'Max'), ("resting in Max's right hand", 'Max'),
                                 ("beside Stranger's limp hand", None), ("in Stranger's limp hand", 'Stranger')):
            p['state']['props'] = [{'name': 'Gun', 'position': position, 'state': 'held' if holder else 'resting'}]
            self.assertEqual(prop_claim(p, 'Gun', ANCHORS).holder, holder, position)
            self.assertEqual(prop_conflicts(p, ANCHORS), [], position)

    def test_a_held_prop_may_touch_furniture_or_be_picked_up(self):
        for position, change in (("in Max's right hand on [floor-zone]", ''), ("resting on Max's right shoulder", ''),
                                 ('lying on [floor-zone]', "picked up into Max's right hand")):
            p = panel(actor('Max', 'floor-zone'))
            p['state']['props'] = [{'name': 'Lighter', 'position': position, 'prop_change': change}]
            self.assertEqual(prop_conflicts(p, ANCHORS), [], position)

    def test_a_screen_prop_holder_missing_or_out_of_frame_is_a_prop_conflict(self):
        p = panel(actor('Max', 'floor-zone', in_frame=False))
        p['state']['props'] = [{'name': 'Phone', 'position': "in Max's right hand"}]
        p['drama_requirements'] = {'shot_scale': 'CU', 'focus_priority': {
            'primary_target': "the message on Max's phone", 'secondary_target': ''}}
        found = dict(prop_conflicts(p, ANCHORS))
        self.assertIn('Phone', found)
        self.assertIn('not in frame', found['Phone'])
        p['state']['props'][0]['position'] = "in Ghost's right hand"
        found = dict(prop_conflicts(p, ANCHORS))
        self.assertIn('not in the panel', found['Phone'])

    def test_prop_conflicts_surface_through_the_existing_conflicts_path(self):
        p = panel(actor('Max', 'floor-zone'))
        p['state']['props'] = [{'name': 'Far-Door', 'position': 'sealed shut', 'state': 'open'}]
        b = panel_blocking(p, None, REFS.get)
        self.assertTrue(any(who == 'Far-Door' and 'door' in msg.lower() for who, msg in conflicts(p, b)))

    def test_conflicts_report_the_blockings_own_resolution_without_resolving_again(self):
        p = panel(actor('Max', 'floor-zone'), actor('Lost', 'not-in-this-room'))
        b = panel_blocking(p, None, REFS.get)
        with mock.patch('lib.studio.geometry.positions.positions._resolve_core', side_effect=AssertionError('resolved twice')):
            found = conflicts(p, b)
        self.assertIn(('Lost', "placement 'not-in-this-room' matches no ROOM ANCHOR id and no actor placed on one"),
                      found)


class StatedGapTests(unittest.TestCase):
    """Sevens.07 S5: '0.6 m from Janet' on a couch whose two ends they were placed at, 1.3 m apart."""

    def _conflicts(self, gap, **bob):
        panel = {'panel_index': 1, 'state': {'actors': [
            actor('Ann', 'reading-chair'), actor('Bob', position=f'{gap} m from Ann, by the table', **bob)]}}
        return [m for _, m in spatial_conflicts(panel, ANCHORS) if 'apart' in m]

    def test_a_stated_distance_the_placements_break_is_a_conflict(self):
        [message] = self._conflicts(0.6, anchor='floor-zone')
        self.assertIn('position says 0.6 m from Ann', message)

    def test_a_partner_placed_by_the_other_agrees(self):
        self.assertEqual(self._conflicts(0.6, target='Ann', relation='beside', distance=0.6), [])
