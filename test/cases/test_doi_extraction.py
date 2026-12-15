"""Finding the DOI in a PDF's text, in each of the ways papers print it."""
import os
import shutil
import unittest

from . import fixtures
import xlibris.default_settings  # noqa: F401  sets pdftotext as the PDF reader
import xlibris.doi as doi
import xlibris.pdf as xpdf

PDF_DOIS = {
    'article_10.prefix.pdf': '10.1146/annurev.earth.36.031207.124326',
    'article_doi_prefix.pdf': '10.1038/nature09828',
    'article_dx.doi.org_prefix.pdf': '10.1007/s11068-008-9033-8',
    'book.pdf': '10.1016/S0091-679X(08)85016-9',
    'duplicate_author.pdf': '10.1126/science.244.4907.950',
    'duplicate_issue.pdf': '10.1038/nature09839',
    'duplicate_journal.pdf': '10.1038/nature12037',
}


@unittest.skipUnless(shutil.which('pdftotext'), 'pdftotext is not installed')
class PdfTests(unittest.TestCase):
    def test_each_pdf_yields_exactly_its_doi(self):
        for pdf, expected in PDF_DOIS.items():
            with self.subTest(pdf=pdf):
                self.assertEqual(xpdf.get_doi_from_pdf(os.path.join(fixtures.PDF_DIR, pdf)),
                                 [expected])


class StringTests(unittest.TestCase):
    def test_formats(self):
        cases = {
            'see 10.1038/nature09828 for details': ['10.1038/nature09828'],
            'doi:10.1038/nature09828': ['10.1038/nature09828'],
            'DOI: 10.1038/nature09828': ['10.1038/nature09828'],
            'http://dx.doi.org/10.1007/s11068-008-9033-8': ['10.1007/s11068-008-9033-8'],
            'https://doi.org/10.1038/nature09828': ['10.1038/nature09828'],
            'no identifier here': [],
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(doi.doi_from_string(text), expected)

    def test_trailing_punctuation_is_removed(self):
        cases = {
            'published as doi:10.1038/nature09828.': '10.1038/nature09828',
            '(doi:10.1038/nature09828)': '10.1038/nature09828',
            'doi:10.1038/nature09828; doi:10.1038/nature09839': '10.1038/nature09828',
            '<a href="#">10.1038/nature09828</a>': '10.1038/nature09828',
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(doi.doi_from_string(text)[0], expected)

    def test_parentheses_inside_a_doi_are_kept(self):
        self.assertEqual(doi.doi_from_string('DOI: 10.1016/S0091-679X(08)85016-9'),
                         ['10.1016/S0091-679X(08)85016-9'])
