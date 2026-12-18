"""Documents without a DOI: theses, abstracts, reports and the like"""
import argparse
import io
import json
import os
import re
import shlex
import shutil
import sqlite3
import tempfile
import unittest
from unittest import mock

from .test_agent_import import AgentTest, load_script, pdf, PROXY_PDF, PROXY_DOI, OTHER_DOI
from .test_fs import FUSE_ERROR
import xlibris.command as cmd
import xlibris.nodoi as nodoi
import xlibris.pdf as xpdf
import xlibris.search as xsearch
import xlibris.tex as xtex
import xlibris.xlibris_db as xldb
import xlibris.xlibris_store as xlstore

# Each kind: the PDF's first page, and the details given at import
KINDS = {
    'thesis': (['Plate subduction and deep water cycles', 'Dissertation',
                'This thesis follows the water that subducting plates carry into the mantle, from the',
                'trench to the depths where serpentinite breaks down, and asks how much of it returns',
                'to the surface through arc volcanism and how much is kept in the deep mantle.',
                'Christian-Albrechts-Universitat zu Kiel', 'Lars H. Rupke, 2004'],
               dict(title='Plate subduction and deep water cycles', authors=['Rüpke, Lars H.'], year='2004',
                    container='Christian-Albrechts-Universität zu Kiel', place='Kiel',
                    ids=['urn:nbn:de:gbv:8-diss-12345'])),
    'abstract': (['JpGU Meeting 2007, I128-P026',
                  'A multigrid solver for mantle convection on the Yin-Yang grid',
                  'Masanori Kameyama and Akira Kageyama'],
                 dict(title='A multigrid solver for mantle convection on the Yin-Yang grid',
                      authors=['Kameyama, Masanori', 'Kageyama, Akira'], year='2007',
                      container='Japan Geoscience Union Meeting 2007', place='Chiba, Japan',
                      date='2007-05-19/2007-05-24', ids=['abstract:JpGU 2007 I128-P026'])),
    'report': (['SAND92-1382', 'Expert Judgment on Markers to Deter Inadvertent Human Intrusion',
                'into the Waste Isolation Pilot Plant', 'K. M. Trauth, S. C. Hora, R. V. Guzowski',
                'Sandia National Laboratories, 1993'],
               dict(title='Expert Judgment on Markers to Deter Inadvertent Human Intrusion into the '
                          'Waste Isolation Pilot Plant',
                    authors=['Trauth, Kathleen M.', 'Hora, Stephen C.', 'Guzowski, Robert V.'], year='1993',
                    container='Sandia National Laboratories', place='Albuquerque',
                    ids=['report:SAND92-1382'])),
    'chapter': (['Chapter 2. Basic iterative methods', 'P. Wesseling'],
                dict(title='Basic iterative methods', authors=['Wesseling, Pieter'], year='1992',
                     container='An introduction to multigrid methods', publisher='Wiley', pages='17-40',
                     ids=['isbn:0-471-93083-0'])),
    'lecture-notes': (['Multigrid methods, lecture 3: Smoothing', 'Pieter Wesseling'],
                      dict(title='Multigrid methods, lecture 3: Smoothing', authors=['Wesseling, Pieter'],
                           year='2004', container='CFD course, TU Delft')),
    'article': (['Johns Hopkins APL Technical Digest, Volume 25, Number 2',
                 'Modeling the deep Earth with supercomputers', 'R. Smith'],
                dict(title='Modeling the deep Earth with supercomputers', authors=['Smith, Ruth'], year='2004',
                     container='Johns Hopkins APL Technical Digest', volume='25', issue='2', pages='120-128')),
    'manuscript': (['Manuscript Draft', 'Dewatering of the slab beneath the arc', 'A. Author, B. Writer'],
                   dict(title='Dewatering of the slab beneath the arc', authors=['Author, Ann', 'Writer, Bo'],
                        year='2019', container='Earth and Planetary Science Letters')),
    'supplement': (['Supplementary information for', 'Seismic tremors and magma wagging during explosive '
                    'volcanism', 'A. M. Jellinek and D. Bercovici'],
                   dict(title='Supplementary information for Seismic tremors and magma wagging during '
                              'explosive volcanism',
                        authors=['Jellinek, A. Mark', 'Bercovici, David'], year='2011',
                        supplement_of=PROXY_DOI)),
    'poster': (['AGU Fall Meeting 2019, DI21B-0012', 'Water transport by subducting slabs',
                'Ann Author and Bo Writer'],
               dict(title='Water transport by subducting slabs', authors=['Author, Ann', 'Writer, Bo'],
                    year='2019', container='AGU Fall Meeting 2019', place='San Francisco',
                    ids=['abstract:AGU 2019 DI21B-0012'])),
    'slides': (['Geodynamics 101, lecture 4', 'Thermal convection', 'Ann Author'],
               dict(title='Thermal convection', authors=['Author, Ann'], year='2021',
                    container='Geodynamics 101')),
    'manual': (['User manual', 'A mantle convection code, version 2.1', 'Bo Writer and Ann Author'],
               dict(title='A mantle convection code, version 2.1', authors=['Writer, Bo', 'Author, Ann'],
                    year='2020', container='Computational Infrastructure for Geodynamics')),
    'other': (['Field trip guide', 'Rocks of the coast range', 'Ann Author'],
              dict(title='Rocks of the coast range', authors=['Author, Ann'], year='2018')),
}
TYPES = {'thesis': 'phd-thesis', 'abstract': 'abstract', 'report': 'report', 'chapter': 'book-chapter',
         'lecture-notes': 'lecture-notes', 'article': 'journal-article', 'manuscript': 'manuscript',
         'supplement': 'supplement', 'poster': 'poster', 'slides': 'slides', 'manual': 'manual',
         'other': 'other'}
