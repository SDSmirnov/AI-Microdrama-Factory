"""Bible casting: face traits and malformed cast replies."""
import json
import unittest


class FaceTraitTests(unittest.TestCase):
    @staticmethod
    def bible(*people):  # (key, chapters, first offset)
        return {'chapters': [{'id': 'c1'}, {'id': 'c2'}], 'entities': {k: {
            'key': k, 'ref_name': k, 'type': 'Character', 'chapters': chs, 'refs': [{'chapter': chs[0], 'offset': off}]}
            for k, chs, off in people}}

    def test_co_cast_differ_on_every_axis_and_newcomers_keep_earlier_faces(self):
        from lib.studio.casting.bible_casting import FACE_AXES, face_traits
        cast = [(f'p{i}', ['c1'], i) for i in range(6)]
        faces = face_traits(self.bible(*cast), seed=0)
        axes = list(zip(*(f.split('; ') for f in faces.values())))
        self.assertEqual(len(axes), len(FACE_AXES))
        self.assertTrue(all(len(set(values)) == 6 for values in axes))
        later = face_traits(self.bible(*cast, ('a-newcomer', ['c2'], 0), ('a-same-chapter', ['c1'], 99)), seed=0)
        self.assertEqual({k: later[k] for k in faces}, faces)
        self.assertEqual(faces, face_traits(self.bible(*cast), seed=0))
        self.assertNotEqual(faces, face_traits(self.bible(*cast), seed=1))

    def test_grey_hair_needs_a_stated_age(self):
        """Billionaire: Alisa, whose age only the novel gave, was dealt salt-and-pepper hair."""
        from lib.studio.casting.bible_casting import _axes, face_traits
        def dealt(fact):
            return {_axes(face_traits({'chapters': [{'id': 'c1'}], 'entities': {'p': {
                'key': 'p', 'ref_name': 'P', 'type': 'Character', 'chapters': ['c1'],
                'refs': [{'chapter': 'c1', 'offset': 0, 'fact': fact}]}}}, seed=s)['p'])['hair'] for s in range(60)}
        self.assertNotIn('salt-and-pepper hair', dealt('A blonde.'))
        self.assertNotIn('salt-and-pepper hair', dealt('30 years old.'))
        self.assertIn('salt-and-pepper hair', dealt('55 years old.'))

    def test_a_face_dealt_before_the_new_axes_is_kept_and_its_mark_still_taken(self):
        from lib.studio.casting.bible_casting import _axes, face_traits
        cast = [(f'p{i}', ['c1'], i) for i in range(6)]
        old = face_traits(self.bible(*cast), seed=0, legacy=True)
        self.assertNotIn('mouth: ', old['p0'])
        self.assertTrue(any(w in ' '.join(old.values()) for w in ('left', 'right', 'visible gap')))
        faces = face_traits(self.bible(*cast, ('new', ['c1'], 99)), seed=0, kept=old)
        self.assertEqual({k: faces[k] for k in old}, old)
        self.assertIn('mouth: ', faces['new'])
        marks = [_axes(f)['mark'] for f in face_traits(self.bible(*cast), seed=0).values()]
        self.assertNotRegex(' '.join(marks), r'\b(?:left|right)\b')

    def test_the_look_enters_the_hash(self):
        from lib.studio.casting.bible_casting import entity_hash
        e = {'ref_name': 'Dima', 'type': 'Character'}
        self.assertEqual(entity_hash(e), entity_hash(e, ''))
        self.assertNotEqual(entity_hash(e, 'hair: jet-black hair'), entity_hash(e, 'hair: ash-blond hair'))


class CastReplyShapeTests(unittest.TestCase):
    """A weak model's reply for one ref: a bare object, a wrapped array, a renamed entry."""

    def setUp(self):
        from lib.studio.casting.bible_casting import Slot
        self.lotus = Slot(key='giant-lotus', variant='', view='', name='Giant-Lotus')

    def match(self, reply, todo=None):
        from lib.studio.casting.bible_casting import _match
        return _match(reply, todo or [self.lotus])

    def test_bare_object_is_one_entry(self):
        self.assertIn('Giant-Lotus', self.match({'name': 'Giant-Lotus', 'visual_desc': 'x'}))

    def test_wrapped_array_is_unwrapped(self):
        self.assertIn('Giant-Lotus', self.match({'entries': [{'name': 'giant lotus'}]}))

    def test_lone_slot_takes_lone_entry_whatever_its_name(self):
        self.assertEqual(self.match([{'name': 'Amida-Lotus', 'visual_desc': 'x'}])['Giant-Lotus']['visual_desc'], 'x')

    def test_several_slots_match_by_name_only(self):
        from dataclasses import replace
        other = replace(self.lotus, name='Giant-Lotus-Wilted')
        self.assertEqual(self.match([{'name': 'Something'}], [self.lotus, other]), {})

    def test_parse_json_keeps_a_one_item_array_after_preamble(self):
        from lib.llm.base import parse_json
        self.assertEqual(parse_json('Here: [{"name": "a"}] done'), [{'name': 'a'}])
        self.assertEqual(parse_json('Here: {"a": [1]} done'), {'a': [1]})

    def test_a_number_looped_past_the_digit_limit_is_bad_json_and_asked_again(self):
        """Gemini looped one number to 53592 digits: json.loads raised ValueError, past the re-ask."""
        from lib.llm.base import parse_json, reask_on_bad_json
        looped = '{"objects": [{"x": ' + '5' * 5000 + '}]}'
        with self.assertRaises(json.JSONDecodeError):
            parse_json(looped)
        replies = iter([looped, '{"objects": []}'])
        self.assertEqual(reask_on_bad_json(lambda: parse_json(next(replies)), 'test'), {'objects': []})
