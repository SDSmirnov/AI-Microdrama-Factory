"""Unit C: props[].state schema field + explicit door/prop motion parsers."""
import unittest
from pathlib import Path

from lib.core import schemas, utils
from lib.studio.geometry.blocking.panel_props import (
    door_states, parse_door_state, parse_prop_motion, prop_conflicts, resting_props,
)

DOOR_OPEN = {'id': 'inner-double-doors', 'label': 'Inner Double Doors', 'opens': 'double-inward',
             'leaf_state': 'open'}
DOOR_CLOSED = {'id': 'inner-double-doors', 'label': 'Inner Double Doors', 'opens': 'double-inward',
               'leaf_state': 'closed'}
ANCHORS = {'room_m': [10, 10], 'objects': [], 'zones': [{'id': 'floor-zone', 'x': 0.5, 'y': 0.5}]}


class SchemaTests(unittest.TestCase):
    def test_props_state_is_a_short_enum_field(self):
        prop = schemas.PANEL_STATE_SCHEMA['properties']['props']['items']
        self.assertEqual(prop['properties']['state']['enum'],
                         ['resting', 'moving', 'held', 'worn', 'open', 'closed', ''])
        self.assertIn('state', prop['required'])

    def test_pass1a_prompt_explains_each_state_value(self):
        text = Path('lib/prompting/vertical_9_16_generic/pass1a_state.md').read_text(encoding='utf-8')
        for value in ('resting', 'moving', 'held', 'worn', 'open', 'closed'):
            self.assertIn(value, text)


class NameTokenTests(unittest.TestCase):
    def test_name_token_normalizes_case_spaces_and_punctuation(self):
        self.assertEqual(utils.normalize_name_token('Double-Doors'), 'double-doors')
        self.assertEqual(utils.normalize_name_token("  Janet's  table! "), 'janet-s-table')
        self.assertEqual(utils.normalize_name_token(None), '')


class DoorParserTests(unittest.TestCase):
    def test_single_cue_wins(self):
        self.assertEqual(parse_door_state('sealed flush across the opening'), 'closed')
        self.assertEqual(parse_door_state('both leaves swung open into the hall'), 'open')

    def test_conflict_or_absence_is_none(self):
        for text in ('was open, now slammed shut', 'the bare doorway', '', 'closed and open'):
            with self.subTest(text=text):
                self.assertIsNone(parse_door_state(text))


class DoorStatesTests(unittest.TestCase):
    def setUp(self):
        self.anchors = {'room_m': [10, 10], 'objects': [DOOR_OPEN], 'zones': []}

    def test_state_field_overrides_text(self):
        panel = {'state': {'props': [{'name': 'Double-Doors', 'position': 'both leaves swung open',
                                      'state': 'closed'}]}}
        self.assertEqual(door_states(panel, self.anchors), {'inner-double-doors': 'closed'})
        panel['state']['props'][0].update(position='sealed shut', state='open')
        self.assertEqual(door_states(panel, self.anchors), {})

    def test_state_field_counts_even_when_the_text_says_nothing(self):
        anchors = {'room_m': [10, 10], 'objects': [DOOR_CLOSED], 'zones': []}
        panel = {'state': {'props': [{'name': 'Inner Double Doors', 'position': 'in the wall',
                                      'state': 'open'}]}}
        self.assertEqual(door_states(panel, anchors), {'inner-double-doors': 'open'})

    def test_empty_state_falls_back_to_position_text(self):
        panel = {'state': {'props': [{'name': 'Double-Doors', 'position': 'sealed flush across the [inner-double-doors]',
                                      'state': ''}]}}
        self.assertEqual(door_states(panel, self.anchors), {'inner-double-doors': 'closed'})

    def test_state_field_does_not_override_with_a_non_door_state(self):
        panel = {'state': {'props': [{'name': 'Double-Doors', 'position': 'sealed flush across the opening',
                                      'state': 'resting'}]}}
        self.assertEqual(door_states(panel, self.anchors), {'inner-double-doors': 'closed'})


class PropMotionParserTests(unittest.TestCase):
    def test_resting_cues_come_from_position_or_parallel_action(self):
        self.assertEqual(parse_prop_motion('lying on [floor-zone]'), 'resting')
        self.assertEqual(parse_prop_motion('at [floor-zone]', parallel_action='parked stationary on the apron'),
                         'resting')

    def test_movement_wins_over_resting(self):
        self.assertEqual(parse_prop_motion('lying on [floor-zone]', prop_change='rolls to the edge'), 'moving')
        self.assertEqual(parse_prop_motion('rolling across [floor-zone]', parallel_action='parked'), 'moving')

    def test_anchor_ids_are_not_verb_cues(self):
        self.assertEqual(parse_prop_motion('at [fallen-green-dress-zone]'), 'unknown')
        self.assertEqual(parse_prop_motion('at [moving-van-zone]', prop_change='unchanged'), 'unknown')

    def test_absence_is_unknown(self):
        self.assertEqual(parse_prop_motion(''), 'unknown')
        self.assertEqual(parse_prop_motion('on the table'), 'unknown')


