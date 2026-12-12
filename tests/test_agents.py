"""Who acts (prompts.AGENTS): CRAB's combat robots were typed Object, so Pass 1A listed the crabs crawling ashore as
props and their panels had nobody to block, sketch or aim at (S01E01 S3P2-P9)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.core.prompts import AGENTS, _substitute, resolve_style_file
from lib.studio import archivist
from lib.studio.panel_lint import agent_prop_issues
from tests.test_critical_tagging import STYLES


def p1a(*props):
    return {'panels': [{'panel_index': i, 'state': {'actors': [], 'props': [prop]}} for i, prop in enumerate(props, 1)]}


def crab(position, change=''):
    return {'name': 'Krab-Terrakotovyy', 'position': position, 'prop_change': change}


class AgentPropTests(unittest.TestCase):

    def test_crabs_that_crawl_advance_and_turn_their_optics_are_actors_once_per_prop(self):
        [issue] = agent_prop_issues(p1a(
            crab('at [surf-break-line], emerging from [open-ocean]', 'crawls out of the churning foam'),
            crab('at [dark-sand-foreground]', 'advances 2 meters forward while dual optical lenses turn 30 degrees')), 3)
        self.assertEqual((1, 'Krab-Terrakotovyy'), (issue.panel_index, issue.character))
        self.assertIn('make it an actor in state.actors', issue.message)
        self.assertIn(AGENTS, issue.message)
        [issue] = agent_prop_issues(p1a(crab('at [dune]', 'dual optical lenses slowly turn to the left')), 3)
        self.assertIn('lenses slowly turn', issue.message)

    def test_things_moved_by_physics_or_by_someone_and_vehicles_stay_props(self):
        for prop in (crab('under the blade of [Buldozer]', 'shattered and slagged, carapace cracked open'),
                     {'name': 'Smoke', 'position': 'at [vent]', 'prop_change': 'rises and drifts inland'},
                     {'name': 'Crate', 'position': 'at [dock]', 'prop_change': 'dragged by Hu, it crawls over gravel'},
                     {'name': 'Ball', 'position': 'at [lawn]', 'prop_change': 'rolls toward the fence'}):
            self.assertEqual([], agent_prop_issues(p1a(prop), 1), prop['name'])
        tank = {'name': 'Tank', 'position': 'at [road]', 'prop_change': 'advances toward the gate'}
        self.assertEqual([], agent_prop_issues(p1a(tank), 1, lambda n: n == 'Tank'))


class RuleTests(unittest.TestCase):

    def test_the_bible_and_every_style_pass1a_carry_the_rule(self):
        self.assertIn(f'10. type: {AGENTS}', archivist._RULES)
        for style in STYLES:
            self.assertIn(AGENTS, _substitute(resolve_style_file(style, 'pass1a_state')), style)


if __name__ == '__main__':
    unittest.main()
