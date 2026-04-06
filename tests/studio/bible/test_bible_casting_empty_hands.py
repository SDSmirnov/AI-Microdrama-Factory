"""Bible casting empty hands behavior."""
import unittest
from lib.studio.casting.bible_casting import empty_hands


class EmptyHandsTests(unittest.TestCase):
    def test_a_held_item_leaves_the_ref(self):
        desc = ('A sheathed steel-hilted rapier in a black leather scabbard hangs at his left hip. In his right hand, he '
                'holds a black silk domino mask by its ribbon ties, ready to put on. Soft studio lighting.')
        kept, dropped = empty_hands(desc)
        self.assertEqual(kept, 'A sheathed steel-hilted rapier in a black leather scabbard hangs at his left hip. '
                               'Soft studio lighting.')
        self.assertEqual(len(dropped), 1)

    def test_a_posture_or_a_tied_back_lock_stays(self):
        for desc in ('Standing tall, holding himself upright, hands at his sides.',
                     'Copper hair held back by a black ribbon.', 'Hands always visible and deliberately still.'):
            self.assertEqual(empty_hands(desc), (desc, []))
