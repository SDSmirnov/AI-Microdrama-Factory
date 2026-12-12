"""An actor who acts in the clip is in its start frame or its end frame. Oldie 11.4: Bob shoulders aside a Frenki
neither frame holds; 'Frank and Bob in the operators' room, the door opens and Joshua enters' must still pass."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.studio.panel_lint import motion_issues, unseen_actor_issues


def _names(motion: str, end: str = '', away=frozenset({'Frenki'})) -> list[str]:
    return [i.character for i in unseen_actor_issues(set(away), motion, {'visual_end': end}, 11, 4)]


class UnseenActorTests(unittest.TestCase):
    def test_an_off_frame_actor_who_acts_is_an_issue(self):
        self.assertEqual(_names('Bob crosses the floor and shoulders Frenki aside; Frenki staggers.'), ['Frenki'])

    def test_one_in_the_end_frame_passes(self):
        self.assertEqual(_names('Frenki staggers back to the door.', end='Frenki: standing by the door, off balance'),
                         [])

    def test_one_the_motion_brings_in_passes(self):
        self.assertEqual(_names('The door opens and Joshua enters through it, crossing to the console.',
                                away={'Joshua'}), [])

    def test_a_look_toward_an_off_frame_actor_passes(self):
        self.assertEqual(_names('Bob turns his head toward Frenki and swallows.'), [])

    def test_an_off_frame_note_passes(self):
        self.assertEqual(_names('Bob grips the lever. Frenki is off-frame.'), [])

    def test_motion_issues_reads_the_end_frame_from_pass_2(self):
        p1a = {'panels': [{'panel_index': 4, 'state': {'actors': [{'name': 'Bob', 'in_frame': True},
                                                                  {'name': 'Frenki', 'in_frame': False}]}}]}
        p3 = {'panels': [{'panel_index': 4, 'motion_prompt': 'Frenki staggers back.'}]}
        flagged = [i for i in motion_issues(p3, 11, p1a=p1a) if i.character == 'Frenki']
        self.assertEqual(len(flagged), 1)
        p2 = {'panels': [{'panel_index': 4, 'visual_end': 'Frenki: off balance by the door'}]}
        self.assertEqual([i for i in motion_issues(p3, 11, p1a=p1a, p2=p2) if i.character == 'Frenki'], [])


if __name__ == '__main__':
    unittest.main()
