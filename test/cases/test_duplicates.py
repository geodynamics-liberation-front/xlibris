"""
What the library may hold twice: a published paper stored with its own
preprint's or manuscript's PDF, one paper under two forms of its DOI, and
one file under two entries; and the repairs for them.
"""
import argparse
import io
import os
import shutil
import subprocess
from unittest import mock

from . import fixtures
from .test_agent_import import AgentTest, load_script, pdf, PROXY_PDF, PROXY_DOI, OTHER_DOI
import xlibris.command as cmd
import xlibris.crossref as crossref
import xlibris.duplicates as xdup
import xlibris.fulltext as ft
import xlibris.nodoi as nodoi
import xlibris.pdf as xpdf
import xlibris.search as xsearch

PLACEHOLDER = 'Proxy for an article whose PDF was not available'
# A DOI of the 1990s with '<' and '>', which old xlibris stored without them
ANGLED_DOI = '10.1130/0091-7613(1995)023<0987:PLROTF>2.3.CO;2'


class DuplicateTest(AgentTest):
    def copy(self, name=PROXY_PDF, mark=None):
        """A copy of a test PDF that is not the same file as any other copy"""
        n = len(os.listdir(self.settings.download_dir))
        path = os.path.join(self.settings.download_dir, 'copy-%d.pdf' % n)
        shutil.copy(pdf(name) if not os.path.isabs(name) else name, path)
        with open(path, 'ab') as f:
            f.write(b'% copy ' + (mark or str(n)).encode() + b'\n')
        return path

    def entry(self, doi=None, filename=None):
        store = self.settings.store
        return store.get_article_by_doi(doi) if doi else store.get_article_by_filename(filename)

    def stored(self, article):
        return os.path.join(self.settings.doc_dir, article.filename)

    def text(self, article):
        return subprocess.run(['pdftotext', self.stored(article), '-'],
                              capture_output=True, text=True).stdout

    def tag_names(self, article):
        return sorted(t.name for t in self.entry(filename=article.filename).tags)

    def manuscript(self):
        [m] = self.settings.store.get_article_versions(PROXY_DOI)
        return m


class PublishedPdfTests(DuplicateTest):
    """The PDF found for the published paper of a preprint or manuscript"""

    def test_the_manuscript_again_from_open_access_is_refused(self):
        cmd.import_tags = ('imp',)
        manuscript = self.copy()

        def open_access(article):
            # Unpaywall gives the repository's copy: the manuscript itself
            served = os.path.join(self.settings.download_dir, 'served.pdf')
            shutil.copy(manuscript, served)
            return served
        with mock.patch.object(cmd, 'open_access_pdf', open_access):
            cmd.import_manuscript(manuscript, PROXY_DOI)
        paper = self.entry(PROXY_DOI)
        self.assertIn(PLACEHOLDER, self.text(paper))
        self.assertIn('is not the published paper: it is the same file as the manuscript', self.output())
        self.assertEqual(self.tag_names(paper), ['imp'])
        # The manuscript is stored, tagged, and not the placeholder
        m = self.manuscript()
        self.assertNotIn(PLACEHOLDER, self.text(m))
        self.assertEqual(self.tag_names(m), ['imp'])
        self.assertEqual(xdup.find()['published'], [])

    def test_a_pdf_with_an_arxiv_stamp_is_refused(self):
        stamped = xpdf.simple_pdf(['arXiv:1810.10105v2 [physics.geo-ph] 24 Oct 2018',
                                   'Seismic tremors and magma wagging during explosive volcanism'])
        self.addCleanup(os.unlink, stamped)
        self.web.add_pdf('https://doi.org/%s' % PROXY_DOI, stamped)
        cmd.import_manuscript(self.copy(), PROXY_DOI)
        self.assertIn(PLACEHOLDER, self.text(self.entry(PROXY_DOI)))
        self.assertIn('it has an arXiv stamp on its first page', self.output())

    def test_a_cover_sheet_is_refused(self):
        sheet = xpdf.simple_pdf(['This manuscript is a preprint and has been submitted for publication',
                                 'in Nature Geoscience. It has not undergone peer review.'])
        self.addCleanup(os.unlink, sheet)
        self.web.add_pdf('https://doi.org/%s' % PROXY_DOI, sheet)
        cmd.import_manuscript(self.copy(), PROXY_DOI)
        self.assertIn(PLACEHOLDER, self.text(self.entry(PROXY_DOI)))

    def test_the_published_pdf_is_kept(self):
        self.web.add_pdf('https://doi.org/%s' % PROXY_DOI, pdf('article_metadata_doi.pdf'))
        cmd.import_manuscript(self.copy(), PROXY_DOI)
        self.assertNotIn(PLACEHOLDER, self.text(self.entry(PROXY_DOI)))
        self.assertNotIn('not the published paper', self.output())


