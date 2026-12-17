"""
Identifiers from a PDF's own metadata (issue #8): DOIs, PIIs and titles,
with CrossRef answered from the captured responses.
"""
import os
import shutil
import subprocess
import unittest
from unittest import mock

from . import fixtures
from .test_import import LibraryTest
import xlibris.command as cmd
import xlibris.lookup as lookup
import xlibris.pdf as xpdf

needs_poppler = unittest.skipUnless(shutil.which('pdfinfo') and shutil.which('pdftotext'),
                                    'pdfinfo and pdftotext are not installed')

MORESI_TITLE = ('Mantle convection with a brittle lithosphere: thoughts on the global '
                'tectonic styles of the Earth and Venus')
SCHUBERT_TITLE = ('Mantle dynamics in Mars and Venus Influence of an immobile lithosphere '
                  'on threedimensional mantle convection')


def pdf(name):
    return os.path.join(fixtures.PDF_DIR, name)


@needs_poppler
class ReadMetadataTests(unittest.TestCase):
    def test_doi_in_the_keywords(self):
        # The example from issue #8: the DOI is in the keywords twice
        self.assertEqual(xpdf.get_metadata_from_pdf(pdf('article_metadata_doi.pdf')),
                         {'doi': ['10.1029/JB095iB09p14105'], 'pii': [], 'title': SCHUBERT_TITLE})
        self.assertEqual(xpdf.get_doi_from_pdf(pdf('article_metadata_doi.pdf')), [])

    def test_doi_in_xmp(self):
        # A one-word title is not taken for an article's
        self.assertEqual(xpdf.get_metadata_from_pdf(pdf('article_metadata_xmp.pdf')),
                         {'doi': ['10.1038/nature09839'], 'pii': [], 'title': None})

    def test_title_only(self):
        self.assertEqual(xpdf.get_metadata_from_pdf(pdf('article_metadata_title.pdf')),
                         {'doi': [], 'pii': [], 'title': MORESI_TITLE})

    def test_no_metadata(self):
        self.assertEqual(xpdf.get_metadata_from_pdf(pdf('article_doi_prefix.pdf')),
                         {'doi': [], 'pii': [], 'title': None})

    def test_custom_fields_are_read(self):
        info = 'Title: x\nCustom Metadata: yes\ndoi: 10.1016/j.tecto.2009.10.008\nPII: S0040195109005678\n'
        with mock.patch.object(xpdf, '_pdfinfo', side_effect=lambda f, *o: info if '-custom' in o else ''):
            meta = xpdf.get_metadata_from_pdf('any.pdf')
        self.assertEqual((meta['doi'], meta['pii']), (['10.1016/j.tecto.2009.10.008'], ['S0040195109005678']))

    def test_journal_dois_and_entities(self):
        # As Wiley writes them
        info = ('Title: Monteregian Hotspot Track: A Long&hyphen;Lived Mantle Plume\n'
                'Keywords: doi:10.1029/97GL01682, doi:10.1002/(ISSN)1944-8007\n')
        with mock.patch.object(xpdf, '_pdfinfo', side_effect=lambda f, *o: info if '-custom' in o else ''):
            meta = xpdf.get_metadata_from_pdf('any.pdf')
        self.assertEqual(meta['doi'], ['10.1029/97GL01682'])
        self.assertEqual(meta['title'], 'Monteregian Hotspot Track: A Long\u2010Lived Mantle Plume')

    def test_without_pdfinfo(self):
        with mock.patch.object(subprocess, 'check_output', side_effect=FileNotFoundError('pdfinfo')):
            self.assertEqual(xpdf.get_metadata_from_pdf(pdf('article_metadata_doi.pdf')),
                             {'doi': [], 'pii': [], 'title': None})


