"""Prompt builder off screen blocks behavior."""
import unittest
from lib.animation.prompt_builder import (_location_map, off_screen)


ACTORS = ('General-Director', 'Manager', 'Chief-Accountant')


def _panel(in_frame: tuple, **fields) -> dict:
    return {'state': {'actors': [{'name': n, 'in_frame': n in in_frame, 'pose': 'seated'} for n in ACTORS]}, **fields}


# the three shapes that sent an absent man's ref and dropped his off-screen lock
P1 = _panel(('General-Director', 'Chief-Accountant'),
            motion_prompt="0s→1.6s: General-Director lowers corporate-tablet between ceo-chair and manager-chair. "
                          "OFF-FRAME: Manager is off-frame.",
            visual_end="MS 36mm low-angle cam@manager-chair\nGeneral-Director: seated, gaze:Chief-Accountant\n"
                       "PROP: corporate-tablet between ceo-chair and manager-chair",
            motion_action="General-Director slaps the corporate-tablet down onto conference-table; Chief-Accountant "
                          "flinches back; Manager shifts forward toward the landing corporate-tablet.")


P5 = _panel(('General-Director', 'Manager'),
            motion_prompt="2.2s→4.6s: Manager sweeps both hands between General-Director at frame-right and off-frame "
                          "Chief-Accountant at frame-left.",
            visual_end="Manager: seated, gesturing between General-Director and off-frame Chief-Accountant")


P7 = _panel(('General-Director',),
            motion_prompt="0s→1.9s: General-Director head pivots 15° toward Manager, gaze locking onto Manager. "
                          "OFF-FRAME: Manager and Chief-Accountant are off-frame.",
            visual_end="ECU 70mm low-angle cam@conference-table\nGeneral-Director: seated, gaze:Manager")


class OffScreenTests(unittest.TestCase):
    def test_an_anchor_a_gaze_or_an_off_frame_mention_lets_nobody_in(self):
        self.assertEqual(off_screen(P1), ['Manager'])
        self.assertEqual(off_screen(P5), ['Chief-Accountant'])
        self.assertEqual(off_screen(P7), ['Manager', 'Chief-Accountant'])

    def test_one_who_acts_or_enters_is_let_in(self):
        walks = {**P7, 'motion_prompt': P7['motion_prompt'] + " 4s: Manager steps into frame-left."}
        self.assertEqual(off_screen(walks), ['Chief-Accountant'])
        enters = {**P7, 'screen_directions': ['Chief-Accountant enters from the left foreground, past the camera.']}
        self.assertEqual(off_screen(enters), ['Manager'])
        ends_in = {**P7, 'visual_end': P7['visual_end'] + "\nManager: seated, frame-left"}
        self.assertEqual(off_screen(ends_in), ['Chief-Accountant'])

    def test_the_location_map_drops_what_an_absent_actor_does(self):
        walk = {**P1, 'motion_action': "Chief-Accountant walks to [window]; Manager walks to [door]."}
        path = _location_map(walk)
        self.assertNotIn('Manager', path)
        self.assertIn('Chief-Accountant walks to [window]', path)

    def test_the_location_map_carries_travel_not_in_place_moves(self):
        """Billionaire S1P2: 'turns his torso 45 degrees' restated ACTION TIMING's turn with other numbers."""
        self.assertEqual(_location_map(P1), '')  # a slap and a flinch: ACTION TIMING has them
