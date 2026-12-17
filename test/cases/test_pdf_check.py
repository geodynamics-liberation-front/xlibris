"""
The check of the details given for a PDF against it: surnames with
affiliation marks, pages past cover sheets and blank pages, and the
operator's confirmation when the check is wrong.
"""
import argparse
import io
import os
import shutil
import subprocess
import unittest
from unittest import mock

from . import fixtures
from .test_agent_import import AgentTest, load_script, PROXY_DOI
from .test_versions import EGUSPHERE
import xlibris.command as cmd
import xlibris.lookup as lookup
import xlibris.nodoi as nodoi
import xlibris.pdf as xpdf

PROXY_TITLE = 'Seismic tremors and magma wagging during explosive volcanism'
NOTICE = ['INFORMATION TO USERS',
          'This manuscript has been reproduced from the microfilm master. UMI films the text',
          'directly from the original or copy submitted. Thus, some thesis and dissertation copies',
          'are in typewriter face, while others may be from any type of computer printer.']
PREFACE = ['Preface',
           'This report was conceived at a workshop on computational geophysics held in March 2009,',
           'and initiated at the request of the geodynamics community, which met to set out the',
           'outstanding problems of the field and the research opportunities they open.']


class SurnameTests(unittest.TestCase):
    def test_marks_after_a_surname(self):
        for text in ['Mikito Furuichi1∗ , Takashi Nakagawa1', '*Mikito Furuichi1, Takashi Nakagawa1',
                     'M. Furuichi1,2 and T. Nakagawa3', 'M. Furuichia, T. Nakagawab',
                     'M. Furuichi¹, T. Nakagawa²', 'M. Furuichi† T. Nakagawa‡',
                     'Furuichi*, Nakagawa#', 'Masanori Furuichi[1]; Takashi Nakagawa[2]',
                     '1Furuichi and 2Nakagawa']:
            self.assertTrue(lookup.surname_in_text('Furuichi', text), text)
            self.assertTrue(lookup.surname_in_text('Nakagawa', text), text)

    def test_not_inside_a_longer_word(self):
        self.assertFalse(lookup.surname_in_text('Smith', 'J. Smithson'))
        self.assertFalse(lookup.surname_in_text('Lee', 'Leeds University'))
        self.assertFalse(lookup.surname_in_text('Ann', 'Annals of Geophysics'))
        self.assertFalse(lookup.surname_in_text('Olson', 'Nolson'))

    def test_several_words_and_accents(self):
        self.assertTrue(lookup.surname_in_text('van der Hilst', 'R. D. van der Hilst²'))
        self.assertTrue(lookup.surname_in_text('van der Hilst', 'Hilst, R. D. van der'))
        self.assertTrue(lookup.surname_in_text('Rüpke', 'Lars H. Rüpke1'))

    def test_a_retitled_preprint_uses_the_same_matching(self):
        with fixtures.offline_crossref():
            article = cmd.article_for_doi(EGUSPHERE)
        text = 'A. Gray1, P. J. Tackley2,3 and T. V. Gerya1*'
        self.assertEqual([a.surname for a in article.authors], ['Gray', 'Tackley', 'Gerya'])
        self.assertTrue(cmd.retitled_preprint(article, text))


def pages_pdf(directory, pages, name='doc.pdf'):
    """A PDF of several pages, each a list of lines; [] is a blank page"""
    parts = []
    for lines in pages:
        parts.append(xpdf.simple_pdf(lines or [' ']))
    path = os.path.join(directory, name)
    try:
        subprocess.run(['pdfunite'] + parts + [path], check=True, capture_output=True)
    finally:
        for p in parts:
            os.unlink(p)
    return path


class CheckTest(AgentTest):
    def pdf(self, pages, name='doc.pdf'):
        return pages_pdf(self.settings.download_dir, pages, name)

    def errors(self):
        return self.output()


class PagesTests(CheckTest):
    def test_past_a_notice_and_a_blank_page(self):
        path = self.pdf([NOTICE, [], [PROXY_TITLE, 'Jellinek, A. Mark, Ph.D.']])
        pages = xpdf.check_pages(path)
        self.assertEqual([n for n, _ in pages.title_pages], [3])
        self.assertIn('after skipping page 1 (a notice), page 2 (blank)', pages.describe())
        cmd.import_file(path, PROXY_DOI)
        self.assertEqual(self.dois(), [PROXY_DOI])

    def test_the_title_is_not_looked_for_past_two_pages(self):
        # A title on a third page is likely a reference: the PDF is another paper
        path = self.pdf([['An unrelated paper about the mantle, with enough words on it to read'],
                         PREFACE, ['References', PROXY_TITLE]])
        cmd.import_file(path, PROXY_DOI)
        self.assertEqual(self.dois(), [])
        self.assertIn('Of its pages, the title was looked for on pages 1, 2 and the authors on '
                      'pages 1, 2, 3', self.output())

    def test_an_editor_closing_a_preface_on_page_3(self):
        path = self.pdf([['Grand Challenges in Geodynamics',
                          'Outstanding geodynamics problems and emerging research opportunities'],
                         PREFACE, ['Geodynamics Grand Challenges Writing Group', 'Peter Olson (editor)']])
        stored = nodoi.import_document(path, 'report', 'Grand Challenges in Geodynamics', ['Olson, Peter'],
                                       '2010', container='Geodynamics Grand Challenges Writing Group')
        self.assertIsNotNone(stored, self.output())

    def test_a_refusal_says_which_pages_were_read(self):
        path = self.pdf([['Something else entirely, by someone else, with enough words to read']])
        self.assertIsNone(nodoi.import_document(path, 'report', 'Grand Challenges in Geodynamics',
                                                ['Olson, Peter'], '2010', container='A group'))
        self.assertIn('of its pages, the title was looked for on page 1 and the authors on page 1',
                      self.output())

    def test_an_abstract_with_marks(self):
        path = self.pdf([['STT59-P06', 'Numerical tests on hypothetical primitive origins in a growing planet',
                          'Mikito Furuichi1* , Takashi Nakagawa1', '1JAMSTEC']])
        stored = nodoi.import_document(path, 'abstract', 'Numerical tests on hypothetical primitive '
                                       'origins in a growing planet', ['Furuichi, Mikito', 'Nakagawa, Takashi'],
                                       '2016', container='JpGU Meeting 2016')
        self.assertIsNotNone(stored, self.output())

    def test_a_title_spaced_differently(self):
        self.assertTrue(lookup.title_in_text(
            'Three-dimensional models of mantle convection : influence of phase transitions',
            'Three-dimensional models of mantle convection: Influence of\nphase transitions'))


