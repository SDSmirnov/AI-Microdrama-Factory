"""Sniper run review (SNIPER_RUN_FIXES.md): C10 kin share a face, C11 a reveal gets its reaction, C12 no move into
the lens."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.studio import panel_lint
from lib.studio.bible_casting import FACE_AXES, HERITABLE, _axes, face_traits, kin


def person(key, role='', offset=0, chapters=('c1',), **extra):
    return {'key': key, 'ref_name': key.title(), 'type': 'Character', 'role': role, 'aliases': extra.get('aliases', []),
            'chapters': list(chapters), 'refs': [{'chapter': chapters[0], 'offset': offset, 'fact': extra.get('fact', '')}]}


def bible(*people):
    return {'chapters': [{'id': 'c1'}], 'entities': {p['key']: p for p in people}}


class KinFaceTests(unittest.TestCase):
    """Sniper S4: the corpse is his brother, and the brothers were dealt unlike faces."""

    def setUp(self):
        self.book = bible(
            person('hero', 'A Republican sniper on a rooftop.', 10, aliases=['The Republican sniper']),
            person('enemy', "An opposing sniper who turns out to be the Republican sniper's brother.", 50),
            *(person(f'extra-{i}', 'A passer-by.', 20 + i) for i in range(4)))

    def test_a_brother_named_by_alias_is_kin_both_ways(self):
        self.assertEqual(kin(self.book), {'enemy': {'hero'}, 'hero': {'enemy'}})

    def test_other_kin_forms(self):
        for role in ('The twin sister of Anna.', 'Her mother Anna, a widow.', "Anna's younger son."):
            self.assertEqual(kin(bible(person('anna', '', 1), person('kid', role, 2))), {'anna': {'kid'}, 'kid': {'anna'}})
        self.assertEqual(kin(bible(person('anna', '', 1), person('kid', "Anna's mother-in-law.", 2))), {})

    def test_brothers_share_the_heritable_axes_and_deal_the_rest(self):
        faces = {k: _axes(v) for k, v in face_traits(self.book, seed=0).items()}
        self.assertEqual({a: faces['hero'][a] for a in HERITABLE}, {a: faces['enemy'][a] for a in HERITABLE})
        self.assertEqual(set(faces['enemy']), set(FACE_AXES))
        unrelated = face_traits(bible(*(e for k, e in self.book['entities'].items() if k != 'hero'),
                                      person('hero', 'A sniper.', 10)), seed=0)
        self.assertEqual(faces['enemy']['build'], _axes(unrelated['enemy'])['build'])  # still its own dealing

    def test_unrelated_co_cast_still_avoid_each_other(self):
        faces = {k: _axes(v) for k, v in face_traits(self.book, seed=0).items()}
        for axis in HERITABLE:
            others = [faces[k][axis] for k in faces if k != 'enemy']
            self.assertEqual(len(set(others)), len(others), axis)

    def test_kin_wins_over_a_kept_look_of_the_later_one_only(self):
        dealt = face_traits(bible(*(person(k, 'A sniper.', o) for k, o in (('hero', 10), ('enemy', 50)))), seed=0)
        faces = face_traits(self.book, seed=0, kept=dealt)
        self.assertEqual(faces['hero'], dealt['hero'])
        self.assertNotEqual(faces['enemy'], dealt['enemy'])
        self.assertEqual(_axes(faces['enemy'])['mark'], _axes(dealt['enemy'])['mark'])
        self.assertEqual(faces, face_traits(self.book, seed=0, kept=faces))  # stored after the rewrite: stable

    def test_the_text_order_picks_the_elder_not_a_setup_note(self):
        """A setup note (no offset) put the enemy first in dealing order; the hero is shown first."""
        enemy = person('enemy', "The Republican sniper's brother.", 50)
        enemy['refs'].append({'chapter': 'c1', 'offset': None, 'fact': 'Armed with a rifle.'})
        book = bible(person('hero', '', 10, aliases=['The Republican sniper']), enemy)
        kept = {'hero': face_traits(bible(person('hero', '', 10)), seed=0)['hero']}
        self.assertEqual(face_traits(book, seed=0, kept=kept)['hero'], kept['hero'])

    def test_a_trait_that_misfits_the_relative_is_dealt(self):
        father = person('father', '', 1)
        son = person('son', "The father's son, 20 years old.", 2)
        old = face_traits(bible(father), seed=0)['father'].replace(_axes(face_traits(bible(father), seed=0)['father'])['hair'],
                                                                   'salt-and-pepper hair')
        faces = face_traits(bible(father, son), seed=0, kept={'father': old})
        self.assertNotEqual(_axes(faces['son'])['hair'], 'salt-and-pepper hair')
        self.assertEqual(_axes(faces['son'])['nose'], _axes(old)['nose'])


def p1(*panels):  # (hook_type, scale, primary, secondary)
    return {'panels': [{'panel_index': i, 'hook_type': h, 'scale': s, 'drama_requirements': {
        'shot_scale': s, 'focus_priority': {'primary_target': a, 'secondary_target': b}}}
        for i, (h, s, a, b) in enumerate(panels, 1)]}


PEOPLE = {'Republican-Sniper', 'Enemy-Sniper'}


def who(name):
    return name if name in PEOPLE else None


class RevealReactionTests(unittest.TestCase):
    """Sniper S4: P5 revealed the corpse, P6 (last) framed the corpse's face again; the hero's was never shown."""

    def test_reveal_followed_by_the_revealed_face_fails(self):
        scene = p1(('revelation', 'MS', 'Enemy-Sniper', 'Republican-Sniper'), ('scene_close', 'CU', 'Enemy-Sniper', 'Republican-Sniper'))
        [issue] = panel_lint.reveal_issues(scene, 4, who)
        self.assertEqual(issue.panel_index, 1)
        self.assertIn('Republican-Sniper', issue.message)

    def test_reaction_on_the_recogniser_passes(self):
        scene = p1(('revelation', 'MS', 'Enemy-Sniper', 'Republican-Sniper'), ('emotional_beat', 'CU', 'Republican-Sniper', None))
        self.assertEqual(panel_lint.reveal_issues(scene, 4, who), [])

    def test_a_revealed_thing_needs_a_face_after_it(self):
        self.assertTrue(panel_lint.reveal_issues(p1(('cold_open/revelation', 'ECU', 'Letter', None)), 1, who))
        self.assertTrue(panel_lint.reveal_issues(p1(('revelation', 'ECU', 'Letter', None), ('action', 'WS', 'Republican-Sniper', None)), 1, who))
        self.assertEqual(panel_lint.reveal_issues(p1(('revelation', 'ECU', 'Letter', None), ('action', 'MCU', 'Enemy-Sniper', None)), 1, who), [])

    def test_a_close_shot_of_someone_realising_is_its_own_reaction(self):
        self.assertEqual(panel_lint.reveal_issues(p1(('revelation', 'CU', 'Republican-Sniper', 'Letter')), 1, who), [])

    def test_captions_off_need_a_line_at_the_reveal_or_its_reaction(self):
        scene = p1(('revelation', 'MS', 'Enemy-Sniper', 'Republican-Sniper'), ('emotional_beat', 'CU', 'Republican-Sniper', None))
        silent = {'panels': [{'panel_index': 1, 'dialogue': '', 'voiceover': ''}, {'panel_index': 2, 'dialogue': '', 'voiceover': ''}]}
        spoken = {'panels': [{'panel_index': 1, 'dialogue': ''}, {'panel_index': 2, 'voiceover': 'Мой брат.'}]}
        try:
            panel_lint.configure({'captions': {'enabled': False}})
            self.assertEqual(len(panel_lint.reveal_speech_issues(silent, scene, 4)), 1)
            self.assertEqual(panel_lint.reveal_speech_issues(spoken, scene, 4), [])
            panel_lint.configure({'captions': {'enabled': True}})
            self.assertEqual(panel_lint.reveal_speech_issues(silent, scene, 4), [])
        finally:
            panel_lint.configure(None)

    def test_every_style_states_the_rule_and_the_line_with_captions_off(self):
        from lib.core.prompts import REVEAL_LINE, REVEAL_REACTION, load_prompts
        for style in ('vertical_9_16_generic', 'vertical_9_16_long_arc', 'vertical_9_16_microdrama',
                      'action_movie_9_16', 'action_movie_16_9_wide'):
            prompts, config = load_prompts(style)
            self.assertFalse(config['captions']['enabled'], style)
            self.assertIn(REVEAL_REACTION + REVEAL_LINE, prompts['pass1_architecture'], style)
            self.assertNotIn('{{REVEAL_REACTION}}', prompts['pass1_architecture'], style)


class MotionTowardLensTests(unittest.TestCase):
    """Sniper S2P3: the armoured car drove away across the bridge end where the camera stood, into the lens."""

    def panel(self, camera, action):
        return {'panel_index': 3, 'camera_position': camera, 'motion_action': action, 'state': {'actors': []}}

    def test_a_move_across_the_camera_anchor_is_an_issue(self):
        panel = self.panel('at rear-oconnell-bridge-end, looking toward far-upper-street-horizon with Machine-Gunner on '
                           'central-cobblestone-roadway',
                           'Armored-Car accelerates speedily away across [rear-oconnell-bridge-end] with dead '
                           'Machine-Gunner jolting limp over its turret rim')
        [issue] = panel_lint.lens_issues([panel], 2)
        self.assertIn('rear-oconnell-bridge-end', issue.message)

    def test_a_move_elsewhere_or_from_the_camera_passes(self):
        camera = 'at rear-oconnell-bridge-end, looking toward far-upper-street-horizon'
        for action in ('Armored-Car drives up the street toward [far-upper-street-horizon]',
                       'Machine-Gunner walks toward [rear-oconnell-bridge-end], at the lens',
                       'A bullet from across [rear-oconnell-bridge-end] hits the turret',
                       'He leans back against [rear-oconnell-bridge-end]'):
            self.assertEqual(panel_lint.lens_issues([self.panel(camera, action)], 2), [], action)

    def test_an_actor_motion_and_a_camera_near_an_anchor_count(self):
        panel = self.panel('Low-angle near [bar-counter], Anna in profile', '')
        panel['camera_position'] = 'low-angle near [bar-counter], Anna in profile'
        panel['state']['actors'] = [{'name': 'Anna', 'motion_action': 'walks to [bar-counter]'}]
        self.assertEqual(len(panel_lint.lens_issues([panel], 1)), 1)

    def test_pass1b_retries_on_it(self):
        from lib.studio.screenwriter.enforce import _position_issues
        p1a = {'panels': [{'panel_index': 3, 'motion_action': 'The car drives onto [bridge-end].',
                           'state': {'actors': []}}]}
        p1b = {'panels': [{'panel_index': 3, 'camera_position': 'at bridge-end, looking up the street', 'placements': []}]}
        issues = _position_issues(p1a, p1b, {'scene_local_id': 2, 'location': 'Street'}, {}, '16:9')
        self.assertTrue(any('bridge-end' in i.message for i in issues))


if __name__ == '__main__':
    unittest.main()
