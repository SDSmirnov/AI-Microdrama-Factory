"""atomic_write: concurrent writers never share a tmp file."""
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.core.utils import atomic_write


class AtomicWriteTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)

    def test_same_stem_files_written_concurrently_keep_their_content(self):
        paths = [self.dir / f'room.{ext}' for ext in ('json', 'md', 'txt')] * 20
        with ThreadPoolExecutor(8) as ex:
            list(ex.map(lambda p: atomic_write(p, p.suffix * 10_000), paths))
        for p in set(paths):
            self.assertEqual(p.read_text(), p.suffix * 10_000)
        self.assertEqual(sorted(x.name for x in self.dir.iterdir()), ['room.json', 'room.md', 'room.txt'])

    def test_mode_matches_plain_write(self):
        plain, atomic = self.dir / 'plain.json', self.dir / 'atomic.json'
        plain.write_text('x')
        atomic_write(atomic, 'x')
        self.assertEqual(atomic.stat().st_mode, plain.stat().st_mode)

    def test_existing_mode_kept(self):
        path = self.dir / 'a.json'
        path.write_text('old')
        path.chmod(0o640)
        atomic_write(path, 'new')
        self.assertEqual(path.stat().st_mode & 0o777, 0o640)

    def test_failed_write_leaves_target_and_no_tmp(self):
        path = self.dir / 'a.json'
        path.write_text('old')
        with mock.patch.object(Path, 'replace', side_effect=OSError('boom')), self.assertRaises(OSError):
            atomic_write(path, 'new')
        self.assertEqual(path.read_text(), 'old')
        self.assertEqual([x.name for x in self.dir.iterdir()], ['a.json'])


if __name__ == '__main__':
    unittest.main()
