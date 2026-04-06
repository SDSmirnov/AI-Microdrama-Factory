"""Atomic write bytes behavior."""
import tempfile
import unittest
from pathlib import Path


class AtomicBytesTests(unittest.TestCase):
    def test_bytes_are_written_atomically(self):
        from lib.core.utils import atomic_write
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / 'clip.mp4'
            atomic_write(out, b'\x00mp4')
            self.assertEqual(out.read_bytes(), b'\x00mp4')
            self.assertEqual([f.name for f in Path(d).iterdir()], ['clip.mp4'])  # no tmp left behind