class PreprintMarksTests(DuplicateTest):
    def marks(self, *lines):
        path = xpdf.simple_pdf(list(lines))
        self.addCleanup(os.unlink, path)
        return xpdf.preprint_marks(path)

    def test_marks(self):
        self.assertEqual(self.marks('arXiv:physics/0410249v1 [physics.geo-ph] 29 Oct 2004'), 'an arXiv stamp')
        self.assertEqual(self.marks('Preprint submitted to Elsevier'), '"preprint"')
        self.assertEqual(self.marks('Submitted to Geophysical Journal International'), '"submitted to"')
        self.assertEqual(self.marks("Author's Accepted Manuscript"), '"manuscript"')
        self.assertEqual(self.marks('This is a non-peer reviewed preprint submitted to EarthArXiv'),
                         "a preprint server's cover sheet")

    def test_a_published_first_page(self):
        self.assertIsNone(self.marks('Manuscript received 12 March 1995; accepted 2 June 1995',
                                     'Geology, v. 23, p. 987-990, November 1995'))
        self.assertIsNone(xpdf.preprint_marks(pdf(PROXY_PDF)))

    def test_a_thesis_title_page(self):
        self.assertIsNone(self.marks('A dissertation submitted to', 'ETH Zurich', 'for the degree of',
                                     'Doctor of Sciences'))
        self.assertIsNone(self.marks('Thesis submitted to the University of Leeds'))
        self.assertIsNone(self.marks('submitted to the Faculty of the Graduate School of the',
                                     'University of Minnesota in partial fulfillment of the requirements'))
        # A paper submitted to a journal still is a mark
        self.assertEqual(self.marks('This thesis chapter was published.', 'Submitted to Nature'),
                         '"submitted to"')

    def test_a_thesis_entry_is_not_listed(self):
        page = xpdf.simple_pdf(['Seismic tremors and magma wagging during explosive volcanism',
                                'Submitted to the Faculty of Graduate Studies'])
        self.addCleanup(os.unlink, page)
        article = fixtures.parse_fixture(PROXY_DOI)
        cmd.import_article(article, page)
        self.assertEqual(len(xdup.find()['looks_like_preprint']), 1)
        db = self.settings.store.db
        paper = self.entry(PROXY_DOI)
        db.update_article(paper.id, paper.doi, paper.title, paper.url, paper.filename, paper.first_page,
                          paper.last_page, 'phd-thesis', paper.issue.id, paper.version_of, paper.pdf_title)
        self.assertEqual(xdup.find()['looks_like_preprint'], [])

    def test_the_preprint_doi_printed(self):
        path = xpdf.simple_pdf(['https://doi.org/10.31223/X51K5G'])
        self.addCleanup(os.unlink, path)
        self.assertEqual(xpdf.preprint_marks(path, '10.31223/X51K5G'), "the preprint's DOI, 10.31223/X51K5G")


