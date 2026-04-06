"""Ledger narrative behavior."""
import unittest
from lib.studio.continuity.ledger import _repeated_narrative


class EpisodeTests(unittest.TestCase):
    def test_a_paragraph_copied_into_the_next_episode_is_flagged(self):
        para = ('Он поставил галочку в пункте шестнадцать и подумал, что после смены нужно будет купить свежих '
                'овощей, потому что надоела лапша из пластикового контейнера. Надоела лапша. ')
        eps = [{'episode_id': 4, 'raw_narrative': 'Начало четвёртого. ' + para},
               {'episode_id': 5, 'raw_narrative': 'Начало пятого эпизода, совсем другое. ' + para}]
        self.assertEqual([i.scene_id for i in _repeated_narrative(eps)], [5])
        self.assertEqual(_repeated_narrative(eps[:1]), [])
