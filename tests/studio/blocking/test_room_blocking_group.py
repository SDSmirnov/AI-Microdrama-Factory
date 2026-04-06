"""Room blocking group behavior."""
import unittest


class ArenaGroupTests(unittest.TestCase):
    """S6: every MS of the arena framed the duel and the attendants 30 m off at the tunnel: a 31 m group, the lens
    26 m back aimed at empty sand between them."""
    def test_an_anchor_id_names_nobody(self):
        from lib.studio.geometry.blocking.view_choice import _framed_by_camera
        cam = 'gladiatorials-arena-stands, the chalk circle with Saber-Duelist and Foil-Duelist engaging'
        names = {'Saber-Duelist', 'Foil-Duelist', 'Arena-Attendant'}
        self.assertEqual(_framed_by_camera({'camera_position': cam}, names), {'Saber-Duelist', 'Foil-Duelist'})

    def test_a_common_word_of_a_role_name_names_nobody(self):
        """S6P1: 'Swordsman and Netman on the arena sand' put Arena-Attendant in the frame."""
        from lib.studio.geometry.positions.people_names import names_person, persons_named
        names = ['Swordsman', 'Netman', 'Arena-Attendant']
        self.assertEqual(persons_named('Swordsman and Netman on the arena sand', names), ['Swordsman', 'Netman'])
        self.assertTrue(names_person('Arena-Attendant', 'the attendant drags him off'))
        self.assertTrue(names_person('Arena-Attendant', 'arena attendants dragging the body'))
        self.assertTrue(names_person('Stanton-Frelaine', 'stanton at the marble table'))

    def test_a_medium_shot_holds_no_one_named_far_off(self):
        from lib.studio.geometry.positions.positions import Pose
        from lib.studio.geometry.blocking.view_choice import _group
        poses = {n: Pose(x, y, 0, 'standing', None, 'placement') for n, x, y in (
            ('Rhino', 0.5, 0.5), ('Rhino-Gladiator', 0.52, 0.5), ('Bull-Gladiator', 0.5, 0.95), ('Lion-Gladiator', 0.55, 0.5))}
        panel = {'camera_position': 'the rhino crashing through the barricade at the gladiator',
                 'state': {'actors': [{'name': n, 'in_frame': True} for n in poses]}}
        self.assertEqual(_group(panel, poses, 'Rhino', (73, 93)), ['Rhino', 'Rhino-Gladiator', 'Lion-Gladiator'])