class RepairTests(DuplicateTest):
    def damaged(self):
        """A paper whose stored PDF is the same file as its manuscript's, as old imports left them"""
        cmd.import_tags = ('imp', 'dewatering')
        cmd.import_file(self.copy(), PROXY_DOI)
        cmd.import_tags = ('imp',)
        cmd.import_manuscript(self.copy(), PROXY_DOI)
        paper, manuscript = self.entry(PROXY_DOI), self.manuscript()
        shutil.copyfile(self.stored(manuscript), self.stored(paper))
        xsearch.store_text(paper)
        return paper, manuscript

    def test_listed(self):
        paper, manuscript = self.damaged()
        found = xdup.find()
        self.assertEqual([(p.filename, v.filename) for p, v in found['published']],
                         [(paper.filename, manuscript.filename)])
        self.assertEqual(found['same_file'], [])
        out = io.StringIO()
        xdup.report(found, out)
        self.assertIn('holds the same file as its manuscript, %s' % manuscript.filename, out.getvalue())
        # Listing changes nothing
        self.assertNotIn(PLACEHOLDER, self.text(paper))

    def test_repair_leaves_the_manuscript_and_tags(self):
        paper, manuscript = self.damaged()
        before = nodoi.file_hash(self.stored(manuscript))
        self.assertEqual(xdup.repair(xdup.find(), io.StringIO()), 1)
        self.assertIn(PLACEHOLDER, self.text(paper))
        self.assertEqual(self.entry(filename=paper.filename).doi, PROXY_DOI)
        self.assertEqual(nodoi.file_hash(self.stored(manuscript)), before)
        self.assertEqual(self.tag_names(paper), ['dewatering', 'imp'])
        self.assertEqual(self.tag_names(manuscript), ['imp'])
        # Search no longer finds the manuscript's passages under the paper
        self.assertEqual(xsearch.text_store().document(paper.id)[1], ft.PLACEHOLDER)
        self.assertEqual(xdup.find()['published'], [])

    def test_command(self):
        paper, manuscript = self.damaged()
        script = load_script()
        out = io.StringIO()
        with mock.patch('sys.stdout', out):
            script.duplicates(argparse.Namespace(repair=False, json=False))
        self.assertNotIn(PLACEHOLDER, self.text(paper))
        with mock.patch('sys.stdout', out):
            script.duplicates(argparse.Namespace(repair=True, json=False))
        self.assertIn('1 published paper is now a placeholder', out.getvalue())
        self.assertIn(PLACEHOLDER, self.text(paper))

    def test_placeholder_command(self):
        cmd.import_file(self.copy(), PROXY_DOI)
        paper = self.entry(PROXY_DOI)
        with mock.patch('sys.stdout', io.StringIO()):
            load_script().placeholder(argparse.Namespace(source=[paper.filename]))
        self.assertIn(PLACEHOLDER, self.text(paper))

    def test_a_published_pdf_that_looks_like_a_preprint_is_listed(self):
        stamped = xpdf.simple_pdf(['arXiv:1810.10105v2 [physics.geo-ph] 24 Oct 2018',
                                   'Seismic tremors and magma wagging during explosive volcanism'])
        self.addCleanup(os.unlink, stamped)
        article = fixtures.parse_fixture(PROXY_DOI)
        cmd.import_article(article, stamped)
        [(paper, why)] = xdup.find()['looks_like_preprint']
        self.assertEqual((paper.doi, why), (PROXY_DOI, 'an arXiv stamp'))