NAMES = {'thesis': 'Rüpke-PhD-2004', 'abstract': 'Kameyama,Kageyama-Abstract-2007',
         'report': 'Trauth,etal-Report-1993', 'chapter': 'Wesseling-Chapter-1992',
         'lecture-notes': 'Wesseling-Notes-2004', 'article': 'Smith-Article-2004',
         'manuscript': 'Author,Writer-Manuscript-2019', 'supplement': 'Jellinek,Bercovici-Supplement-2011',
         'poster': 'Author,Writer-Poster-2019', 'slides': 'Author-Slides-2021',
         'manual': 'Writer,Author-Manual-2020', 'other': 'Author-Doc-2018'}
BIBTEX = {
    'thesis': ['@phdthesis{', 'school={Christian-Albrechts-Universit\\"a{}t zu Kiel}', 'address={Kiel}',
               'year={2004}', 'note={urn:nbn:de:gbv:8-diss-12345}'],
    'abstract': ['@inproceedings{', 'booktitle={Japan Geoscience Union Meeting 2007}',
                 'number={JpGU 2007 I128-P026}', 'address={Chiba, Japan}', 'eventdate={2007-05-19/2007-05-24}',
                 'note={Abstract}'],
    'report': ['@techreport{', 'institution={Sandia National Laboratories}', 'number={SAND92-1382}'],
    'chapter': ['@incollection{', 'booktitle={An introduction to multigrid methods}', 'publisher={Wiley}',
                'pages={17--40}', 'isbn={0-471-93083-0}'],
    'lecture-notes': ['@misc{', 'howpublished={Lecture notes, CFD course, TU Delft}'],
    'article': ['@article{', 'journal={Johns Hopkins APL Technical Digest}', 'volume={25}', 'number={2}'],
    'manuscript': ['@unpublished{', 'howpublished={Earth and Planetary Science Letters}', 'note={Manuscript}'],
    'supplement': ['@misc{', 'howpublished={Supplementary material}',
                   'note={Supplementary material to doi:%s}' % PROXY_DOI],
    'poster': ['@misc{', 'howpublished={Poster, AGU Fall Meeting 2019}', 'number={AGU 2019 DI21B-0012}',
               'address={San Francisco}'],
    'slides': ['@misc{', 'howpublished={Slides, Geodynamics 101}'],
    'manual': ['@manual{', 'organization={Computational Infrastructure for Geodynamics}'],
    'other': ['@misc{', 'year={2018}'],
}


class NoDoiTest(AgentTest):
    def make_pdf(self, lines, name='doc.pdf'):
        tmp = xpdf.simple_pdf(lines)
        path = os.path.join(self.settings.download_dir, name)
        shutil.move(tmp, path)
        return path

    def import_kind(self, kind, **changes):
        lines, details = KINDS[kind]
        details = dict(details, **changes)
        return nodoi.import_document(self.make_pdf(lines, kind + '.pdf'), kind, **details)

    def errors(self):
        return cmd._interaction.err.getvalue()

    def rows(self):
        return self.query('SELECT doi, type, filename FROM article ORDER BY id')


