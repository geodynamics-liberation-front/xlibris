"""
The check of the details given for a PDF against it: surnames with
affiliation marks, pages past cover sheets and blank pages, and the
operator's confirmation when the check is wrong.
"""
import argparse
import io
import json
import os
import shutil
import subprocess
import unittest
from unittest import mock

from .test_agent_import import AgentTest, load_script, PROXY_DOI
import xlibris.check as xcheck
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
    """Marks printed against a name, at the default threshold"""
    def found(self, surname, text):
        return xcheck.surname_score(surname, [(1, text)]).score >= xcheck.AUTHOR_MATCH

    def test_marks_after_a_surname(self):
        for text in ['Mikito Furuichi1\u2217 , Takashi Nakagawa1', '*Mikito Furuichi1, Takashi Nakagawa1',
                     'M. Furuichi1,2 and T. Nakagawa3', 'M. Furuichia, T. Nakagawab',
                     'M. Furuichi\u00b9, T. Nakagawa\u00b2', 'M. Furuichi\u2020 T. Nakagawa\u2021',
                     'Furuichi*, Nakagawa#', 'Masanori Furuichi[1]; Takashi Nakagawa[2]',
                     '1Furuichi and 2Nakagawa']:
            self.assertTrue(self.found('Furuichi', text), text)
            self.assertTrue(self.found('Nakagawa', text), text)

    def test_a_letter_mark_is_not_stripped(self):
        # A long name passes with it as one wrong letter; a short one must not,
        # or 'Li' would be found in 'lid'
        self.assertFalse(self.found('Kay', 'B. Kayb'))

    def test_not_inside_a_longer_word(self):
        for name, text in (('Smith', 'J. Smithson'), ('Lee', 'Leeds University'),
                           ('Ann', 'Annals of Geophysics'), ('Olson', 'Nolson'), ('Li', 'Lithosphere and climate')):
            self.assertFalse(self.found(name, text), name)

    def test_several_words_and_accents(self):
        self.assertTrue(self.found('van der Hilst', 'R. D. van der Hilst\u00b2'))
        self.assertTrue(self.found('R\u00fcpke', 'Lars H. R\u00fcpke1'))
        self.assertTrue(self.found('Padr\u00f3n-Navarta', 'Padron Navarta, J. A. and D. ARCAY'))
        self.assertTrue(self.found('Arcay', 'Padron Navarta, J. A. and D. ARCAY'))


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
        self.assertIn('Of its pages, the title was looked for on page 1 and the authors on page 1',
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


class ScoreTests(unittest.TestCase):
    """The cases an exact match got wrong pass at the default thresholds"""
    def title(self, title, text):
        return xcheck.title_score(title, [(1, text)])[0].score

    def surname(self, surname, text):
        m = xcheck.surname_score(surname, [(1, text)])
        return m.score >= xcheck.AUTHOR_MATCH

    def test_spacing_case_and_line_breaks(self):
        self.assertGreaterEqual(self.title(
            'Three-dimensional models of mantle convection : influence of phase transitions',
            'Three-dimensional models of mantle convection: Influence of\nphase transitions'), xcheck.TITLE_MATCH)

    def test_characters_lost_in_extraction(self):
        self.assertGreaterEqual(self.title('A multigrid solver for mantle convection on the Yin-Yang grid',
                                           'A multigrid solver for mantle convection on the YinYang grid'),
                                xcheck.TITLE_MATCH)

    def test_ocr_errors_in_a_title(self):
        self.assertGreaterEqual(self.title('Expert Judgment on Markers to Deter Inadvertent Human Intrusion',
                                           'Expert Judgrnent on Markcrs to Deter Inadvertent Human lntrusion'),
                                xcheck.TITLE_MATCH)

    def test_ocr_errors_in_a_surname(self):
        text = 'K. M. Trauth, S. C. Hera, R. V. Guzowsti'
        self.assertTrue(self.surname('Guzowski', text))
        self.assertTrue(self.surname('Trauth', text))
        # Four letters: only exactly, or Hora would match Hera, Lee Leo
        self.assertFalse(self.surname('Hora', text))

    def test_marks_against_a_name(self):
        self.assertTrue(self.surname('Furuichi', 'Mikito Furuichi1\u2217 , Takashi Nakagawa1'))

    def test_short_surnames_do_not_match_by_chance(self):
        text = ('The lithosphere is light, and its liquid fraction is low, as Liu and Wang show '
                'with a wide range of models; we use the code of Lin, which runs on two nodes.')
        for name in ('Li', 'Wu', 'Lu', 'Ma', 'Hu', 'Kim', 'Lee'):
            self.assertFalse(self.surname(name, text), name)
        self.assertTrue(self.surname('Liu', text))

    def test_a_scrambled_title_block(self):
        # An old two-column title block, its lines read out of order
        title = ('Effects of strongly temperature-dependent viscosity on time-dependent, '
                 'three-dimensional models of mantle convection')
        page = ('GEOPHYSICAL RESEARCH LETTERS, VOL. 20, NO. 20 EFFECTS OF STRONGLY TIME-DEPENDENT, '
                'TEMPERATURE-DEPENDENT THREE-DIMENSIONAL MODELS VISCOSITY OF MANTLE ON CONVECTION. '
                'Paul J Tackley Seismological Laboratory')
        self.assertGreaterEqual(self.title(title, page), xcheck.TITLE_MATCH)
        # Most of its words, as an abstract on the subject has, are not enough
        page = ('We study the effects of temperature-dependent viscosity on three-dimensional models '
                'of convection in the mantle, with strongly variable rheology and plates.')
        self.assertLess(self.title(title, page), xcheck.TITLE_MATCH)

    def test_a_title_with_a_running_head(self):
        title = ('Curvature of subducted lithosphere from earthquake locations in the Wadati-Benioff zone: '
                 'CURVATURE OF SUBDUCTED LITHOSPHERE')
        page = ('Article Volume 12 Curvature of subducted lithosphere from earthquake\nlocations in the '
                'Wadati-Benioff zone B. A. Buffett Department of Earth and Planetary Science')
        self.assertGreaterEqual(self.title(title, page), xcheck.TITLE_MATCH)

    def test_a_title_with_a_series_name(self):
        title = ('A Discussion on natural strain and geological structure - The finite element method '
                 'and the solution of some geophysical problems')
        page = ('The finite element method and the solution of some geophysical problems '
                'By O. C. Zienkiewicz, Department of Civil Engineering')
        self.assertGreaterEqual(self.title(title, page), xcheck.TITLE_MATCH)

    def test_a_lost_ti_ligature(self):
        # PowerPoint's PDFs: 'Convection' comes out as 'Convec=on'
        self.assertEqual(self.title('Geodynamics III: Mantle Convection',
                                    'Geodynamics III\nMantle Convec=on\nConvec=on Everywhere'), 1.0)
        self.assertEqual(xcheck._tokens('ini=al es=mate'), ['initial', 'estimate'])
        # Not in an equation
        self.assertEqual(xcheck._tokens('a=b, x =y, T=10'), ['a', 'b', 'x', 'y', 't', '10'])

    def test_a_short_part_of_a_title_is_not_enough(self):
        # Nine words of the title in the prose of another paper
        title = 'On the likelihood of plate tectonics on super-Earths: Does size matter?'
        page = ('Lenardic and Crowley reach conclusions regarding the likelihood of plate tectonics on '
                'superEarths in other solar systems, with a different rheology.')
        self.assertLess(self.title(title, page), xcheck.TITLE_MATCH)

    def test_another_title_scores_low(self):
        self.assertLess(self.title(PROXY_TITLE, 'A multigrid solver for mantle convection on the Yin-Yang grid, '
                                                'by Masanori Kameyama and Akira Kageyama'), 0.6)

    def test_one_wrong_letter_passes_only_in_a_long_name(self):
        # Five letters, one wrong: 0.80, below the default
        self.assertFalse(self.surname('Zhang', 'Y. Zhong and W. Zheng'))
        self.assertFalse(self.surname('White', 'R. Wilde'))
        self.assertTrue(self.surname('Guzowski', 'R. V. Guzowsti'))

    def test_a_short_surname_does_not_match_part_of_a_longer_word(self):
        for name, text in (('Lu', 'Lubrication theory'), ('Li', 'the lid and lithosphere'),
                           ('Smith', 'J. Smithson'), ('Lee', 'Leeds University')):
            self.assertFalse(self.surname(name, text), name)

    def test_surnames_of_several_words(self):
        self.assertTrue(self.surname('Rees Jones', 'D. W. Rees Jones1'))
        self.assertTrue(self.surname('van Heck', 'H. J. van Heck'))
        self.assertTrue(self.surname('Melgar Moctezuma', 'D. Melgar Moctezuma'))
        # Its words apart are two other people
        self.assertFalse(self.surname('Rees Jones', 'D. Jones and P. Rees'))
        self.assertFalse(self.surname('van Heck', 'van der Hilst; Heck et al.'))

    def test_hyphens(self):
        for printed in ('K. Regenauer-Lieb', 'K. Regenauer Lieb', 'K. RegenauerLieb'):
            self.assertTrue(self.surname('Regenauer-Lieb', printed), printed)

    def test_accents_and_transliterations(self):
        for name, printed in (('R\u00fcpke', 'Lars H. R\u00fcpke'), ('R\u00fcpke', 'Lars H. Ruepke'),
                              ('R\u00fcpke', 'Lars H. Rupke'), ('Gassm\u00f6ller', 'R. Gassmoeller'),
                              ('Mat\u011bjka', 'P. Matejka')):
            self.assertTrue(self.surname(name, printed), (name, printed))


class ThresholdTests(CheckTest):
    def setUp(self):
        super().setUp()
        self.addCleanup(xcheck.set_options)

    def other_pdf(self):
        return self.pdf([['A scan whose text does not show its title or its authors at all, '
                          'only some words about mantle convection']], 'scan.pdf')

    def test_every_import_prints_the_scores(self):
        cmd.import_file(self.pdf([[PROXY_TITLE, 'A. Mark Jellinek and David Bercovici']]), PROXY_DOI)
        # Eight words need more than a long title's 0.85
        self.assertIn('title 1.00 on page 1 (needs 0.93); Jellinek 1.00 on page 1', self.output())
        self.assertEqual(self.settings.store.db.get_check_settings(), [])

    def test_a_refusal_prints_the_best_score_and_threshold(self):
        cmd.import_file(self.other_pdf(), PROXY_DOI)
        self.assertEqual(self.dois(), [])
        self.assertRegex(self.output(), r'its best title score is 0\.\d\d on page 1, below the threshold 0\.93')

    def test_a_lowered_threshold_is_recorded_and_listed(self):
        xcheck.set_options(title_match=0)
        cmd.import_file(self.other_pdf(), PROXY_DOI)
        self.assertEqual(self.dois(), [PROXY_DOI])
        [row] = self.settings.store.db.get_check_settings()
        self.assertEqual(row['settings'], 'title threshold 0.00 (default 0.85, exact for 6 words or fewer)')
        scores = json.loads(row['scores'])
        self.assertEqual(scores['title_threshold'], 0)
        self.assertLess(scores['title_score'], 0.85)
        out = io.StringIO()
        with mock.patch('sys.stdout', out):
            load_script().overrides(argparse.Namespace(json=False))
        self.assertIn('with title threshold 0.00 (default 0.85, exact for 6 words or fewer); scores: title 0.',
                      out.getvalue())
        self.assertIn('1 entry imported with check settings other than the defaults', out.getvalue())

    def short_title_pdf(self):
        # One letter lost: close to the title, but not exact
        return self.pdf([['Geodynamics III: Mantle Convecton', 'Bruce Buffett']], 'slides.pdf')

    def import_slides(self):
        return nodoi.import_document(self.short_title_pdf(), 'slides', 'Geodynamics III: Mantle Convection',
                                     ['Buffett, Bruce'], '2012', container='CIDER 2012')

    def test_a_short_title_needs_an_exact_match_by_default_and_says_so(self):
        self.assertIsNone(self.import_slides())
        self.assertRegex(self.output(), r'title 0\.9\d on page 1 \(needs 1\.00\)')
        self.assertIn('A title of 6 words or fewer must match exactly by default', self.output())

    def test_a_given_threshold_holds_for_a_short_title(self):
        xcheck.set_options(title_match=0.95)
        stored = self.import_slides()
        self.assertIsNotNone(stored, self.output())
        self.assertRegex(self.output(), r'title 0\.9\d on page 1 \(needs 0\.95\)')
        # Looser than the default for this title, so it is recorded
        [row] = self.settings.store.db.get_check_settings()
        self.assertIn('title threshold 0.95', row['settings'])

    def test_no_note_when_the_operator_gave_the_threshold(self):
        xcheck.set_options(title_match=1.0)
        self.assertIsNone(self.import_slides())
        self.assertIn('(needs 1.00)', self.output())
        self.assertNotIn('must match exactly by default', self.output())

    def test_the_doi_route_says_so_too(self):
        # As if the paper's eight-word title were short
        with mock.patch.object(xcheck, 'SHORT_TITLE', 8), mock.patch.object(xcheck, 'FULL_TITLE', 12):
            cmd.import_file(self.pdf([[PROXY_TITLE[:-3], 'A. Mark Jellinek and David Bercovici']]), PROXY_DOI)
        self.assertEqual(self.dois(), [])
        self.assertIn('A title of 8 words or fewer must match exactly by default', self.output())

    def test_a_given_threshold_holds_on_the_doi_route_too(self):
        xcheck.set_options(title_match=0.5)
        self.assertEqual(xcheck.check_pdf(self.short_title_pdf(), 'Mantle convection',
                                          ()).title_threshold, 0.5)
        xcheck.set_options()
        self.assertEqual(xcheck.check_pdf(self.short_title_pdf(), 'Mantle convection',
                                          ()).title_threshold, 1.0)

    def test_more_pages_are_recorded(self):
        path = self.pdf([['Something else entirely, with enough words on it to be read as a page'],
                         PREFACE, PREFACE, [PROXY_TITLE]])
        cmd.import_file(path, PROXY_DOI)
        self.assertEqual(self.dois(), [])
        xcheck.set_options(pages=4)
        cmd.import_file(path, PROXY_DOI)
        self.assertEqual(self.dois(), [PROXY_DOI])
        [row] = self.settings.store.db.get_check_settings()
        self.assertEqual(row['settings'], '4 pages read')
        self.assertEqual(json.loads(row['scores'])['title_page'], 4)

    def test_a_manuscript_and_a_document_without_a_doi(self):
        xcheck.set_options(title_match=0, author_match=0)
        cmd.import_manuscript(self.other_pdf(), PROXY_DOI)
        stored = nodoi.import_document(self.pdf([['Nothing like the details given, but enough words to read']],
                                                'report.pdf'),
                                       'report', 'Grand Challenges in Geodynamics', ['Olson, Peter'], '2010',
                                       container='A group')
        self.assertIsNotNone(stored, self.output())
        self.assertEqual(len(self.settings.store.db.get_check_settings()), 2)

    def test_removed_with_its_entry(self):
        xcheck.set_options(title_match=0)
        cmd.import_file(self.other_pdf(), PROXY_DOI)
        cmd.remove([self.settings.store.get_article_by_doi(PROXY_DOI).filename])
        self.assertEqual(self.settings.store.db.get_check_settings(), [])

    def test_the_command_line(self):
        script = load_script()
        path = self.other_pdf()

        def run(sources=None, **kw):
            args = dict(source=sources or [path], method='guess', tags=None, doi=None, manuscript_of=None,
                        pdf_title=None, doi_printed=False, no_doi=None, title_match=None,
                        author_match=None, check_pages=None)
            args.update(kw)
            try:
                with mock.patch('sys.stderr', io.StringIO()), mock.patch('sys.stdout', io.StringIO()):
                    script.import_document(argparse.Namespace(**args))
            except SystemExit as e:
                return e.code
            finally:
                xcheck.set_options()
            return 0
        self.assertEqual(run(doi=PROXY_DOI), 1)
        self.assertEqual(run(doi=PROXY_DOI, title_match=1.5), 2)
        self.assertEqual(run(doi=PROXY_DOI, check_pages=0), 2)
        # For one file only
        self.assertEqual(run(sources=[path, path], title_match=0.5), 2)
        self.assertEqual(run(doi=PROXY_DOI, title_match=0), 0)
        self.assertEqual(self.dois(), [PROXY_DOI])
        # And for that import only
        self.assertEqual(xcheck.options.title_match, xcheck.TITLE_MATCH)

    def test_the_guidance_keeps_them_for_the_operator(self):
        import xlibris
        with open(os.path.join(os.path.dirname(xlibris.__file__), 'agent_guidance.md'), encoding='utf-8') as f:
            text = ' '.join(f.read().split())
        self.assertIn('Use the default thresholds.', text)
        self.assertIn('give them only for a file the operator has named', text)
        self.assertIn('report the scores and the thresholds they missed', text)


if not shutil.which('pdfunite'):
    PagesTests = unittest.skip('pdfunite is not installed')(PagesTests)
