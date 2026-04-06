"""Archivist: latin display names and mentioned chapters."""
import unittest


class LatinNameTests(unittest.TestCase):
    def test_romanizes_cyrillic_words_keeps_latin_ones(self):
        from lib.studio.bible.ref_names import latin_name, ref_key
        for src, out in [('Торюмон-Рэйден', 'Toryumon-Reyden'), ('Торюмон-House-Garden', 'Toryumon-House-Garden'),
                         ('Хонган-дзи-Ruins', 'Hongan-Dzi-Ruins'), ('NKVD-Office', 'NKVD-Office'),
                         ('Ёсида Сёин', 'Yosida-Syoin'), ('Kennō', 'Kenno'), ('Рёма-Ōsaka', 'Ryoma-Osaka')]:
            self.assertEqual(latin_name(src), out)
            self.assertEqual(ref_key(out), ref_key(src))

    def test_accented_latin_folds_instead_of_dropping(self):
        from lib.studio.bible.ref_names import ref_key
        self.assertEqual(ref_key('Kennō'), 'kenno')
        self.assertEqual(ref_key('Café-Müller'), 'cafe-muller')
        self.assertEqual(ref_key('Йошида'), 'yoshida')


class MentionedChaptersTests(unittest.TestCase):
    def test_a_named_entity_without_facts_gets_the_chapters_that_name_it(self):
        """Billionaire: 'Водитель Михаил' had no facts, so no chapters; casting and the screenplay never saw him."""
        from lib.studio.bible.bible_query import mentioned_chapters
        e = {'aliases': ['Михаил', 'Водитель Михаил']}
        texts = {'s01e001': 'Михаил молча кивнул.', 's01e002': 'Миша вёл машину.', 's01e003': 'Михаила не было.'}
        self.assertEqual(mentioned_chapters(e, texts, list(texts)), ['s01e001'])