class ImportTests(NoDoiTest):
    def test_each_kind(self):
        for kind in KINDS:
            with self.subTest(kind=kind):
                stored = self.import_kind(kind)
                self.assertIsNotNone(stored, self.errors())
                self.assertIsNone(stored.doi)
                self.assertEqual(stored.type, TYPES[kind])
                self.assertRegex(stored.filename, r'^%s-nodoi-[0-9a-f]{8}\.pdf$' % re.escape(NAMES[kind]))
                self.assertTrue(os.path.exists(os.path.join(self.settings.doc_dir, stored.filename)))
                again = self.settings.store.get_article_by_filename(stored.filename)
                self.assertEqual(again.title, KINDS[kind][1]['title'])
                self.assertEqual([a.surname for a in again.authors],
                                 [a.split(',')[0] for a in KINDS[kind][1]['authors']])
                self.assertEqual(again.get_earliest_publication().year, int(KINDS[kind][1]['year']))
        self.assertEqual(len(self.rows()), len(KINDS))

    def test_masters_thesis(self):
        self.assertEqual(self.import_kind('thesis', degree='masters').type, 'masters-thesis')

    def test_details_kept(self):
        stored = self.import_kind('abstract')
        self.assertEqual(stored.issue.journal.title, 'Japan Geoscience Union Meeting 2007')
        self.assertEqual(stored.issue.conference_location, 'Chiba, Japan')
        self.assertEqual(stored.issue.conference, 'Japan Geoscience Union Meeting 2007')
        poster = self.import_kind('poster')
        self.assertEqual(poster.issue.conference, 'AGU Fall Meeting 2019')
        # Slides' --in may be a course, so it isn't taken for a meeting
        self.assertEqual(self.import_kind('slides').issue.conference, '')
        self.assertEqual(nodoi.identifiers(stored.id), ['abstract:JpGU 2007 I128-P026'])
        self.assertIn('Importing', self.output())

    def test_tagged_and_searchable(self):
        cmd.import_tags = ('imp', 'dewatering')
        stored = self.import_kind('thesis')
        self.assertEqual(sorted(t.name for t in stored.tags), ['dewatering', 'imp'])
        results, papers, _ = xsearch.search('"deep water cycles"', tags=['imp'])
        self.assertEqual([papers[r.article_id]['filename'] for r in results], [stored.filename])
        out = io.StringIO()
        xsearch.print_results('x', results, papers, 0, out=out)
        self.assertIn('phd-thesis, no DOI', out.getvalue())

    def test_title_not_on_the_pdf(self):
        self.assertIsNone(self.import_kind('report', title='Markers for a waste repository in salt'))
        self.assertEqual(self.rows(), [])
        self.assertIn("the title's best score is", self.errors())
        # Seven words need more than a long title's 0.85
        self.assertIn('below the threshold 0.96', self.errors())

    def test_no_author_on_the_pdf(self):
        self.assertIsNone(self.import_kind('report', authors=['Someone, Else']))
        self.assertEqual(self.rows(), [])
        self.assertIn('no author reaches the threshold: Someone', self.errors())

    def test_one_author_is_enough(self):
        self.assertIsNotNone(self.import_kind('report', authors=['Trauth, Kathleen M.', 'Missing, Not']))

    def test_details_that_cannot_be_used(self):
        for kind, changes in (('nonsense', {}), ('thesis', {'container': ''}), ('thesis', {'year': '04'}),
                              ('thesis', {'authors': []}), ('thesis', {'title': ' '}),
                              ('thesis', {'degree': 'bsc'}), ('thesis', {'ids': ['doi:10.1/x']}),
                              ('thesis', {'ids': ['isbn:123']}), ('supplement', {'supplement_of': None}),
                              ('article', {'supplement_of': PROXY_DOI})):
            with self.subTest(kind=kind, changes=changes):
                with self.assertRaises(nodoi.NoDoiError):
                    nodoi.import_document(pdf(PROXY_PDF), kind, **dict(KINDS.get(kind, KINDS['thesis'])[1],
                                                                       **changes))
        self.assertEqual(self.rows(), [])

    def test_name_is_kept_when_details_are_corrected(self):
        stored = self.import_kind('thesis')
        self.assertTrue(cmd.edit(stored.filename, ['authors=Ruepke, Lars H.', 'year=2005']))
        again = self.settings.store.get_article_by_filename(stored.filename)
        self.assertEqual([a.surname for a in again.authors], ['Ruepke'])
        self.assertEqual(again.get_earliest_publication().year, 2005)

    def test_removed(self):
        stored = self.import_kind('report')
        cmd.remove([stored.filename])
        self.assertEqual(self.rows(), [])
        self.assertEqual(self.query('SELECT * FROM identifier'), [])
        # Its identifier is free again
        self.assertIsNotNone(self.import_kind('report'))

    @unittest.skipIf(FUSE_ERROR, FUSE_ERROR)
    def test_mounted_views(self):
        import xlibris.xlibris_fs as xlfs
        cmd.import_tags = ('imp',)
        stored = self.import_kind('thesis')
        fs = xlfs.XLibrisFS(self.settings.store, self.settings)
        for path in ('/all', '/tag/imp', '/publication_year/2004', '/author/Rüpke, Lars H.'):
            with self.subTest(path=path):
                self.assertIn(stored.filename, fs.readdir(path, None))


