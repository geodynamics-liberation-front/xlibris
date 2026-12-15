"""
Finding articles by Elsevier PII (issue #5), with CrossRef answered from the
captured responses.
"""
import json
import os
import shutil
import unittest

from . import fixtures
from .test_import import LibraryTest
import xlibris.command as cmd
import xlibris.pdf as xpdf
import xlibris.pii as pii

# From issue #5, with their DOIs as CrossRef records them.  The newer DOI
# can't be built from its PII; the 1993 PII has no 'S' and checks with a 'Z'.
KING = ('S0031920101002187', '10.1016/S0031-9201(01)00218-7')
DVORKIN = ('004019519390087Z', '10.1016/0040-1951(93)90087-Z')
FARRINGTON = ('S0040195109005678', '10.1016/j.tecto.2009.10.008')
# CrossRef records no PII for this chapter, but its DOI is built from it
CHAPTER = ('S0091679X08850169', '10.1016/S0091-679X(08)85016-9')


class PiiTests(unittest.TestCase):
    def test_normalize(self):
        cases = {
            'S0031920101002187': 'S0031920101002187',
            'S0031-9201(01)00218-7': 'S0031920101002187',
            's0031-9201(01)00218-7': 'S0031920101002187',
            '0040-1951(93)90087-Z': '004019519390087Z',
            '004019519390087z': '004019519390087Z',
            'S0091679X08850169': 'S0091679X08850169',
            ' S0031920101002187 ': 'S0031920101002187',
            # Not PIIs
            '10.1016/S0031-9201(01)00218-7': None,
            'S003192010100218': None,
            '12345': None,
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(pii.normalize(text), expected)

    def test_labelled_in_text(self):
        cases = {
            'PII: S0031-9201(01)00218-7': ['S0031920101002187'],
            'PII S0031920101002187': ['S0031920101002187'],
            'pii:0040-1951(93)90087-Z': ['004019519390087Z'],
            # Unlabelled numbers are not taken for PIIs
            'Grant 0040195193900871 and S0031-9201(01)00218-7': [],
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(pii.pii_from_string(text), expected)

    def test_in_urls(self):
        cases = {
            'https://www.sciencedirect.com/science/article/pii/S0040195109005678': ['S0040195109005678'],
            'https://www.sciencedirect.com/science/article/abs/pii/S0031920101002187?via%3Dihub':
                ['S0031920101002187'],
            'https://linkinghub.elsevier.com/retrieve/pii/S0091679X08850169': ['S0091679X08850169'],
            'https://www.sciencedirect.com/science/article/pii/004019519390087Z': ['004019519390087Z'],
            'https://doi.org/10.1038/nature09828': [],
        }
        for url, expected in cases.items():
            with self.subTest(url=url):
                self.assertEqual(pii.pii_from_url(url), expected)

    def test_elsevier_doi(self):
        self.assertEqual(pii.elsevier_doi('S0031920101002187'), KING[1])
        self.assertEqual(pii.elsevier_doi('004019519390087Z'), DVORKIN[1])
        self.assertEqual(pii.elsevier_doi('S0091679X08850169'), CHAPTER[1])

    def test_captured_lookups_list_the_doi(self):
        # Read independently of xlibris, for the PIIs CrossRef records
        for p, d in (KING, DVORKIN, FARRINGTON):
            with self.subTest(pii=p), open(fixtures.alternative_id_path(p), encoding='utf-8') as f:
                found = [i['DOI'].lower() for i in json.load(f)['message']['items']]
                self.assertEqual(found, [d.lower()])


class DoisForPiiTests(unittest.TestCase):
    def test_from_crossref(self):
        with fixtures.offline_crossref():
            for p, d in (KING, DVORKIN, FARRINGTON):
                with self.subTest(pii=p):
                    self.assertEqual([x.lower() for x in cmd.dois_for_pii(p)], [d.lower()])

    def test_built_from_the_pii_when_crossref_has_no_record(self):
        with fixtures.offline_crossref():
            self.assertEqual(cmd.dois_for_pii(CHAPTER[0]), [CHAPTER[1]])

    def test_punctuated_pii(self):
        with fixtures.offline_crossref():
            self.assertEqual([x.lower() for x in cmd.dois_for_pii('S0031-9201(01)00218-7')],
                             [KING[1].lower()])

    def test_unknown(self):
        with fixtures.offline_crossref():
            # No capture means the lookup failed, and the built DOI is unknown
            self.assertEqual(cmd.dois_for_pii('S9999999999999999'), [])
            self.assertEqual(cmd.dois_for_pii('not a pii'), [])


class ImportByPiiTests(LibraryTest):
    def setUp(self):
        LibraryTest.setUp(self)
        patch, self.web = fixtures.fake_web()
        patch.start()
        self.addCleanup(patch.stop)

    def imported(self):
        return [d for (d,) in self.query('SELECT doi FROM article')]

    def test_import_pii(self):
        cmd.import_pii(FARRINGTON[0])
        self.assertEqual(self.imported(), [FARRINGTON[1]])

    def test_unknown_pii(self):
        cmd.import_pii('S9999999999999999')
        self.assertEqual(self.imported(), [])
        self.assertIn('No DOI found for PII S9999999999999999', cmd._interaction.out.getvalue())

    def test_sciencedirect_url_needs_no_page(self):
        # ScienceDirect blocks scripts, as FakeWeb does for every page here:
        # the metadata comes from the PII, and the PDF is a proxy
        url = 'https://www.sciencedirect.com/science/article/pii/S0040195109005678'
        cmd.import_url(url)
        self.assertEqual(self.imported(), [FARRINGTON[1]])
        self.assertNotIn('Unable to read', cmd._interaction.out.getvalue())

    @unittest.skipUnless(shutil.which('pdftotext'), 'pdftotext is not installed')
    def test_pdf_with_a_pii_and_no_doi(self):
        pdf = os.path.join(fixtures.PDF_DIR, 'article_pii.pdf')
        self.assertEqual(xpdf.get_doi_from_pdf(pdf), [])
        self.assertEqual(xpdf.get_pii_from_pdf(pdf), [KING[0]])
        cmd.import_file(pdf)
        self.assertEqual(self.imported(), [KING[1]])
