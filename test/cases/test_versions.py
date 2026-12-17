"""Preprints and author manuscripts: versions of a published paper."""
import argparse
import os
import shutil

from . import fixtures
from .test_agent_import import AgentTest, load_script, pdf, PROXY_PDF, PROXY_DOI, OTHER_DOI
import xlibris.command as cmd
import xlibris.tex as xtex
import xlibris.xlibris_store as xlstore


class ManuscriptTests(AgentTest):
    def rows(self):
        """The manuscripts"""
        return self.query("SELECT doi, type, version_of, filename FROM article "
                          "WHERE type='manuscript' ORDER BY id")

    def test_stored_without_a_doi_and_linked_to_the_paper(self):
        cmd.import_tags = ('imp',)
        cmd.import_manuscript(pdf(PROXY_PDF), PROXY_DOI)
        [(doi, type, version_of, filename)] = self.rows()
        self.assertIsNone(doi)
        self.assertEqual(type, 'manuscript')
        self.assertEqual(version_of, PROXY_DOI)
        # Named after the paper, so it sorts beside it, but marked
        self.assertIn('manuscript-of-' + PROXY_DOI.replace('/', '\\'), filename)
        self.assertTrue(os.path.exists(os.path.join(self.settings.doc_dir, filename)))
        self.assertIn((None, 'imp'), self.tags())

    def test_the_published_paper_is_a_separate_entry(self):
        cmd.import_file(pdf(PROXY_PDF), PROXY_DOI)
        # Another file: the same file is never stored twice
        manuscript = os.path.join(self.settings.download_dir, 'manuscript.pdf')
        shutil.copy(pdf(PROXY_PDF), manuscript)
        with open(manuscript, 'ab') as f:
            f.write(b'% the manuscript\n')
        cmd.import_manuscript(manuscript, PROXY_DOI)
        rows = self.query('SELECT doi, type, version_of, filename FROM article ORDER BY id')
        self.assertEqual([(d, t, v) for d, t, v, _ in rows],
                         [(PROXY_DOI, 'journal-article', None), (None, 'manuscript', PROXY_DOI)])
        self.assertNotEqual(rows[0][3], rows[1][3])
        store = self.settings.store
        paper = store.get_article_by_doi(PROXY_DOI)
        [manuscript] = store.get_article_versions(paper)
        self.assertEqual(manuscript.type, xlstore.MANUSCRIPT)
        self.assertEqual(store.get_published_version(manuscript).id, paper.id)

    def test_importing_it_again_updates_the_same_entry(self):
        cmd.import_tags = ('imp',)
        cmd.import_manuscript(pdf(PROXY_PDF), PROXY_DOI)
        cmd.import_tags = ('cold_nose',)
        cmd.import_manuscript(pdf(PROXY_PDF), PROXY_DOI)
        self.assertEqual(len(self.rows()), 1)
        self.assertEqual(self.tags(), [(None, 'cold_nose'), (None, 'imp'),
                                       (PROXY_DOI, 'cold_nose'), (PROXY_DOI, 'imp')])

    def test_the_title_is_checked(self):
        cmd.import_manuscript(pdf(PROXY_PDF), OTHER_DOI)
        self.assertEqual(self.rows(), [])
        self.assertIn('does not show the title', cmd._interaction.err.getvalue())

    def test_a_settings_file_naming_by_doi_still_works(self):
        # As older settings files do: they know nothing of manuscripts
        self.settings.format_filename = lambda a: 'paper-' + a.doi.replace('/', '\\')
        cmd.import_manuscript(pdf(PROXY_PDF), PROXY_DOI)
        [(_, _, _, filename)] = self.rows()
        self.assertEqual(filename, 'paper-manuscript-of-' + PROXY_DOI.replace('/', '\\') + '.pdf')

    def test_bibtex_says_whose_manuscript_it_is(self):
        cmd.import_manuscript(pdf(PROXY_PDF), PROXY_DOI)
        [(_, _, _, filename)] = self.rows()
        text = cmd.bibtex([filename], xtex.BIBTEX_KEY)
        self.assertTrue(text.startswith('@unpublished{'), text)
        self.assertIn('note={Author manuscript of doi:%s}' % PROXY_DOI, text)
        self.assertNotIn('doi={', text)
        self.assertNotIn('None', text)

    def test_edit_shows_what_it_is_and_keeps_its_type(self):
        import xlibris.edit as xedit
        cmd.import_manuscript(pdf(PROXY_PDF), PROXY_DOI)
        [(_, _, _, filename)] = self.rows()
        manuscript = self.settings.store.get_article_by_filename(filename)
        self.assertIn('# manuscript of doi:%s' % PROXY_DOI, xedit.form(manuscript))
        with self.assertRaises(xedit.EditError):
            xedit.changes(manuscript, {'type': 'journal-article'})
        # Other fields can change, and the PDF is renamed as for any paper
        self.assertTrue(cmd.edit(filename, ['abbreviation=Nat']))
        [(_, _, _, renamed)] = self.rows()
        self.assertIn('-Nat-', renamed)
        self.assertIn('manuscript-of-', renamed)