class DuplicateTests(NoDoiTest):
    def test_same_file_again(self):
        cmd.import_tags = ('imp',)
        lines, details = KINDS['report']
        path = self.make_pdf(lines)
        first = nodoi.import_document(path, 'report', **details)
        cmd.import_tags = ('waste',)
        # Even given other details
        again = nodoi.import_document(path, 'thesis', **KINDS['thesis'][1])
        self.assertEqual(again.id, first.id)
        self.assertEqual(len(self.rows()), 1)
        self.assertEqual(sorted(t.name for t in again.tags), ['imp', 'waste'])
        self.assertIn('is the same file as %s, already in the library, tagged waste' % first.filename,
                      self.output())

    def test_with_a_doi_and_without(self):
        cmd.import_file(pdf(PROXY_PDF), PROXY_DOI)
        copy = os.path.join(self.settings.download_dir, 'copy.pdf')
        shutil.copy(pdf(PROXY_PDF), copy)
        cmd.import_tags = ('imp',)
        stored = nodoi.import_document(copy, 'article', title='Seismic tremors and magma wagging during '
                                       'explosive volcanism', authors=['Jellinek, Mark'], year='2011',
                                       container='Nature')
        self.assertEqual(stored.doi, PROXY_DOI)
        self.assertEqual(len(self.rows()), 1)
        # And the other way round
        cmd.import_file(copy, OTHER_DOI)
        self.assertEqual(len(self.rows()), 1)
        self.assertIn('is the same file as', self.output())

    def test_a_doi_import_of_a_file_stored_without_one(self):
        copy = os.path.join(self.settings.download_dir, 'copy.pdf')
        shutil.copy(pdf(PROXY_PDF), copy)
        stored = nodoi.import_document(copy, 'article', title='Seismic tremors and magma wagging during '
                                       'explosive volcanism', authors=['Jellinek, Mark'], year='2011',
                                       container='Nature')
        cmd.import_tags = ('volcano',)
        # The DOI matches the PDF, but the file is in the library already as
        # another entry: set-doi gives it the DOI
        cmd.import_file(pdf(PROXY_PDF), PROXY_DOI)
        self.assertEqual(self.rows(), [(None, 'journal-article', stored.filename)])
        self.assertEqual(list(self.settings.store.get_article_by_filename(stored.filename).tags), [])
        self.assertIn('is the same file as %s' % stored.filename, self.output())
        self.assertIn('xlibris set-doi', self.output())

    def test_an_identifier_in_use(self):
        first = self.import_kind('report')
        lines, details = KINDS['report']
        other = self.make_pdf(lines + ['Second printing'], 'other.pdf')
        # Written another way
        self.assertIsNone(nodoi.import_document(other, 'report', **dict(details, ids=['report:sand92 1382'])))
        self.assertIn('report:sand92 1382 is already the identifier of %s' % first.filename, self.errors())
        self.assertEqual(len(self.rows()), 1)

    def test_identifiers_compared_as_values(self):
        self.assertEqual(nodoi.parse_identifier('isbn:0-306-40615-2')[2],
                         nodoi.parse_identifier('isbn:978-0-306-40615-7')[2])
        self.assertEqual(nodoi.parse_identifier('handle:hdl:10013/epic.1234')[1:],
                         nodoi.parse_identifier('handle:https://hdl.handle.net/10013/EPIC.1234')[1:]
                         [:0] + ('10013/epic.1234', '10013/epic.1234'))
        self.assertEqual(nodoi.parse_identifier('urn:nbn:de:1'), ('urn', 'urn:nbn:de:1', 'urn:nbn:de:1'))
        with self.assertRaises(nodoi.NoDoiError):
            nodoi.parse_identifier('isbn:0-471-93083-1')


class SupplementTests(NoDoiTest):
    def test_linked_to_a_paper_not_in_the_library(self):
        stored = self.import_kind('supplement')
        self.assertEqual(stored.version_of, PROXY_DOI)
        # The paper is not imported
        self.assertEqual([d for d, _, _ in self.rows()], [None])

    def test_linked_to_a_paper_in_the_library(self):
        cmd.import_file(pdf(PROXY_PDF), PROXY_DOI)
        stored = self.import_kind('supplement', supplement_of='https://doi.org/' + PROXY_DOI)
        store = self.settings.store
        self.assertEqual(stored.version_of, PROXY_DOI)
        self.assertEqual([a.id for a in store.get_article_versions(PROXY_DOI)], [stored.id])

    def test_a_paper_with_no_record(self):
        self.assertIsNone(self.import_kind('supplement', supplement_of='10.9999/not-a-record'))
        self.assertIn('has no record', self.errors())
        self.assertEqual(self.rows(), [])


class SetDoiTests(NoDoiTest):
    def setUp(self):
        super().setUp()
        cmd.import_tags = ('imp',)
        copy = os.path.join(self.settings.download_dir, 'jellinek.pdf')
        shutil.copy(pdf(PROXY_PDF), copy)
        self.entry = nodoi.import_document(copy, 'article', title='Seismic tremors and magma wagging during '
                                           'explosive volcanism', authors=['Jellinek, Mark'], year='2011',
                                           container='Nature', ids=['handle:1234/5678'])
        self.assertIsNotNone(self.entry, self.errors())

    def test_given_its_doi(self):
        stored = nodoi.set_doi(self.entry.filename, PROXY_DOI)
        self.assertIsNotNone(stored, self.errors())
        self.assertEqual(self.rows(), [(PROXY_DOI, 'journal-article', stored.filename)])
        self.assertNotIn('nodoi', stored.filename)
        self.assertEqual([t.name for t in stored.tags], ['imp'])
        self.assertEqual(nodoi.identifiers(stored.id), ['handle:1234/5678'])
        self.assertFalse(os.path.exists(os.path.join(self.settings.doc_dir, self.entry.filename)))
        self.assertTrue(os.path.exists(os.path.join(self.settings.doc_dir, stored.filename)))
        self.assertEqual(xsearch.text_store().article_ids(), [stored.id])

    def test_a_doi_that_does_not_match(self):
        self.assertIsNone(nodoi.set_doi(self.entry.filename, OTHER_DOI))
        self.assertIn('does not show the title', self.errors())
        self.assertEqual(self.rows(), [(None, 'journal-article', self.entry.filename)])
        self.assertEqual(nodoi.identifiers(self.entry.id), ['handle:1234/5678'])

    def test_a_doi_already_in_the_library(self):
        other = os.path.join(self.settings.download_dir, 'other.pdf')
        shutil.copy(pdf(PROXY_PDF), other)
        with open(other, 'ab') as f:
            f.write(b'% another copy\n')
        cmd.import_file(other, PROXY_DOI)
        self.assertIsNone(nodoi.set_doi(self.entry.filename, PROXY_DOI))
        self.assertIn('is already in the library as', self.errors())
        self.assertEqual(len(self.rows()), 2)

    def test_only_for_entries_without_a_doi(self):
        stored = nodoi.set_doi(self.entry.filename, PROXY_DOI)
        self.assertIsNone(nodoi.set_doi(stored.filename, PROXY_DOI))
        self.assertIn('is not an entry without a DOI', self.errors())


