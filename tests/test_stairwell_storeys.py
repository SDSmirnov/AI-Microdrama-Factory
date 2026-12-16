"""Storeys of a stairwell: the hero goes from the roof down to the basement through one storey drawn once."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.core.prompts import STOREYS
from lib.core.schemas import PANEL_STATE_SCHEMA
from lib.studio import ledger
from lib.studio.room_blocking import blocking_block, panel_blocking, storey_line

T = json.loads((Path(__file__).parent.parent / 'lib/studio/vehicle_templates/stairwell.json').read_text(encoding='utf-8'))
VIEWS = ('View-From-Entrance', 'View-To-Entrance', 'View-From-Left-Wall', 'View-Center-To-Far')


def refs(template='stairwell'):
    out = {f'Stairs-{v}': {'name': f'Stairs-{v}', 'type': 'Room'} for v in VIEWS}
    out['Stairs-View-From-Entrance'].update(anchor_points=T['anchor_points'], template=template)
    return out


def panel(index, storey, anchor, action=''):
    return {'panel_index': index, 'scale': 'WS', 'location_references': ['Stairs-View-From-Entrance'],
            'motion_action': action, 'drama_requirements': {'shot_scale': 'WS', 'focus_priority': {'primary_target': 'Frelain'}},
            'state': {'place': 'Stairs', 'storey': storey, 'actors': [
                {'name': 'Frelain', 'in_frame': True, 'visual_ref': 'Frelain', 'position': f'at [{anchor}]',
                 'placement': {'anchor': anchor, 'relation': 'on', 'target': '', 'distance_m': 0,
                               'posture': 'standing'}}]}}


class StoreyTests(unittest.TestCase):
    def test_every_panel_state_names_its_storey(self):
        self.assertIn('storey', PANEL_STATE_SCHEMA['required'])
        self.assertEqual(PANEL_STATE_SCHEMA['properties']['storey']['type'], ['integer', 'null'])

    def test_the_blocking_says_which_storey_in_a_stairwell_only(self):
        self.assertEqual(storey_line(5), "Storey: floor 5 of the stairwell, its flights the same as every storey's; the "
                                         "plate beside the storey door reads 5.")
        self.assertIn('a basement: no plate', storey_line(0))
        b = panel_blocking(panel(1, 4, 'half-landing'), {'location': 'Stairs'}, refs().get)
        self.assertEqual(b.storey, storey_line(4))
        self.assertIn(storey_line(4), blocking_block(b))
        self.assertEqual(panel_blocking(panel(1, None, 'half-landing'), {'location': 'Stairs'}, refs().get).storey, '')
        hall = panel_blocking(panel(1, 4, 'half-landing'), {'location': 'Stairs'}, refs(template='').get)
        self.assertEqual(hall.storey, '')  # a storey means nothing outside a stairwell

    def test_a_change_of_storey_is_a_walk_down_the_flights(self):
        scene = {'scene_id': 3, 'location': 'Stairs'}
        still = [panel(1, 5, 'floor-landing'), panel(2, 4, 'floor-landing', 'Frelain looks at the door.')]
        [issue] = ledger.panel_issues(still, scene)
        self.assertEqual(issue.message, 'goes from storey 5 to 4 with no move in motion_action')
        for action in ('Frelain descends the stairs.', 'Frelain goes down two flights.', 'Frelain runs down.'):
            walked = [panel(1, 5, 'floor-landing'), panel(2, 4, 'floor-landing', action)]
            self.assertEqual(ledger.panel_issues(walked, scene), [], action)
        self.assertEqual(ledger.panel_issues([panel(1, None, 'floor-landing'), panel(2, None, 'floor-landing')], scene), [])

    def test_pass_1a_is_told_the_storeys_only_for_a_stairwell(self):
        from unittest import mock
        from lib.studio.screenwriter import passes
        for template, told in (('stairwell', True), ('', False)):
            llm = mock.Mock()
            llm.make_json.return_value = None
            passes._pass1a_state({'location': 'Stairs', 'panel_count': 2}, {'panels': []}, {}, {}, llm,
                                 refs(template), {})
            self.assertEqual(STOREYS in llm.make_json.call_args[0][0], told, template)


if __name__ == '__main__':
    unittest.main()