class ConfirmedByTests(CheckTest):
    def other_pdf(self):
        return self.pdf([['A scan whose text does not show its title or its authors at all, '
                          'only some words about mantle convection']], 'scan.pdf')

    def test_a_doi_import_confirmed(self):
        cmd.import_tags = ('imp',)
        cmd.import_file(self.other_pdf(), PROXY_DOI, confirmed_by='The Operator')
        self.assertEqual(self.dois(), [PROXY_DOI])
        [c] = self.settings.store.db.get_confirmations()
        self.assertEqual(c['confirmed_by'], 'The Operator')
        self.assertIn("the title '%s' was not found" % PROXY_TITLE, c['check_said'])
        self.assertIn('Not checked against the PDF: The Operator confirmed', self.output())
        out = io.StringIO()
        with mock.patch('sys.stdout', out):
            load_script().confirmed(argparse.Namespace(json=False))
        self.assertIn('confirmed by The Operator', out.getvalue())
        self.assertIn('1 entry confirmed by hand', out.getvalue())

    def test_not_without_it(self):
        cmd.import_file(self.other_pdf(), PROXY_DOI)
        self.assertEqual(self.dois(), [])
        self.assertEqual(self.settings.store.db.get_confirmations(), [])

    def test_nothing_is_recorded_when_the_check_passes(self):
        path = self.pdf([[PROXY_TITLE, 'A. Mark Jellinek']])
        cmd.import_file(path, PROXY_DOI, confirmed_by='The Operator')
        self.assertEqual(self.dois(), [PROXY_DOI])
        self.assertEqual(self.settings.store.db.get_confirmations(), [])

    def test_a_manuscript_confirmed(self):
        cmd.import_manuscript(self.other_pdf(), PROXY_DOI, confirmed_by='The Operator')
        self.assertEqual(self.query("SELECT count(*) FROM article WHERE type='manuscript'"), [(1,)])
        self.assertEqual(len(self.settings.store.db.get_confirmations()), 1)

    def test_a_document_without_a_doi_confirmed(self):
        stored = nodoi.import_document(self.other_pdf(), 'report', 'Grand Challenges in Geodynamics',
                                       ['Olson, Peter'], '2010', container='A group',
                                       confirmed_by='The Operator')
        self.assertIsNotNone(stored, self.output())
        [c] = self.settings.store.db.get_confirmations()
        self.assertEqual(c['article_id'], stored.id)
        self.assertIn("it does not show the title 'Grand Challenges in Geodynamics' or any of its authors",
                      c['check_said'])

    def test_removed_with_its_entry(self):
        cmd.import_file(self.other_pdf(), PROXY_DOI, confirmed_by='The Operator')
        cmd.remove([self.settings.store.get_article_by_doi(PROXY_DOI).filename])
        self.assertEqual(self.settings.store.db.get_confirmations(), [])

    def test_the_command_line(self):
        script = load_script()
        path = self.other_pdf()

        def run(**kw):
            args = dict(source=[path], method='guess', tags=None, doi=None, manuscript_of=None,
                        pdf_title=None, doi_printed=False, no_doi=None, confirmed_by=None)
            args.update(kw)
            try:
                with mock.patch('sys.stderr', io.StringIO()), mock.patch('sys.stdout', io.StringIO()):
                    script.import_document(argparse.Namespace(**args))
            except SystemExit as e:
                return e.code
            return 0
        # Only for one PDF, with a DOI or details given
        self.assertEqual(run(confirmed_by='The Operator'), 2)
        self.assertEqual(run(doi=PROXY_DOI), 1)
        self.assertEqual(run(doi=PROXY_DOI, confirmed_by='The Operator'), 0)
        self.assertEqual(self.dois(), [PROXY_DOI])

    def test_the_guidance_keeps_it_for_the_operator(self):
        import xlibris
        with open(os.path.join(os.path.dirname(xlibris.__file__), 'agent_guidance.md'), encoding='utf-8') as f:
            text = f.read()
        self.assertIn('never give it\n  unless the operator has named the file', text)


if not shutil.which('pdfunite'):
    PagesTests = unittest.skip('pdfunite is not installed')(PagesTests)