class BibtexTests(NoDoiTest):
    def test_each_kind(self):
        for kind in KINDS:
            with self.subTest(kind=kind):
                stored = self.import_kind(kind)
                article = self.settings.store.get_article_by_filename(stored.filename)
                [entry] = xtex.article_to_bibtex(article).values()
                for field in BIBTEX[kind]:
                    self.assertIn(field, entry)
                self.assertNotIn('doi=', entry)

    def test_a_default_container_is_left_out(self):
        for kind, default in (('other', 'Other documents'), ('manual', 'Manuals')):
            with self.subTest(kind=kind):
                stored = self.import_kind(kind, container=None)
                article = self.settings.store.get_article_by_filename(stored.filename)
                [entry] = xtex.article_to_bibtex(article).values()
                self.assertNotIn(default, entry)


class ReportTests(NoDoiTest):
    def test_report(self):
        cmd.import_tags = ('imp',)
        thesis = self.import_kind('thesis')
        report = self.import_kind('report')
        cmd.import_file(pdf(PROXY_PDF), PROXY_DOI)
        # A manuscript is filed under its paper's DOI, so it is not listed
        manuscript = os.path.join(self.settings.download_dir, 'manuscript.pdf')
        shutil.copy(pdf(PROXY_PDF), manuscript)
        with open(manuscript, 'ab') as f:
            f.write(b'% the manuscript\n')
        cmd.import_manuscript(manuscript, PROXY_DOI)
        out = io.StringIO()
        found = nodoi.report(out=out)
        self.assertEqual(sorted(e['filename'] for e in found), sorted([thesis.filename, report.filename]))
        self.assertIn('2 entries without a DOI.', out.getvalue())
        self.assertIn('report:SAND92-1382', out.getvalue())
        self.assertIn('tags: imp', out.getvalue())
        out = io.StringIO()
        [entry] = nodoi.report(find='sand92-1382', as_json=True, out=out)
        self.assertEqual(json.loads(out.getvalue())[0]['filename'], report.filename)
        self.assertEqual(entry['identifiers'], ['report:SAND92-1382'])
        self.assertEqual([e['filename'] for e in nodoi.entries('rupke')], [thesis.filename])
        self.assertEqual(nodoi.entries('nothing like it'), [])


