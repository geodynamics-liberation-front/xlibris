"""Reading CrossRef unixref XML, using captured responses."""
import unittest

from . import fixtures

# Taken from the captured XML, read independently of xlibris
ARTICLES = {
    '10.1146/annurev.earth.36.031207.124326': dict(
        title='Rheology of the Lower Crust and Upper Mantle: Evidence from Rock '
              'Mechanics, Geodesy, and Field Observations',
        authors=[('Roland', 'Bürgmann'), ('Georg', 'Dresen')],
        journal='Annual Review of Earth and Planetary Sciences',
        issn={'print': '00846597', 'electronic': '15454495'},
        volume='36', issue='1', pages=(531, 567), year='2008'),
    '10.1038/nature09828': dict(
        title='Seismic tremors and magma wagging during explosive volcanism',
        authors=[('A. Mark', 'Jellinek'), ('David', 'Bercovici')],
        journal='Nature',
        issn={'print': '00280836', 'electronic': '14764687'},
        volume='470', issue='7335', pages=(522, 525), year='2011'),
    '10.1007/s11068-008-9033-8': dict(
        title='Development of microscopic systems for high-speed dual-excitation '
              'ratiometric Ca2+ imaging',
        authors=[('Takashi', 'Fukano'), ('Satoshi', 'Shimozono'), ('Atsushi', 'Miyawaki')],
        journal='Brain Cell Biology',
        issn={'print': '15597105', 'electronic': '15597113'},
        volume='36', issue='1-4', pages=(43, 52), year='2008'),
    '10.1126/science.244.4907.950': dict(
        title="Three-Dimensional Spherical Models of Convection in the Earth's Mantle",
        authors=[('Dave', 'Bercovici'), ('Gerald', 'Schubert'), ('Gary A.', 'Glatzmaier')],
        journal='Science',
        issn={'print': '00368075', 'electronic': '10959203'},
        volume='244', issue='4907', pages=(950, 955), year='1989'),
    '10.1038/nature09839': dict(
        title='Extended megadroughts in the southwestern United States during '
              'Pleistocene interglacials',
        authors=[('Peter J.', 'Fawcett'), ('Josef P.', 'Werne'), ('R. Scott', 'Anderson'),
                 ('Jeffrey M.', 'Heikoop'), ('Erik T.', 'Brown'), ('Melissa A.', 'Berke'),
                 ('Susan J.', 'Smith'), ('Fraser', 'Goff'), ('Linda', 'Donohoo-Hurley'),
                 ('Luz M.', 'Cisneros-Dozal'), ('Stefan', 'Schouten'),
                 ('Jaap S.', 'Sinninghe Damsté'), ('Yongsong', 'Huang'), ('Jaime', 'Toney'),
                 ('Julianna', 'Fessenden'), ('Giday', 'WoldeGabriel'), ('Viorel', 'Atudorei'),
                 ('John W.', 'Geissman'), ('Craig D.', 'Allen')],
        journal='Nature',
        issn={'print': '00280836', 'electronic': '14764687'},
        volume='470', issue='7335', pages=(518, 521), year='2011'),
    '10.1038/nature12037': dict(
        title='Visualization of an endogenous retinoic acid gradient across '
              'embryonic development',
        authors=[('Satoshi', 'Shimozono'), ('Tadahiro', 'Iimura'), ('Tetsuya', 'Kitaguchi'),
                 ('Shin-ichi', 'Higashijima'), ('Atsushi', 'Miyawaki')],
        journal='Nature',
        issn={'print': '00280836', 'electronic': '14764687'},
        volume='496', issue='7445', pages=(363, 366), year='2013'),
}

BOOK_CHAPTER = '10.1016/S0091-679X(08)85016-9'


class ParseTests(unittest.TestCase):
    def assertArticle(self, doi, expected):
        a = fixtures.parse_fixture(doi)
        self.assertEqual(a.doi, doi)
        self.assertEqual(a.title, expected['title'])
        self.assertEqual([(au.given_name, au.surname) for au in a.authors], expected['authors'])
        self.assertEqual(a.issue.journal.title, expected['journal'])
        self.assertEqual(dict(a.issue.journal.issn), expected['issn'])
        self.assertEqual((a.issue.volume, a.issue.issue), (expected['volume'], expected['issue']))
        self.assertEqual((a.first_page, a.last_page), expected['pages'])
        self.assertEqual(a.get_publication_year(), expected['year'])
        self.assertTrue(a.url.startswith('http'))

    def test_journal_articles(self):
        for doi, expected in ARTICLES.items():
            with self.subTest(doi=doi):
                self.assertArticle(doi, expected)

    def test_every_capture_is_covered(self):
        self.assertEqual(set(fixtures.captured_dois()), set(ARTICLES) | {BOOK_CHAPTER})

    # Book chapters have no <journal> and, here, no contributors.
    # parse_doi_xml assumes both, so the chapter cannot be read.
    @unittest.expectedFailure
    def test_book_chapter(self):
        a = fixtures.parse_fixture(BOOK_CHAPTER)
        self.assertEqual(a.title, 'Engineering FRET Constructs Using CFP and YFP')
        self.assertEqual((a.first_page, a.last_page), (381, 393))

    def test_unknown_doi(self):
        import xlibris.crossref as crossref
        self.assertIsNone(crossref.parse_unixref(
            '<?xml version="1.0"?><doi_records><doi_record><crossref>'
            '<error>doi:10.9999/none not found in CrossRef</error>'
            '</crossref></doi_record></doi_records>'))