class TitleTests(unittest.TestCase):
    def test_plausible_titles(self):
        for title in (MORESI_TITLE, SCHUBERT_TITLE, 'Narrow subducting slabs'):
            with self.subTest(title=title):
                self.assertTrue(xpdf.plausible_title(title))
        for title in (None, '', 'Ice', 'Microsoft Word - final version 3.doc', 'untitled document here',
                      'paper_revised_v2.tex final copy', 'Document1 for the journal',
                      'doi:10.1038/nature09839 full text'):
            with self.subTest(title=title):
                self.assertFalse(xpdf.plausible_title(title))

    def test_similarity(self):
        real = ('Mantle dynamics in Mars and Venus: Influence of an immobile lithosphere on '
                'three‐dimensional mantle convection')
        self.assertGreater(lookup.title_similarity(SCHUBERT_TITLE, real), lookup.TITLE_SIMILARITY)
        self.assertEqual(lookup.title_similarity(MORESI_TITLE, MORESI_TITLE.upper()), 1)
        self.assertLess(lookup.title_similarity(
            MORESI_TITLE, 'Mantle Convection Modeling with Viscoelastic/Brittle Lithosphere: '
                          'Numerical Methodology and Plate Tectonic Modeling'), lookup.TITLE_SIMILARITY)


@needs_poppler
class ImportTests(LibraryTest):
    def imported(self):
        return [d for (d,) in self.query('SELECT doi FROM article')]

    def test_doi_from_the_keywords(self):
        cmd.import_file(pdf('article_metadata_doi.pdf'))
        self.assertEqual(self.imported(), ['10.1029/JB095iB09p14105'])

    def test_doi_from_xmp(self):
        cmd.import_file(pdf('article_metadata_xmp.pdf'))
        self.assertEqual(self.imported(), ['10.1038/nature09839'])

    def test_title_search(self):
        cmd.import_file(pdf('article_metadata_title.pdf'))
        self.assertEqual(self.imported(), ['10.1046/j.1365-246X.1998.00521.x'])

    def test_title_search_offers_only_close_matches(self):
        # The search for this title also finds the Schubert paper, which is not offered
        self.settings.prompt_doi = True
        cmd.import_file(pdf('article_metadata_title.pdf'))
        out = cmd._interaction.out.getvalue()
        self.assertIn('10.1046/j.1365-246X.1998.00521.x', out)
        self.assertNotIn('10.1029/JB095iB09p14105', out)

    def test_no_close_match_asks_for_a_doi(self):
        with mock.patch.object(xpdf, 'get_metadata_from_pdf',
                               return_value={'doi': [], 'pii': [], 'title': 'A quite different title'}), \
                mock.patch.object(cmd.lookup, 'dois_for_title', return_value=['10.1046/j.1365-246X.1998.00521.x']):
            cmd.import_file(pdf('article_metadata_title.pdf'))
        self.assertEqual(self.imported(), [])
        self.assertIn('Could not find DOI', cmd._interaction.out.getvalue())

    def test_metadata_doi_comes_before_cited_dois(self):
        # The first page cites nature09828; the metadata names this document,
        # whose title is on the page too
        page = ('Extended megadroughts in the southwestern United States during Pleistocene '
                'interglacials\nAs shown by doi:10.1038/nature09828')
        with mock.patch.object(xpdf, 'get_metadata_from_pdf',
                               return_value={'doi': ['10.1038/nature09839'], 'pii': [], 'title': None}), \
                mock.patch.object(xpdf, 'first_pages_text', return_value=page):
            cmd.import_file(pdf('article_doi_prefix.pdf'))
        self.assertEqual(self.imported(), ['10.1038/nature09839'])

    def test_pii_from_metadata(self):
        with mock.patch.object(xpdf, 'get_metadata_from_pdf',
                               return_value={'doi': [], 'pii': ['S0040195109005678'], 'title': None}), \
                mock.patch.object(xpdf, 'get_pii_from_pdf', return_value=[]):
            cmd.import_file(pdf('article_metadata_title.pdf'))
        self.assertEqual(self.imported(), ['10.1016/j.tecto.2009.10.008'])


MEGADROUGHTS = ('10.1038/nature09839', 'Extended megadroughts in the southwestern United States '
                'during Pleistocene interglacials')
TREMORS = ('10.1038/nature09828', 'Seismic tremors and magma wagging during explosive volcanism')