class DoiExpectedTests(NoDoiTest):
    """Entries marked as not expected to have a DOI, and the search for the DOIs of the rest"""
    def setUp(self):
        super().setUp()
        self.notes = self.import_kind('lecture-notes', doi_expected=False)
        self.thesis = self.import_kind('thesis')
        self.assertIsNotNone(self.notes, self.errors())

    def search(self, found, **kw):
        out = io.StringIO()
        titles = []
        with mock.patch.object(cmd, 'get_titled_articles',
                               side_effect=lambda t: titles.append(t) or found.get(t, [])), \
                mock.patch('sys.stderr', io.StringIO()):
            results = nodoi.search(out=out, **kw)
        return results, titles, out.getvalue()

    def test_marked_at_import_and_reported(self):
        self.assertTrue(self.settings.store.db.is_doi_not_expected(self.notes.id))
        self.assertFalse(self.settings.store.db.is_doi_not_expected(self.thesis.id))
        out = io.StringIO()
        found = {e['filename']: e['doi_expected'] for e in nodoi.report(out=out)}
        self.assertEqual(found, {self.notes.filename: False, self.thesis.filename: True})
        self.assertEqual(out.getvalue().count('no DOI expected'), 1)

    def test_mark_and_undo(self):
        db = self.settings.store.db
        self.assertEqual(nodoi.mark_doi_expected([self.thesis.filename]), 1)
        self.assertTrue(db.is_doi_not_expected(self.thesis.id))
        # Again changes nothing, and a path in the mount is taken by its name
        self.assertEqual(nodoi.mark_doi_expected(['/somewhere/docs/' + self.thesis.filename]), 0)
        self.assertEqual(nodoi.mark_doi_expected([self.thesis.filename, self.notes.filename], expected=True), 2)
        self.assertFalse(db.is_doi_not_expected(self.thesis.id) or db.is_doi_not_expected(self.notes.id))
        self.assertEqual(nodoi.mark_doi_expected([self.thesis.filename], expected=True), 0)

    def test_only_entries_without_a_doi(self):
        cmd.import_file(pdf(PROXY_PDF), PROXY_DOI)
        stored = self.settings.store.get_article_by_doi(PROXY_DOI)
        self.assertEqual(nodoi.mark_doi_expected([stored.filename, 'nothing.pdf']), 0)
        self.assertIn('has a DOI: doi:%s' % PROXY_DOI, self.errors())
        self.assertIn('Unable to find article for file nothing.pdf', self.errors())
        self.assertFalse(self.query('SELECT * FROM doi_not_expected WHERE article_id=%d' % stored.id))

    def test_removing_an_entry_drops_its_mark(self):
        self.settings.store.remove_article(self.settings.store.get_article_by_filename(self.notes.filename))
        self.assertEqual(self.query('SELECT * FROM doi_not_expected'), [])

    def test_search_leaves_marked_entries_out(self):
        from . import fixtures
        work = fixtures.parse_fixture(PROXY_DOI)
        title = KINDS['thesis'][1]['title']
        results, titles, out = self.search({title: [work]})
        self.assertEqual(titles, [title])
        [(entry, [candidate])] = results
        self.assertEqual((entry['filename'], candidate['doi'], candidate['shared_authors']),
                         (self.thesis.filename, PROXY_DOI, []))
        self.assertIn('no author in common', out)
        self.assertNotIn('xlibris set-doi', out)
        self.assertIn('Searched 1 entries; 0 have a work found with an author in common', out)
        self.assertIn('Left out 1 entries not expected to have a DOI (--force searches them too)', out)
        # Forced, the notes are searched too, and find nothing
        results, titles, out = self.search({}, force=True)
        self.assertEqual(sorted(titles), sorted([title, KINDS['lecture-notes'][1]['title']]))
        self.assertIn('no work with a close title', out)
        self.assertNotIn('Left out', out)

    def test_search_gives_the_command_for_a_work_with_an_author_in_common(self):
        from . import fixtures
        work = fixtures.parse_fixture(PROXY_DOI)
        # The thesis's author, written out, is one of the work's
        work.authors[0].surname = 'Rüpke'
        title = KINDS['thesis'][1]['title']
        results, _, out = self.search({title: [work]}, find='rupke')
        self.assertEqual(results[0][1][0]['shared_authors'], ['Rüpke'])
        self.assertIn('      xlibris set-doi %s %s\n' % (shlex.quote(self.thesis.filename), PROXY_DOI), out)
        self.assertIn('Searched 1 entries; 1 have', out)
        # As JSON, only JSON is printed
        results, _, out = self.search({title: [work]}, find='rupke', as_json=True)
        [entry] = json.loads(out)
        self.assertEqual((entry['filename'], entry['found'][0]['doi']), (self.thesis.filename, PROXY_DOI))

    def test_set_twice_is_one_mark(self):
        db = self.settings.store.db
        db.set_doi_not_expected(self.thesis.id, '2026-12-17T10:00:00')
        db.set_doi_not_expected(self.thesis.id, '2026-12-17T11:00:00')
        self.assertEqual(self.query('SELECT marked_at FROM doi_not_expected WHERE article_id=%d' % self.thesis.id),
                         [('2026-12-17T10:00:00',)])

    def test_options_in_the_help(self):
        from .test_agent_import import CommandLineTests as AgentCommandLine
        script_help = AgentCommandLine.script_help
        self.assertIn('--no-doi-expected', script_help(self, 'import'))
        nodoi_help = script_help(self, 'nodoi')
        self.assertIn('--search', nodoi_help)
        self.assertIn('--force', nodoi_help)
        self.assertIn('--undo', script_help(self, 'no-doi-expected'))

    def test_command_line(self):
        script = load_script()
        def run(func, **kw):
            try:
                with mock.patch('sys.stderr', io.StringIO()) as err:
                    func(argparse.Namespace(**kw))
            except SystemExit as e:
                return e.code, err.getvalue()
            return 0, err.getvalue()
        self.assertEqual(run(script.nodoi_report, find=None, search=False, force=True, json=False),
                         (2, '--force is for --search.\n'))
        self.assertEqual(run(script.no_doi_expected, source=[self.thesis.filename], undo=False)[0], 0)
        self.assertTrue(self.settings.store.db.is_doi_not_expected(self.thesis.id))
        self.assertEqual(run(script.no_doi_expected, source=[self.thesis.filename], undo=True)[0], 0)
        self.assertFalse(self.settings.store.db.is_doi_not_expected(self.thesis.id))


class CommandLineTests(NoDoiTest):
    def run_import(self, source, **kw):
        script = load_script()
        args = dict(source=[source], method='guess', tags=['imp'], doi=None, manuscript_of=None,
                    pdf_title=None, doi_printed=False, no_doi=None, title=None, authors=None, year=None,
                    container=None, publisher=None, place=None, date=None, volume=None, issue=None,
                    pages=None, degree=None, ids=None, url=None, supplement_of=None)
        args.update(kw)
        try:
            with mock.patch('sys.stderr', io.StringIO()):
                script.import_document(argparse.Namespace(**args))
        except SystemExit as e:
            return e.code
        return 0

    def test_exit_status(self):
        lines, details = KINDS['report']
        path = self.make_pdf(lines)
        self.assertEqual(self.run_import(path, no_doi='report', **dict(details, title='Not this title')), 1)
        self.assertEqual(self.run_import(path, no_doi='report', **dict(details, year='nineteen')), 2)
        self.assertEqual(self.run_import(path, no_doi='report', doi=PROXY_DOI, **details), 2)
        self.assertEqual(self.run_import(path, title='Only with --no-doi'), 2)
        self.assertEqual(self.run_import(path, no_doi_expected=True), 2)
        self.assertEqual(self.run_import(path, no_doi='report', **details), 0)
        self.assertEqual(len(self.rows()), 1)