class SameFileTests(DuplicateTest):
    def test_a_file_stored_as_another_paper_is_refused(self):
        cmd.import_tags = ('imp',)
        cmd.import_file(pdf(PROXY_PDF), PROXY_DOI)
        cmd.import_tags = ('other',)
        returned = cmd.import_article(fixtures.parse_fixture(OTHER_DOI), pdf(PROXY_PDF))
        self.assertIsNone(returned)
        self.assertEqual(self.dois(), [PROXY_DOI])
        self.assertEqual(self.tags(), [(PROXY_DOI, 'imp')])
        stored = self.entry(PROXY_DOI).filename
        self.assertIn('is the same file as %s, already in the library as doi:%s, so it was not imported '
                      'as doi:%s, and nothing was tagged' % (stored, PROXY_DOI, OTHER_DOI), self.output())

    def test_the_same_paper_again_is_tagged(self):
        cmd.import_file(pdf(PROXY_PDF), PROXY_DOI)
        cmd.import_tags = ('again',)
        cmd.import_file(pdf(PROXY_PDF), PROXY_DOI)
        self.assertEqual(self.tags(), [(PROXY_DOI, 'again')])
        self.assertIn('already in the library, tagged again', self.output())

    def test_a_manuscript_that_is_the_paper_file_exits_1(self):
        cmd.import_file(pdf(PROXY_PDF), PROXY_DOI)
        script = load_script()
        args = argparse.Namespace(source=[pdf(PROXY_PDF)], method='guess', tags=['imp'], doi=None,
                                  manuscript_of=PROXY_DOI)
        with mock.patch('sys.stderr', io.StringIO()), mock.patch('sys.stdout', io.StringIO()):
            with self.assertRaises(SystemExit) as e:
                script.import_document(args)
        self.assertEqual(e.exception.code, 1)
        self.assertEqual(self.query("SELECT count(*) FROM article WHERE type='manuscript'"), [(0,)])
        self.assertIn('so it was not imported as manuscript of doi:%s' % PROXY_DOI, self.output())

    def test_listed(self):
        cmd.import_file(pdf(PROXY_PDF), PROXY_DOI)
        paper = self.entry(PROXY_DOI)
        cmd.import_article(fixtures.parse_fixture(OTHER_DOI), pdf('article_metadata_title.pdf'))
        other = self.entry(OTHER_DOI)
        shutil.copyfile(self.stored(paper), self.stored(other))
        found = xdup.find()
        self.assertEqual([sorted(a.doi for a in g) for g in found['same_file']], [sorted([PROXY_DOI, OTHER_DOI])])
        self.assertEqual(found['published'], [])
        self.assertEqual(found['doi_forms'], [])


def unixref_as(doi):
    """fetch_unixref, giving the captured record of PROXY_DOI as the record of doi"""
    def fetch(asked):
        if asked.lower() not in (doi.lower(), PROXY_DOI.lower()):
            return fixtures.captured_unixref(asked)
        text = fixtures.read_fixture(PROXY_DOI)
        escaped = doi.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
        return text.replace('<doi>%s</doi>' % PROXY_DOI, '<doi>%s</doi>' % escaped)
    return fetch


