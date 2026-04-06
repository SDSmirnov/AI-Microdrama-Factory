"""A screenplay is read as prose the pipeline knows: headings, quoted speech, no page furniture."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lib.core import source_reader
from lib.core.source_reader import as_prose, read_source
from lib.studio.qa.plan_lint import beats

COLUMNS = """\
4    INT. GORDON'S BAR - NIGHT                                      4

     The warm wooden interior is hung with lanterns and ads for beer
     from every brewery on the coast, and the crowd is open-
     mouthed. STEVE EVERETT waits.

                             DR. McCARDLE
                      (sighing)
             Oh, God. Now we're going to talk about
             it. You call this "news"?

                                                    (CONTINUED)
                                                              5.

4    CONTINUED: (2)                                                4

                             DR. McCARDLE (CONT'D)
             You're twenty-three.
                      (beat)
             Go home.

                             NEIL (O.S.)
             'Nother round?

                             EVERETT (V.O.)
             I never went home.

                                                          CUT TO:

     EXT. GORDON'S BAR - NIGHT (RAIN)

     He exits into the rain, which has been falling since the
                                                              6.
     afternoon.
"""

FLUSH = """\
EXT. HOG PEN -- DAY
The hog in the mud, snorting and squealing, ugly as hell.
THE KID (O.S.)
You don't look like no cold-blooded
assassin to me.
MUNNY winces and goes on pushing at the stubborn animal in the mud.
MUNNY
(looking up)
Huh?
ANGLE ON THE KID
He is only six feet away, the sun behind him, on a big horse.
THE KID
I seen how you got only three fingers
on your left hand, though.
"""


class ColumnLayoutTests(unittest.TestCase):
    def setUp(self):
        self.paras = as_prose(COLUMNS).strip().split('\n\n')

    def test_headings_action_and_speech_become_paragraphs(self):
        self.assertEqual(self.paras, [
            "# INT. GORDON'S BAR - NIGHT",
            "The warm wooden interior is hung with lanterns and ads for beer from every brewery on the coast, and the "
            "crowd is open-mouthed. STEVE EVERETT waits.",
            "“Oh, God. Now we're going to talk about it. You call this 'news'? You're twenty-three.” (beat) “Go "
            "home.” Dr. McCardle says (sighing).",
            "“'Nother round?” Neil says, off-screen.",
            "“I never went home.” Everett says, unseen.",
            "# EXT. GORDON'S BAR - NIGHT (RAIN)",
            "He exits into the rain, which has been falling since the afternoon.",
        ])

    def test_every_speech_is_a_spoken_beat_and_no_stage_direction_is(self):
        self.assertEqual([kind for _, kind in beats(as_prose(COLUMNS))], ['line'] * 3)

    def test_converted_text_and_prose_are_left_alone(self):
        self.assertEqual(as_prose(as_prose(COLUMNS)), as_prose(COLUMNS))
        prose = 'Chapter 1\n\n“Go,” he said.\n\nKATE\n\nINT. is how a script opens.\n\n17\n'
        self.assertEqual(as_prose(prose), prose)

    def test_a_novel_with_a_few_capital_lines_is_no_screenplay(self):
        novel = 'CHAPTER ONE\nIt was dark.\n\nEXT. 204\n\nHe rang.\n\nCHAPTER TWO\nMorning came.\n' + '\nHe walked on.\n' * 60
        self.assertEqual(as_prose(novel), novel)

    def test_a_spoken_number_is_no_page_number_and_an_accented_name_speaks(self):
        said = as_prose(COLUMNS.replace("'Nother round?", '42.').replace('NEIL (O.S.)', 'JOSÉ'))
        self.assertIn('“42.” José says.', said)


class TypoTests(unittest.TestCase):
    def test_a_slip_at_a_direction_s_bracket_is_not_spoken(self):
        for right, typed in (('(sighing)', '(sighing).)'), ('(sighing)', '(sighing))'), ("'Nother", "('Nother")):
            self.assertEqual(as_prose(COLUMNS.replace(right, typed)), as_prose(COLUMNS), typed)

    def test_a_speech_opening_on_dots_keeps_them(self):
        self.assertIn('“... Oh, God.', as_prose(COLUMNS.replace('Oh, God.', '... Oh, God.')))


class FlushLayoutTests(unittest.TestCase):
    def test_a_speech_ends_where_its_column_does(self):
        with self.assertLogs(source_reader.logger, 'WARNING') as log:
            paras = as_prose(FLUSH).strip().split('\n\n')
        self.assertIn('pdftotext -layout', log.output[0])
        self.assertEqual(paras[2:5], [
            "“You don't look like no cold-blooded assassin to me.” The Kid says, off-screen.",
            'MUNNY winces and goes on pushing at the stubborn animal in the mud.',
            '“Huh?” Munny says (looking up).'])
        self.assertIn('ANGLE ON THE KID', paras[5])  # a camera heading, nobody's speech


class PdfTests(unittest.TestCase):
    def test_a_pdf_is_read_with_its_columns(self):
        with mock.patch.object(source_reader.subprocess, 'run') as run:
            run.return_value.stdout = COLUMNS
            self.assertEqual(read_source('script.pdf'), as_prose(COLUMNS))
        self.assertIn('-layout', run.call_args.args[0])

    def test_a_missing_pdftotext_says_what_to_install(self):
        with mock.patch.object(source_reader.subprocess, 'run', side_effect=FileNotFoundError), \
                self.assertRaisesRegex(RuntimeError, 'poppler-utils'):
            read_source('script.pdf')

    def test_a_text_file_is_read_as_written(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 's01e01.txt'
            path.write_text('— Да.\n', encoding='utf-8')
            self.assertEqual(read_source(path), '— Да.\n')
