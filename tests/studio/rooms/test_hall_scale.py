"""Hall scale, from Shekley's Kino: a 1953 neighbourhood cinema planned 10 x 7 m under a 3.6 m ceiling."""
import unittest


from lib.core.prompts import HALL_SCALE
from lib.studio.geometry.rooms.room_height import ceiling_stated_m
from lib.studio.geometry.rooms.furnishing_rules import hall_scale, scale_issues
from lib.studio.geometry.rooms.room_plan import PLAN_RULES
from lib.studio.geometry.rooms.plan_issues import validate_plan
from lib.studio.geometry.rooms.room_sketch import build_sketch_spec

KINO = ('Small neighborhood cinema auditorium, approximately 10 meters wide by 7 meters deep, 3.6 meter ceiling, '
        'dark red carpet.')


class HallScaleTests(unittest.TestCase):
    def test_the_first_clause_names_the_kind(self):
        kinds = {text: (hall_scale(text) or ('',))[0] for text in (
            KINO, 'ROOM SIZE: shopping mall atrium, 40 x 30 m', 'Lecture theatre, eight rows', 'Movie theater, 20 x 12 m',
            'Single hotel room, a cinema poster on the wall', 'Small drugstore sales hall, 6 x 5 m', 'ROOM SIZE: medium office')}
        self.assertEqual(kinds, {KINO: 'cinema', 'ROOM SIZE: shopping mall atrium, 40 x 30 m': 'shopping mall',
                                 'Lecture theatre, eight rows': 'lecture theatre', 'Movie theater, 20 x 12 m': 'cinema',
                                 'Single hotel room, a cinema poster on the wall': '',
                                 'Small drugstore sales hall, 6 x 5 m': '', 'ROOM SIZE: medium office': ''})

    def test_a_hall_lower_or_smaller_than_its_kind_is_flagged(self):
        self.assertEqual(scale_issues(KINO, (10, 7), ceiling_stated_m(KINO)), [
            'a cinema 3.6 m high: a real one is at least 5 m; raise its ceiling',
            'a cinema of 70 m²: a real one is at least 150 m²; give it its real size'])
        self.assertEqual(scale_issues(KINO, (14, 22), 7.0), [])
        self.assertEqual(scale_issues('Lecture theatre', (5, 5), 3.0), [])  # sized by its rows
        self.assertEqual(scale_issues('Small drugstore sales hall', (6, 5), 3.2), [])
        self.assertEqual(scale_issues(KINO, None, None), [])  # nothing stated, nothing measured

    def test_the_rule_reaches_the_plan_and_its_check(self):
        self.assertIn(HALL_SCALE, PLAN_RULES)
        self.assertIn('a cinema at least 5 m high over 150 m²', HALL_SCALE)
        anchors = {'room_m': [10, 7], 'room_height_m': 3.6, 'zones': [], 'objects': [
            {'id': 'entrance-doors', 'label': 'entrance-doors', 'category': 'door', 'x': 0.5, 'y': 0.0, 'z': 0.28,
             'height_m': 2.0, 'width_x': 0.18, 'depth_y': 0.04, 'facing_degrees_y': -1}]}
        spec = build_sketch_spec(anchors, ['Kino-View-From-Entrance'], {}, '')
        self.assertEqual(len(validate_plan(anchors, spec, [{'id': 'kino', 'kind': 'room-wide', 'description': KINO}])), 2)
        self.assertEqual(validate_plan(anchors, spec, []), [])  # no room-wide words: no kind to hold it to


class VocabularyScaleTests(unittest.TestCase):
    def test_a_small_hall_gets_one_more_critique_told_its_size(self):
        from lib.studio.artist import room_detail as rd
        prompts = []
        vocabulary = [{'id': 'kino', 'kind': 'room-wide', 'description': KINO},
                      *({'id': f'piece-{i}', 'kind': 'object'} for i in range(12))]

        class LLM:
            def make_json(self, prompt, schema):
                prompts.append(prompt)
                return {'named_positions': vocabulary}

        rd._build_vocabulary(LLM(), 'Kino', 'text', {'View-From-Entrance': {'visual_desc': KINO}}, None, set(), set())
        self.assertEqual(len(prompts), 3)  # draft, critique, critique told the scale
        self.assertIn('DETERMINISTIC CHECK: a cinema 3.6 m high', prompts[2])
        self.assertIn(HALL_SCALE, prompts[0])