class DoiFormTests(DuplicateTest):
    def test_a_doi_with_angle_brackets_is_stored_whole(self):
        with mock.patch.object(crossref, 'fetch_unixref', unixref_as(ANGLED_DOI)):
            cmd.import_file(self.copy(), ANGLED_DOI)
        self.assertEqual(self.dois(), [ANGLED_DOI])
        self.assertIn('<0987:PLROTF>', self.entry(ANGLED_DOI).filename)

    def test_a_doi_in_another_case_tags_the_entry(self):
        cmd.import_tags = ('first',)
        with mock.patch.object(crossref, 'fetch_unixref', unixref_as(ANGLED_DOI)):
            cmd.import_file(self.copy(), ANGLED_DOI)
        before = self.entry(ANGLED_DOI).filename
        cmd.import_tags = ('second',)
        # CrossRef's search gives some DOIs in lower case
        with mock.patch.object(crossref, 'fetch_unixref', unixref_as(ANGLED_DOI.lower())):
            cmd.import_file(self.copy(), ANGLED_DOI.lower())
        self.assertEqual(self.dois(), [ANGLED_DOI])
        self.assertEqual(self.entry(ANGLED_DOI).filename, before)
        self.assertEqual(sorted(os.listdir(self.settings.doc_dir)), [before])
        self.assertEqual(self.tag_names(self.entry(ANGLED_DOI)), ['first', 'second'])

    def pair(self, keep_doi, drop_doi):
        """Two entries for one paper, as old xlibris could leave them"""
        cmd.import_tags = ('kept',)
        with mock.patch.object(crossref, 'fetch_unixref', unixref_as(keep_doi)):
            cmd.import_file(self.copy(), keep_doi)
        cmd.import_tags = ('dropped',)
        cmd.import_article(fixtures.parse_fixture(OTHER_DOI), pdf('article_metadata_title.pdf'))
        self.query_update('UPDATE article SET doi=? WHERE doi=?', (drop_doi, OTHER_DOI))
        keep = self.entry(filename=self.entry(keep_doi).filename)
        drop = [a for a in xdup._articles() if a.doi == drop_doi][0]
        return keep, drop

    def query_update(self, sql, values):
        import sqlite3
        conn = sqlite3.connect(self.settings.db_file)
        with conn:
            conn.execute(sql, values)
        conn.close()

    def test_a_lost_angle_bracket_pair_is_merged(self):
        stripped = '10.1130/0091-7613(1995)0232.3.CO;2'
        keep, drop = self.pair(ANGLED_DOI, stripped)
        # A manuscript of the stripped DOI becomes the kept paper's
        cmd.import_article(self.manuscript_of(stripped), self.copy())
        [(k, d)] = xdup.find()['doi_forms']
        self.assertEqual((k.doi, d.doi), (ANGLED_DOI, stripped))
        xdup.merge(k, d, io.StringIO())
        self.assertEqual(sorted(self.dois(), key=str), [ANGLED_DOI, None])
        self.assertEqual(self.tag_names(keep), ['dropped', 'kept'])
        self.assertFalse(os.path.exists(self.stored(drop)))
        self.assertTrue(os.path.exists(self.stored(keep)))
        self.assertEqual(self.query("SELECT version_of FROM article WHERE type='manuscript'"), [(ANGLED_DOI,)])

    def manuscript_of(self, doi):
        article = fixtures.parse_fixture(PROXY_DOI)
        article.version_of, article.doi, article.type = doi, None, 'manuscript'
        return article

    def test_a_case_pair_is_merged(self):
        keep, drop = self.pair(ANGLED_DOI, ANGLED_DOI.lower())
        [(k, d)] = xdup.find()['doi_forms']
        self.assertEqual({k.id, d.id}, {keep.id, drop.id})
        out = io.StringIO()
        with mock.patch('sys.stdout', out):
            load_script().merge(argparse.Namespace(keep=keep.filename, drop=drop.filename))
        self.assertEqual(self.dois(), [ANGLED_DOI])
        self.assertEqual(self.tag_names(keep), ['dropped', 'kept'])
        self.assertIn('Merged %s into %s' % (drop.filename, keep.filename), out.getvalue())

    def test_versions_are_found_in_any_case(self):
        with mock.patch.object(crossref, 'fetch_unixref', unixref_as(ANGLED_DOI)):
            cmd.import_file(self.copy(), ANGLED_DOI)
        cmd.import_article(self.manuscript_of(ANGLED_DOI.lower()), self.copy())
        [m] = self.settings.store.get_article_versions(ANGLED_DOI)
        self.assertEqual(m.version_of, ANGLED_DOI.lower())

    def test_different_papers_are_not_merged(self):
        cmd.import_file(pdf(PROXY_PDF), PROXY_DOI)
        cmd.import_article(fixtures.parse_fixture(OTHER_DOI), pdf('article_metadata_title.pdf'))
        with self.assertRaises(xdup.MergeError):
            xdup.merge(self.entry(PROXY_DOI), self.entry(OTHER_DOI), io.StringIO())
        self.assertEqual(sorted(self.dois()), sorted([PROXY_DOI, OTHER_DOI]))
