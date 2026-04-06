"""The run's log file."""
import logging
import tempfile
import unittest
from pathlib import Path

import cli


class LogFileTests(unittest.TestCase):
    def setUp(self):
        loggers = [logging.getLogger(n) for n in ('', 'lib')]
        for log, level in [(log, log.level) for log in loggers]:
            self.addCleanup(log.setLevel, level)
        root = loggers[0]
        self.console = logging.StreamHandler()
        self.shown = []
        self.console.emit = lambda record: self.shown.append(record.getMessage())
        root.addHandler(self.console)
        self.addCleanup(root.removeHandler, self.console)
        for handler in root.handlers:
            self.addCleanup(handler.setLevel, handler.level)
        root.setLevel(logging.INFO)

    def test_every_message_is_appended_and_the_console_keeps_its_level(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'project_debug.log'
            path.write_text('an earlier run\n')
            handler = cli.log_to_file(str(path))
            self.addCleanup(logging.getLogger().removeHandler, handler)
            logging.getLogger('lib.studio').debug('a detail')
            logging.getLogger('lib.studio').warning('⚠️  a warning')
            logging.getLogger('httpx').debug('a library detail')
            handler.close()
            text = path.read_text(encoding='utf-8')
        self.assertTrue(text.startswith('an earlier run\n'))
        self.assertIn('DEBUG lib.studio: a detail', text)
        self.assertIn('WARNING lib.studio: ⚠️  a warning', text)
        self.assertNotIn('a library detail', text)
        self.assertEqual(self.shown, ['⚠️  a warning'])