EGUSPHERE = '10.5194/egusphere-2025-6546'
EGUSPHERE_PUBLISHED = '10.5194/gmd-19-8877-2026'
PREPRINT_PDF = 'article_preprint.pdf'


class CrossRefPreprintTests(AgentTest):
    def test_parsed(self):
        article = fixtures.parse_fixture(EGUSPHERE)
        self.assertEqual(article.type, xlstore.PREPRINT)
        self.assertEqual(article.doi, EGUSPHERE)
        self.assertEqual(article.version_of, EGUSPHERE_PUBLISHED)
        # The server, not an author's affiliation
        self.assertEqual(article.issue.journal.title, 'EGUsphere')
        self.assertEqual([a.surname for a in article.authors], ['Gray', 'Tackley', 'Gerya'])
        self.assertEqual(article.get_publication_year(), '2026')

    def test_other_posted_content_is_not_a_preprint(self):
        import xlibris.crossref as crossref
        text = fixtures.read_fixture(EGUSPHERE).replace('type="preprint"', 'type="dissertation"')
        self.assertIsNone(crossref.parse_doi_xml(crossref.parse_unixref(text)))

    def test_without_a_published_version(self):
        import xlibris.crossref as crossref
        text = fixtures.read_fixture(EGUSPHERE).replace('isPreprintOf', 'isSupplementTo')
        self.assertIsNone(crossref.parse_doi_xml(crossref.parse_unixref(text)).version_of)

    def test_imported_from_its_pdf(self):
        cmd.import_tags = ('imp',)
        cmd.import_file(pdf(PREPRINT_PDF))
        [(doi, type, version_of, filename)] = self.query(
            'SELECT doi, type, version_of, filename FROM article')
        self.assertEqual((doi, type, version_of), (EGUSPHERE, 'preprint', EGUSPHERE_PUBLISHED))
        self.assertIn('egusphere-2025-6546', filename)
        text = cmd.bibtex([filename], xtex.BIBTEX_KEY)
        self.assertTrue(text.startswith('@misc{'), text)
        self.assertIn('howpublished={EGUsphere}', text)
        self.assertIn('doi={%s}' % EGUSPHERE, text)
        self.assertIn('note={Preprint; published as doi:%s}' % EGUSPHERE_PUBLISHED, text)


