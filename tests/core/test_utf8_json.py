"""Ref JSONs and room-plan prompts keep Cyrillic as text, as casting writes them, not as \\uXXXX escapes."""
import re
import unittest

from tests.support import ROOT
MODULES = ('lib/studio/artist/catalog.py', 'lib/studio/artist/room_detail.py', 'lib/studio/geometry/rooms/room_plan.py',
           'lib/studio/geometry/rooms/room_qa.py', 'lib/studio/artist/ref_render.py', 'lib/studio/artist/room_views.py',
           'lib/studio/artist/room_anchors.py', 'lib/studio/geometry/rooms/room_sketch.py')


class Utf8JsonTests(unittest.TestCase):
    def test_every_dump_keeps_unicode(self):
        escaped = [f'{m}:{n}' for m in MODULES
                   for n, line in enumerate((ROOT / m).read_text(encoding='utf-8').splitlines(), 1)
                   if re.search(r'json\.dumps\(', line) and 'ensure_ascii=False' not in line]
        self.assertEqual(escaped, [])