@needs_poppler
class CandidateTests(LibraryTest):
    """Which DOIs in a PDF are looked up, and which is offered"""

    def setUp(self):
        super().setUp()
        import xlibris.registry as registry
        self.lookups = mock.patch.object(cmd.registry, 'get_article_from_doi',
                                         wraps=registry.get_article_from_doi)
        self.looked_up = self.lookups.start()
        self.addCleanup(self.lookups.stop)
        self.settings.prompt_doi = True

    def imported(self):
        return [d for (d,) in self.query('SELECT doi FROM article')]

    def run_on(self, first_pages, metadata_doi=(), answer=''):
        cmd._interaction.answers['DOI'] = answer
        with mock.patch.object(xpdf, 'get_metadata_from_pdf',
                               return_value={'doi': list(metadata_doi), 'pii': [], 'title': None}), \
                mock.patch.object(xpdf, 'first_pages_text', return_value=first_pages), \
                mock.patch.object(xpdf, 'pdf_to_text',
                                  return_value=first_pages + '\nReferences\ndoi:10.1029/JB095iB09p14105'):
            cmd.import_file(pdf('article_doi_prefix.pdf'))
        return cmd._interaction.out.getvalue()

    def dois_looked_up(self):
        return [c.args[0] for c in self.looked_up.call_args_list]

    def test_dois_in_the_references_are_not_looked_up(self):
        self.run_on('A title page with no identifier')
        self.assertEqual(self.dois_looked_up(), [])
        self.assertEqual(self.imported(), [])

    def test_at_most_a_few_dois_are_looked_up(self):
        page = TREMORS[1] + '\n' + '\n'.join('doi:10.1000/cited.%d' % n for n in range(20))
        self.run_on(page)
        self.assertLessEqual(len(self.dois_looked_up()), cmd.MAX_CANDIDATES)

    def test_the_doi_whose_title_is_on_the_page_is_offered_alone(self):
        # The cited paper's DOI comes first on the page
        page = 'Following doi:%s\n%s\ndoi:%s' % (TREMORS[0], MEGADROUGHTS[1], MEGADROUGHTS[0])
        out = self.run_on(page)
        self.assertEqual(self.imported(), [MEGADROUGHTS[0]])
        self.assertNotIn('Multiple DOI found', out)
        self.assertNotIn('check it', out)

    def test_a_verified_metadata_doi_stops_the_search(self):
        page = '%s\nAs shown by doi:%s' % (MEGADROUGHTS[1], TREMORS[0])
        self.run_on(page, metadata_doi=[MEGADROUGHTS[0]])
        self.assertEqual(self.dois_looked_up(), [MEGADROUGHTS[0]])

    def test_an_unconfirmed_doi_is_offered_with_a_warning(self):
        out = self.run_on('A scanned page\ndoi:%s' % TREMORS[0])
        self.assertIn('was not found on the first pages', out)
        self.assertIn(TREMORS[0], out)
        self.assertEqual(self.imported(), [TREMORS[0]])

    def test_a_wrong_metadata_doi_loses_to_the_page(self):
        page = '%s\ndoi:%s' % (TREMORS[1], TREMORS[0])
        self.run_on(page, metadata_doi=[MEGADROUGHTS[0]])
        self.assertEqual(self.imported(), [TREMORS[0]])


class FirstPagesOnlyTests(unittest.TestCase):
    """Identifiers are only taken from a PDF's first pages, not its references"""

    def texts(self, later):
        return (mock.patch.object(xpdf, 'first_pages_text', return_value='Title page'),
                mock.patch.object(xpdf, 'pdf_to_text', return_value='Title page\nReferences\n' + later))

    def test_dois_in_the_references_are_ignored(self):
        first, whole = self.texts('doi:10.1038/nature09828')
        with first, whole:
            self.assertEqual(xpdf.get_doi_from_pdf('x.pdf'), [])

    def test_piis_in_the_references_are_ignored(self):
        first, whole = self.texts('PII: S0031-9201(01)00218-7')
        with first, whole:
            self.assertEqual(xpdf.get_pii_from_pdf('x.pdf'), [])