class PublishedVersionTests(AgentTest):
    """The published paper is imported along with a preprint or manuscript"""

    def published(self):
        return self.settings.store.get_article_by_doi(PROXY_DOI)

    def copy(self, name, mark=b'another copy'):
        """A copy of a test PDF that is not the same file"""
        path = os.path.join(self.settings.download_dir, '%s-%s.pdf' % (name, len(os.listdir(self.settings.download_dir))))
        shutil.copy(pdf(name), path)
        with open(path, 'ab') as f:
            f.write(b'% ' + mark + b'\n')
        return path

    def stored_text(self, article):
        import subprocess
        return subprocess.run(['pdftotext', os.path.join(self.settings.doc_dir, article.filename), '-'],
                              capture_output=True, text=True).stdout

    def test_with_a_placeholder_when_no_pdf_can_be_had(self):
        cmd.import_tags = ('imp', 'cold_nose')
        cmd.import_manuscript(pdf(PROXY_PDF), PROXY_DOI)
        paper = self.published()
        self.assertEqual(paper.type, xlstore.JOURNAL_ARTICLE)
        self.assertEqual(sorted(t.name for t in paper.tags), ['cold_nose', 'imp'])
        self.assertIn('Proxy for an article whose PDF was not available', self.stored_text(paper))
        self.assertIn('placeholder PDF', self.output())
        # The publisher's page was tried, without asking anything
        self.assertIn('https://doi.org/%s' % PROXY_DOI, self.web.requested)

    def test_with_the_pdf_from_the_publisher(self):
        self.web.add_pdf('https://doi.org/%s' % PROXY_DOI, pdf('article_metadata_doi.pdf'))
        cmd.import_manuscript(pdf(PROXY_PDF), PROXY_DOI)
        paper = self.published()
        self.assertNotIn('Proxy for an article', self.stored_text(paper))
        # No temporary download is left behind
        self.assertEqual([f for f in os.listdir(self.settings.download_dir) if f.endswith('.pdf')], [])

    def test_already_in_the_library_it_is_only_tagged(self):
        cmd.import_file(pdf(PROXY_PDF), PROXY_DOI)
        before = self.published().filename
        cmd.import_tags = ('imp',)
        cmd.import_manuscript(self.copy(PROXY_PDF), PROXY_DOI)
        self.assertEqual(self.published().filename, before)
        self.assertEqual([t.name for t in self.published().tags], ['imp'])
        self.assertIn('already in the library', self.output())
        self.assertEqual(self.web.requested, [])

    def test_a_preprint_whose_paper_is_unknown_is_imported_alone(self):
        cmd.import_file(pdf(PREPRINT_PDF))
        self.assertEqual(self.query('SELECT doi, type FROM article'), [(EGUSPHERE, 'preprint')])
        self.assertIn('doi:%s, was not found' % EGUSPHERE_PUBLISHED, self.output())


class ManuscriptCommandLineTests(AgentTest):
    def setUp(self):
        super().setUp()
        self.script = load_script()

    def run_import(self, sources, doi=None, manuscript_of=None):
        args = argparse.Namespace(source=sources, method='guess', tags=None, doi=doi,
                                  manuscript_of=manuscript_of)
        try:
            self.script.import_document(args)
        except SystemExit as e:
            return e.code
        return 0

    def test_imports(self):
        self.assertEqual(self.run_import([pdf(PROXY_PDF)], manuscript_of=PROXY_DOI), 0)
        self.assertEqual(self.query("SELECT type, version_of FROM article WHERE type='manuscript'"),
                         [('manuscript', PROXY_DOI)])

    def test_needs_one_file_and_not_doi_too(self):
        self.assertEqual(self.run_import([pdf(PROXY_PDF), pdf(PROXY_PDF)], manuscript_of=PROXY_DOI), 2)
        self.assertEqual(self.run_import([pdf(PROXY_PDF)], doi=PROXY_DOI, manuscript_of=PROXY_DOI), 2)
        self.assertEqual(self.query('SELECT doi FROM article'), [])

    def test_a_wrong_doi_exits_1(self):
        self.assertEqual(self.run_import([pdf(PROXY_PDF)], manuscript_of=OTHER_DOI), 1)

    def test_the_option_is_in_the_help(self):
        import subprocess
        import sys
        from .test_agent_import import SCRIPT
        env = dict(os.environ, PYTHONPATH=os.path.join(os.path.dirname(fixtures.TEST_DIR), 'src'))
        out = subprocess.run([sys.executable, SCRIPT, 'import', '--help'], capture_output=True,
                             text=True, env=env).stdout
        self.assertIn('--manuscript-of', out)