class PropConflictTests(unittest.TestCase):
    def test_door_text_with_both_cues_is_reported_as_conflict(self):
        panel = {'state': {'actors': [], 'props': [
            {'name': 'Double-Doors', 'position': 'the leaves are closed and open', 'state': ''}]}}
        self.assertEqual(prop_conflicts(panel, ANCHORS),
                         [('Double-Doors', 'door position says both open and closed')])

    def test_door_state_field_disagreeing_with_text_is_reported(self):
        panel = {'state': {'actors': [], 'props': [
            {'name': 'Double-Doors', 'position': 'sealed shut', 'state': 'open'}]}}
        self.assertEqual(prop_conflicts(panel, ANCHORS),
                         [('Double-Doors', 'door state is open but its position says closed')])

    def test_resting_and_moving_cues_without_a_state_field_are_reported(self):
        panel = {'state': {'actors': [], 'props': [
            {'name': 'Coin', 'position': 'lying at [floor-zone], rolling away', 'state': ''}]}}
        self.assertEqual(prop_conflicts(panel, ANCHORS),
                         [('Coin', 'prop is described as both resting and moving')])

    def test_a_prop_with_a_resting_state_field_and_motion_cue_is_reported(self):
        panel = {'state': {'actors': [], 'props': [
            {'name': 'Coin', 'position': 'rolling away', 'state': 'resting'}]}}
        self.assertEqual(prop_conflicts(panel, ANCHORS),
                         [('Coin', 'prop state is resting but its position says moving')])

    def test_anchor_ids_are_not_motion_cues_in_conflict_checking(self):
        anchors = {'room_m': [10, 10], 'objects': [], 'zones': [{'id': 'moving-van-zone', 'x': 0.5, 'y': 0.5}]}
        panel = {'state': {'actors': [], 'props': [
            {'name': 'Coin', 'position': 'at [moving-van-zone], parked', 'state': ''}]}}
        self.assertEqual(prop_conflicts(panel, anchors), [])


class CarriedPropTests(unittest.TestCase):
    """The person lies or stands on the ground, not the thing on them (Prize-v2 S6P4, S6P11; Prize S8P13, S8P16)."""

    def conflicts(self, position, state):
        return prop_conflicts({'state': {'actors': [], 'props': [{'name': 'Radio', 'position': position, 'state': state}]}}, ANCHORS)

    def test_a_carried_thing_whose_carrier_is_on_the_ground_is_no_contradiction(self):
        for position, state in (("worn in Raeder's right front pocket on [floor-zone]", 'worn'),
                                ("worn in Raeder's pocket as he lies on [floor-zone]", 'worn'),
                                ("held lowered at Thompson's side on [floor-zone]", 'held'),
                                ("resting in Doctors' hand at [floor-zone]", 'held')):
            self.assertEqual(self.conflicts(position, state), [], position)

    def test_a_held_thing_that_lies_on_the_floor_is_one(self):
        self.assertEqual(self.conflicts('lying on [floor-zone]', 'held'),
                         [('Radio', 'prop state is held but its position says resting')])


class RestingPropStateTests(unittest.TestCase):
    def test_state_resting_wins_over_text_without_a_resting_verb(self):
        state = {'props': [{'name': 'Coin', 'position': 'at [floor-zone]', 'state': 'resting'}]}
        self.assertEqual(resting_props(state, ANCHORS), (('Coin', 'floor-zone'),))

    def test_state_moving_held_or_worn_excludes_a_textual_resting_cue(self):
        for value in ('moving', 'held', 'worn', 'open', 'closed'):
            with self.subTest(state=value):
                state = {'props': [{'name': 'Dress', 'position': 'lying on [floor-zone]', 'state': value}]}
                self.assertEqual(resting_props(state, ANCHORS), ())

    def test_state_resting_wins_over_textual_movement_or_holder(self):
        state = {'actors': [{'name': 'Eve'}], 'props': [
            {'name': 'Coin', 'position': 'held in Eve\'s left hand, rolling at [floor-zone]', 'state': 'resting'}]}
        self.assertEqual(resting_props(state, ANCHORS), (('Coin', 'floor-zone'),))

    def test_empty_state_keeps_the_text_fallback(self):
        state = {'props': [{'name': 'Dress', 'position': 'lying on [floor-zone]', 'state': ''}]}
        self.assertEqual(resting_props(state, ANCHORS), (('Dress', 'floor-zone'),))


