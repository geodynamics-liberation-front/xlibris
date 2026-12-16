"""Abbreviating journal titles, so imports don't ask for them"""
import unittest

from .test_import import LibraryTest
import xlibris.command as cmd
from xlibris.abbrev import abbreviate

JELLINEK = '10.1038/nature09828'
SHARED_ISSUE = '10.1038/nature09839'
GJI = '10.1046/j.1365-246X.1998.00521.x'


class AbbreviateTests(unittest.TestCase):
    def check(self, cases):
        for title, expected in cases:
            self.assertEqual(abbreviate(title), expected, title)

    def test_initials_of_the_main_words(self):
        self.check([
            ('Physics of the Earth and Planetary Interiors', 'PEPI'),
            ('Earth and Planetary Science Letters', 'EPSL'),
            ('Geophysical Research Letters', 'GRL'),
            ('Geophysical Journal International', 'GJI'),
            ('Proceedings of the National Academy of Sciences', 'PNAS'),
            ('Earth-Science Reviews', 'ESR'),
            ('Geochimica et Cosmochimica Acta', 'GCA'),
            ('Geochemistry, Geophysics, Geosystems', 'GGG'),
        ])

    def test_one_word(self):
        self.check([('Science', 'Sci'), ('Nature', 'Nat'), ('Geology', 'Geo')])

    def test_two_words(self):
        self.check([('Nature Geoscience', 'NatGeo'), ('Radio Science', 'RadSci'),
                    ('Journal of Glaciology', 'JoG'), ('Bulletin of Volcanology', 'BoV')])

    def test_section_after_a_colon_is_left_out(self):
        self.check([('Journal of Geophysical Research: Solid Earth', 'JGR'),
                    ('Journal of Geophysical Research: Planets', 'JGR')])

    def test_section_letter_is_kept(self):
        self.check([('Philosophical Transactions of the Royal Society A', 'PTRSA'),
                    ('Journal of the Optical Society of America A', 'JOSAA')])

    def test_acronyms_accents_and_brackets(self):
        self.check([('IEEE Transactions on Antennas and Propagation', 'IEEETAP'),
                    ('Zeitschrift für Geophysik', 'ZfG'),
                    ('Geophysical Research Letters (Online)', 'GRL'),
                    ('Journal of Non-Newtonian Fluid Mechanics', 'JNNFM')])

    def test_long_titles_are_cut(self):
        self.assertEqual(len(abbreviate('One Two Three Four Five Six Seven Eight Nine Ten')), 8)

    def test_no_title(self):
        self.check([('', 'J'), (None, 'J'), ('The', 'J')])

    def test_taken_abbreviations_are_made_longer(self):
        for title, taken, expected in [
                ('Geoderma', ['Geo'], 'Geod'),
                ('Geology', ['Geo', 'Geod'], 'Geol'),
                ('Nature Geoscience', ['NatGeo'], 'NatGeos'),
                ('Journal of Glaciology', ['JoG'], 'JoGl'),
                ('Physics of the Earth and Planetary Interiors', ['PEPI'], 'PEPIn'),
                ('Geochemistry, Geophysics, Geosystems', ['GGG'], 'GGGe'),
                # Case is ignored
                ('Geology', ['geo'], 'Geol'),
                # Other journals' abbreviations change nothing
                ('Geology', ['Sci', 'NatGeo', '', None], 'Geo')]:
            self.assertEqual(abbreviate(title, taken), expected, (title, taken))

    def test_a_number_when_nothing_longer_is_free(self):
        self.assertEqual(abbreviate('Nature', ['Nat', 'Natu', 'Natur', 'Nature']), 'Nat2')
        self.assertEqual(abbreviate('Nature', ['Nat', 'Natu', 'Natur', 'Nature', 'nat2']), 'Nat3')
        self.assertEqual(abbreviate('IEEE', ['IEEE']), 'IEEE2')
        self.assertEqual(abbreviate('', ['J']), 'J2')


class ImportTests(LibraryTest):
    def setUp(self):
        LibraryTest.setUp(self)
        # The library's own rule, as with a settings file that has none
        del self.settings.abbreviate_journal

    def journal_abbreviations(self):
        return dict(self.query('SELECT title, abbreviation FROM journal'))

    def test_imports_without_asking(self):
        filenames = self.import_dois([JELLINEK, GJI])
        self.assertEqual(cmd._interaction.reads, 0)
        self.assertEqual(self.journal_abbreviations(),
                         {'Nature': 'Nat', 'Geophysical Journal International': 'GJI'})
        self.assertIn('-Nat-2011-', filenames[JELLINEK])
        self.assertIn('-GJI-1998-', filenames[GJI])
        self.assertIn('Abbreviated "Nature" as Nat', cmd._interaction.out.getvalue())

    def test_a_known_journal_keeps_its_abbreviation(self):
        self.import_dois([JELLINEK])
        cmd.edit(self.query(
            "SELECT filename FROM article")[0][0], ['abbreviation=Nature'])
        filenames = self.import_dois([SHARED_ISSUE])
        self.assertIn('-Nature-', filenames[SHARED_ISSUE])
        self.assertEqual(self.count('journal'), 1)

    def test_a_new_journal_gets_an_abbreviation_of_its_own(self):
        self.import_dois([JELLINEK])
        cmd.edit(self.query("SELECT filename FROM article")[0][0], ['abbreviation=GJI'])
        filenames = self.import_dois([GJI])
        self.assertEqual(self.journal_abbreviations(),
                         {'Nature': 'GJI', 'Geophysical Journal International': 'GJIn'})
        self.assertIn('-GJIn-1998-', filenames[GJI])

    def test_a_rule_from_the_settings_may_repeat_one(self):
        # A rule of your own is used as it is
        self.settings.abbreviate_journal = lambda title: 'X'
        self.import_dois([JELLINEK, GJI])
        self.assertEqual(set(self.journal_abbreviations().values()), {'X'})

    def test_a_rule_from_the_settings(self):
        self.settings.abbreviate_journal = lambda title: title.upper()[:4]
        filenames = self.import_dois([GJI])
        self.assertIn('-GEOP-1998-', filenames[GJI])


class RepeatedISSNTests(LibraryTest):
    def test_one_issn_as_print_and_electronic(self):
        # G3 gives 1525-2027 as both; storing it twice failed the import
        filenames = self.import_dois(['10.1029/2001GC000171'])
        self.assertEqual(self.count('article'), 1)
        self.assertEqual(self.query('SELECT number FROM issn'), [('15252027',)])
        self.assertIn('Becker', filenames['10.1029/2001GC000171'])
