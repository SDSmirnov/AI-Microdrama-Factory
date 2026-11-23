"""Room views exist before detail-rooms: text casting asks for every catalogue view, and detail-rooms adds
the ones a cast still lacks before writing them (Runaway S01E01 got 6 of 8 and room-plan added the rest late)."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.commands import setup
from lib.studio.artist import _ROOM_VIEWS, auto_cast_characters


class CastingPromptTests(unittest.TestCase):
    def test_text_casting_asks_for_every_room_view(self):
        llm = mock.Mock()
        llm.make_json.return_value = []
        project = mock.Mock(character_info={}, max_workers=1)
        with mock.patch('lib.studio.artist.catalog.load_character_refs'), \
                mock.patch('lib.studio.artist.catalog._enrich_refs_pass'):
            auto_cast_characters('Story.', {}, {}, llm, project)
        prompt = llm.make_json.call_args.args[0]
        self.assertIn(f'ALL {len(_ROOM_VIEWS)} room views', prompt)
        for suffix, _ in _ROOM_VIEWS:
            self.assertIn(f'"{{Room-Name}}-{suffix}"', prompt)


class DetailRoomsCommandTests(unittest.TestCase):
    def test_missing_views_are_created_before_detailing(self):
        order = []
        args = SimpleNamespace(style='vertical_9_16_microdrama', llm='debug', novel=__file__, force=False)
        with mock.patch.object(setup, 'load_project', return_value=(mock.Mock(), {'screenplay': ''}, {})), \
                mock.patch.object(setup, 'remake_room_refs', side_effect=lambda *a, **kw: order.append(('remake', kw))), \
                mock.patch.object(setup, 'detail_room_refs', side_effect=lambda *a, **kw: order.append(('detail', kw))):
            setup.cmd_detail_rooms(args)
        self.assertEqual(order, [('remake', {'create_only': True}), ('detail', {'force': False})])


if __name__ == '__main__':
    unittest.main()