class TypedAuthorTests(NoDoiTest):
    """A typed name joins the one person it may be, rather than making another"""
    def person_of(self, name):
        import xlibris.authors as xauthors
        return xauthors.people_named(self.settings.store, name)

    def another(self, kind, mark, **changes):
        """Imports another file of a kind: the same page with mark added"""
        lines, details = KINDS[kind]
        stored = nodoi.import_document(self.make_pdf(lines + [mark], '%s-%s.pdf' % (kind, mark)), kind,
                                       **dict(details, **changes))
        self.assertIsNotNone(stored, self.errors())
        return stored

    def test_a_typed_name_joins_the_one_person_it_may_be(self):
        self.import_kind('chapter', authors=['Wesseling, P.'])
        notes = self.import_kind('lecture-notes')
        self.assertIsNotNone(notes, self.errors())
        [p] = self.person_of('Wesseling, P.')
        self.assertEqual(self.person_of('Wesseling, Pieter'), [p])
        self.assertIn('Wesseling, Pieter is taken as #%d Wesseling, P., the only person' % p, self.output())
        [link] = self.settings.store.db.get_article_links(notes.id)
        self.assertEqual(link['placed_by'], 'similar')
        # And undone as any spelling is
        import xlibris.authors as xauthors
        xauthors.alias_undo(self.settings.store, ['Wesseling, Pieter'])
        self.assertNotEqual(self.person_of('Wesseling, Pieter'), [p])

    def test_accents_and_case_are_ignored(self):
        self.import_kind('thesis')
        self.another('thesis', 'again', authors=['Rupke, Lars'], ids=[], degree='masters')
        self.assertEqual(self.person_of('Rupke, Lars'), self.person_of('Rüpke, Lars H.'))

    def test_two_people_it_may_be_are_left_for_lint(self):
        self.import_kind('chapter', authors=['Wesseling, P.'])
        self.import_kind('lecture-notes', authors=['Wesseling, Pieter'], title='Multigrid methods, lecture 3: Smoothing')
        import xlibris.authors as xauthors
        xauthors.alias_undo(self.settings.store, ['Wesseling, Pieter'])
        # Now two people, P. and Pieter, either of whom 'Wesseling, P. W.' may be
        self.another('lecture-notes', '2005', authors=['Wesseling, P. W.'], year='2005')
        self.assertNotIn('Wesseling, P. W. is taken', self.output())
        self.assertEqual(len(self.person_of('Wesseling, P. W.')), 1)
        self.assertNotIn(self.person_of('Wesseling, P. W.')[0],
                         self.person_of('Wesseling, P.') + self.person_of('Wesseling, Pieter'))

    def test_an_exact_name_is_placed_as_before(self):
        self.import_kind('chapter')
        notes = self.import_kind('lecture-notes')
        [link] = self.settings.store.db.get_article_links(notes.id)
        self.assertEqual(link['placed_by'], 'name')
        self.assertNotIn('is taken as', self.output())


class GuidanceTests(NoDoiTest):
    def test_guidance(self):
        guidance = cmd.agent_guidance()
        for words in ('--no-doi', 'xlibris find-doi', 'DataCite', 'wait for', 'set-doi', 'xlibris nodoi',
                      '--supplement-of', '--id'):
            self.assertIn(words, guidance)


class SchemaTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.db = os.path.join(self.dir, 'xlibris.sql3')

    def dump(self):
        conn = sqlite3.connect(self.db)
        try:
            return [line for line in conn.iterdump()]
        finally:
            conn.close()

    def test_down_and_up_again(self):
        db = xldb.XLibrisDB(self.db)
        store = xlstore.XLibrisStore(db)
        article = xlstore.Article(PROXY_DOI, 'A paper', None, 'paper.pdf', 1, 2)
        article.issue = xlstore.Issue('1', '2')
        article.issue.journal = xlstore.Journal('Nature', 'Nat')
        article.authors.append(xlstore.Author('Mark', 'Jellinek'))
        store.store_article(article)
        self.assertEqual(xldb.schema_version(self.db), xldb.SCHEMA_VERSION)
        self.assertTrue(xldb.downgrade(self.db, 3))
        self.assertEqual(xldb.schema_version(self.db), 3)
        version_3 = self.dump()
        self.assertFalse(any('identifier' in line or 'check_setting' in line for line in version_3))
        self.assertFalse(any('orcid' in line or 'author_distinct' in line for line in version_3))
        # Opened by this xlibris again, it is upgraded, the rows unchanged
        xldb.XLibrisDB(self.db)
        self.assertEqual(xldb.schema_version(self.db), xldb.SCHEMA_VERSION)
        new = ('identifier', 'check_setting', 'author', 'doi_not_expected', 'wanted_', 'not_wanted')
        self.assertEqual([l for l in self.dump() if not any(n in l for n in new)],
                         [l for l in version_3 if 'author' not in l])
        self.assertEqual([(r['given_name'], r['surname']) for r in xldb.XLibrisDB(self.db).get_all_author()],
                         [('Mark', 'Jellinek')])
        # And to 4, keeping the identifier table
        self.assertTrue(xldb.downgrade(self.db, 4))
        self.assertEqual(xldb.schema_version(self.db), 4)
        self.assertTrue(any('identifier' in line for line in self.dump()))
        self.assertFalse(any('check_setting' in line for line in self.dump()))
        self.assertIsNone(xldb.downgrade(self.db, 4))
        # A backup was made
        self.assertTrue([f for f in os.listdir(self.dir) if f.endswith('.bak')])

    def test_to_6_drops_the_marks(self):
        db = xldb.XLibrisDB(self.db)
        db.set_doi_not_expected(1, '2026-12-17T10:00:00')
        db.add_author('Bob', 'Smith')
        db.add_author('Bob', 'Smith')
        # Two people may share a name in 6, so that is no reason to refuse
        self.assertTrue(xldb.downgrade(self.db, 6))
        self.assertEqual(xldb.schema_version(self.db), 6)
        self.assertFalse(any('doi_not_expected' in line for line in self.dump()))
        self.assertIsNone(xldb.downgrade(self.db, 6))
        # And up again, with no marks
        self.assertFalse(xldb.XLibrisDB(self.db).is_doi_not_expected(1))
        self.assertEqual(xldb.schema_version(self.db), xldb.SCHEMA_VERSION)

    def test_refused_with_entries_without_a_doi(self):
        db = xldb.XLibrisDB(self.db)
        db.add_identifier(1, 'report', 'X-1', 'X1')
        with self.assertRaises(xldb.DowngradeError):
            xldb.downgrade(self.db, 3)
        self.assertEqual(xldb.schema_version(self.db), xldb.SCHEMA_VERSION)

    def test_refused_with_the_newer_kinds(self):
        for kind in ('poster', 'slides', 'manual', 'other'):
            with self.subTest(kind=kind):
                path = os.path.join(self.dir, kind + '.sql3')
                db = xldb.XLibrisDB(path)
                store = xlstore.XLibrisStore(db)
                article = xlstore.Article('10.9999/%s' % kind, 'A %s' % kind, None, '%s.pdf' % kind, 1, 2,
                                          type=kind)
                article.issue = xlstore.Issue('', '')
                article.issue.journal = xlstore.Journal('Somewhere', 'Sw')
                store.store_article(article)
                with self.assertRaises(xldb.DowngradeError):
                    xldb.downgrade(path, 3)

    def test_refused_with_check_settings(self):
        db = xldb.XLibrisDB(self.db)
        db.add_check_setting(1, '2026-12-17T10:00:00', 'title threshold 0.50 (default 0.85)', '{}')
        for version in (3, 4):
            with self.assertRaises(xldb.DowngradeError):
                xldb.downgrade(self.db, version)
        self.assertEqual(xldb.schema_version(self.db), xldb.SCHEMA_VERSION)

    def test_to_5_drops_orcids(self):
        db = xldb.XLibrisDB(self.db)
        a = db.add_author('Mark', 'Jellinek', orcid='0000-0002-1825-0097', orcid_source='crossref')
        b = db.add_author('David', 'Bercovici')
        db.add_distinct(a, b, '2026-12-17T10:00:00')
        self.assertTrue(xldb.downgrade(self.db, 5))
        self.assertEqual(xldb.schema_version(self.db), 5)
        dump = self.dump()
        self.assertFalse(any('orcid' in line or 'author_distinct' in line or 'placed_by' in line
                             for line in dump))
        self.assertTrue(any('UNIQUE (given_name,surname)' in line for line in dump))
        self.assertTrue(any("'Jellinek'" in line for line in dump))

    def test_to_5_refused_while_two_people_share_a_name(self):
        db = xldb.XLibrisDB(self.db)
        db.add_author('Bob', 'Smith')
        db.add_author('Bob', 'Smith')
        with self.assertRaisesRegex(xldb.DowngradeError, 'Smith, Bob'):
            xldb.downgrade(self.db, 5)
        self.assertEqual(xldb.schema_version(self.db), xldb.SCHEMA_VERSION)
        self.assertFalse([f for f in os.listdir(self.dir) if f.endswith('.bak')])


class FindDoiTests(NoDoiTest):
    def test_lists_close_titles(self):
        from . import fixtures
        found = fixtures.parse_fixture(PROXY_DOI)
        with mock.patch.object(cmd, 'get_titled_articles', return_value=[found]) as search:
            out = io.StringIO()
            rows = nodoi.find_doi('Seismic tremors and magma wagging during explosive volcanism', out=out)
        search.assert_called_once_with('Seismic tremors and magma wagging during explosive volcanism')
        self.assertEqual([(r['doi'], r['year'], r['similarity']) for r in rows], [(PROXY_DOI, 2011, 1.0)])
        self.assertIn('doi:%s  Jellinek, Bercovici, 2011' % PROXY_DOI, out.getvalue())
        with mock.patch.object(cmd, 'get_titled_articles', return_value=[]):
            out = io.StringIO()
            self.assertEqual(nodoi.find_doi('Nothing like it', as_json=True, out=out), [])
            self.assertEqual(json.loads(out.getvalue()), [])


class ProgressTests(unittest.TestCase):
    """What a command prints, such as JSON, is not mixed with its progress"""
    def test_progress_goes_to_standard_error(self):
        import xlibris.interaction as xinteraction
        out, err = io.StringIO(), io.StringIO()
        terminal = xinteraction.TerminalInteraction(out=out, err=err)
        progress = terminal.event('Extracting metadata from CrossRef')
        progress.start()
        progress.progress(0.5)
        progress.end()
        self.assertEqual(out.getvalue(), '')
        self.assertTrue(err.getvalue().startswith('Extracting metadata from CrossRef\n['))
        # Not a terminal: no codes to hide the cursor
        self.assertNotIn('\x1b', err.getvalue())
