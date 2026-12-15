"""
Finding articles by title (issue #6), with CrossRef answered from the
captured searches.
"""
import json
import os
import unittest
from unittest import mock

from . import fixtures
from .test_import import LibraryTest
import xlibris.command as cmd
import xlibris.lookup as lookup
import xlibris.pdf as xpdf

# The example from issue #6
MORESI_TITLE = ('Mantle convection with a brittle lithosphere: thoughts on the global '
                'tectonic styles of the Earth and Venus')
MORESI = '10.1046/j.1365-246X.1998.00521.x'
# The title from the PDF metadata in issue #8, which differs from the real one
SCHUBERT_TITLE = ('Mantle dynamics in Mars and Venus Influence of an immobile lithosphere '
                  'on threedimensional mantle convection')
SCHUBERT = '10.1029/JB095iB09p14105'


def lower(dois):
    return [d.lower() for d in dois]


class TitleSearchTests(unittest.TestCase):
    def test_captured_searches_find_the_paper_first(self):
        # Read independently of xlibris
        for title, doi in ((MORESI_TITLE, MORESI), (SCHUBERT_TITLE, SCHUBERT)):
            with self.subTest(title=title):
                items = json.loads(fixtures.captured_searches()[title])['message']['items']
                self.assertEqual(items[0]['DOI'].lower(), doi.lower())

    def test_dois_for_title_keeps_crossref_order(self):
        with fixtures.offline_crossref():
            dois = lookup.dois_for_title(MORESI_TITLE)
        self.assertEqual(len(dois), lookup.TITLE_MATCHES)
        self.assertEqual(dois[0].lower(), MORESI.lower())
        # The Schubert paper is a weaker match for this title
        self.assertIn(SCHUBERT.lower(), lower(dois[1:]))

    def test_failed_search(self):
        with fixtures.offline_crossref():
            self.assertEqual(lookup.dois_for_title('a search that was never captured'), [])

    def test_what_counts_as_a_title(self):
        self.assertTrue(lookup.is_title(MORESI_TITLE))
        self.assertTrue(lookup.is_title('Narrow subducting slabs'))
        for answer in ('y', 'yes please', ''):
            with self.subTest(answer=answer):
                self.assertFalse(lookup.is_title(answer))


class ImportByTitleTests(LibraryTest):
    def setUp(self):
        LibraryTest.setUp(self)
        patch, self.web = fixtures.fake_web()
        patch.start()
        self.addCleanup(patch.stop)
        self.settings.prompt_doi = True

    def imported(self):
        return [d for (d,) in self.query('SELECT doi FROM article')]

    def answer(self, doi):
        cmd._interaction = fixtures.QuietInteraction(doi=doi)

    def test_best_match_is_offered_first(self):
        # [Enter] at the selection takes the first
        cmd.import_title(MORESI_TITLE)
        self.assertEqual(self.imported(), [MORESI])
        out = cmd._interaction.out.getvalue()
        # Only the matches CrossRef has records for are offered: here the two captured
        self.assertIn("[  0] %s" % MORESI, out)
        self.assertIn("[  1] %s" % SCHUBERT, out)

    def test_another_match_can_be_chosen(self):
        self.answer('1')
        cmd.import_title(MORESI_TITLE)
        self.assertEqual(self.imported(), [SCHUBERT])

    def test_skipping(self):
        self.answer('s')
        cmd.import_title(MORESI_TITLE)
        self.assertEqual(self.imported(), [])

    def test_no_match(self):
        cmd.import_title('a search that was never captured')
        self.assertEqual(self.imported(), [])
        self.assertIn("No article found titled 'a search that was never captured'",
                      cmd._interaction.out.getvalue())

    def test_title_typed_for_a_pdf_without_a_doi(self):
        # A PDF in which nothing is found: the title is typed at the prompt,
        # then [Enter] takes the best match
        pdf = os.path.join(fixtures.PDF_DIR, 'article_pii.pdf')
        answers = iter([SCHUBERT_TITLE, ''])
        cmd._interaction.read = lambda prompt='': next(answers) if prompt.startswith('DOI') else 'J'
        with mock.patch.object(xpdf, 'get_doi_from_pdf', return_value=[]), \
                mock.patch.object(xpdf, 'get_pii_from_pdf', return_value=[]):
            cmd.import_file(pdf)
        self.assertEqual(self.imported(), [SCHUBERT])

    def test_pii_typed_at_the_prompt(self):
        answers = iter(['S0040195109005678'])
        cmd._interaction.read = lambda prompt='': next(answers)
        article = cmd._interaction.no_doi('somewhere')
        self.assertEqual(article.doi, '10.1016/j.tecto.2009.10.008')

    def test_short_answer_is_not_searched(self):
        answers = iter(['y', ''])
        cmd._interaction.read = lambda prompt='': next(answers)
        self.assertIsNone(cmd._interaction.no_doi('somewhere'))
        self.assertIn("'y' is not a DOI, PII or title", cmd._interaction.out.getvalue())
