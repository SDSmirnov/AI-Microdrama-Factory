"""Passes inserts behavior."""
import unittest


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
        from lib.studio.geometry.blocking.blocking import insert_prop, part_shot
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
