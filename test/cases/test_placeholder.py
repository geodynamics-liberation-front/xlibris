"""
The placeholder shows the preprint or manuscript the library holds of its
paper, and is made again when that changes.
"""
import argparse
import io
import os
import re
import shutil
import subprocess
from unittest import mock

from .test_agent_import import load_script, PROXY_DOI
from .test_duplicates import DuplicateTest, PLACEHOLDER
import xlibris.command as cmd
import xlibris.fulltext as ft
import xlibris.lint as xlint
import xlibris.nodoi as nodoi
import xlibris.placeholder as xplaceholder
import xlibris.search as xsearch


def pages(path):
    out = subprocess.run(['pdfinfo', path], capture_output=True, text=True).stdout
    return int(re.search(r'Pages:\s+(\d+)', out).group(1))


class PlaceholderTest(DuplicateTest):
    def paper_with_manuscript(self):
        """A paper whose PDF couldn't be found, imported with its manuscript"""
        cmd.import_manuscript(self.copy(), PROXY_DOI)
        return self.entry(PROXY_DOI), self.manuscript()

    def links(self, article):
        with open(self.stored(article), 'rb') as f:
            return re.findall(rb'/URI \(([^)]*)\)', f.read())


class ShowsTheVersionTests(PlaceholderTest):
    def test_the_manuscript_follows_the_cover(self):
        paper, manuscript = self.paper_with_manuscript()
        text = self.text(paper)
        self.assertTrue(text.strip().startswith(PLACEHOLDER))
        # pdftotext gives the apostrophe as a right quotation mark
        self.assertRegex(text, "The library holds its author.s manuscript, which follows this page")
        self.assertEqual(pages(self.stored(paper)), 1 + pages(self.stored(manuscript)))
        self.assertEqual(xplaceholder.shows(paper).replace('\\', ''),
                         manuscript.filename.replace('\\', '').replace(' ', ''))
        # A link to the manuscript's file in the library
        self.assertTrue(any(link.startswith(b'file://') for link in self.links(paper)))

    def test_still_a_placeholder_to_search_and_duplicates(self):
        paper, manuscript = self.paper_with_manuscript()
        self.assertEqual(xsearch.text_store().document(paper.id)[1], ft.PLACEHOLDER)
        found = __import__('xlibris.duplicates', fromlist=['find']).find()
        self.assertEqual(found['published'], [])
        self.assertEqual(found['looks_like_preprint'], [])
        self.assertEqual(found['same_file'], [])

    def test_no_version_gives_the_cover_alone(self):
        cmd.import_tags = ('imp',)
        paper_pdf = xplaceholder.make(cmd.registry.get_article_from_doi(PROXY_DOI))
        self.addCleanup(os.unlink, paper_pdf)
        self.assertEqual(pages(paper_pdf), 1)
        with open(paper_pdf, 'rb') as f:
            self.assertNotIn(b'file://', f.read())

    def test_a_preprint_is_shown_before_a_manuscript(self):
        paper, manuscript = self.paper_with_manuscript()
        preprint = self.settings.store.get_article_by_filename(manuscript.filename)
        # Make a second version, a preprint with a DOI, holding another file
        db = self.settings.store.db
        name = 'Jellinek,Bercovici-Arx-2011-10.48550\\arXiv.1101.00001.pdf'
        shutil.copyfile(self.copy(mark='preprint'), os.path.join(self.settings.doc_dir, name))
        pid = db.add_article('10.48550/arXiv.1101.00001', paper.title, None, name, None, None,
                             preprint.issue.id, 'preprint', PROXY_DOI)
        shown, others = xplaceholder.version_to_show(paper)
        self.assertEqual((shown.id, [o.id for o in others]), (pid, [manuscript.id]))
        xplaceholder.write(paper)
        text = self.text(paper)
        self.assertIn('The library holds its preprint, which follows this page', text)
        self.assertRegex(text, "The library also holds its author.s manuscript")
        self.assertIn(b'https://doi.org/10.48550/arXiv.1101.00001', self.links(paper))

    def test_a_version_that_is_itself_a_placeholder_is_not_shown(self):
        paper, manuscript = self.paper_with_manuscript()
        cover = xplaceholder.make(paper)
        self.addCleanup(os.unlink, cover)
        shutil.copyfile(cover, self.stored(manuscript))
        self.assertEqual(xplaceholder.version_to_show(paper), (None, []))

    def test_the_cover_alone_if_the_pages_cannot_be_added(self):
        paper, manuscript = self.paper_with_manuscript()
        real = subprocess.run

        def failing(args, *a, **kw):
            if args and args[0] == 'pdfunite':
                raise OSError('no pdfunite')
            return real(args, *a, **kw)
        with mock.patch('xlibris.placeholder.subprocess.run', failing):
            made = xplaceholder.make(paper)
        self.addCleanup(os.unlink, made)
        self.assertEqual(pages(made), 1)


class RefreshTests(PlaceholderTest):
    def test_removing_the_version_leaves_the_cover(self):
        paper, manuscript = self.paper_with_manuscript()
        cmd.remove([manuscript.filename])
        self.assertEqual(pages(self.stored(paper)), 1)
        self.assertIsNone(xplaceholder.shows(paper))
        self.assertIn('now shows what the library holds of it', self.output())

    def test_importing_a_version_later_shows_it(self):
        paper, manuscript = self.paper_with_manuscript()
        cmd.remove([manuscript.filename])
        self.assertEqual(pages(self.stored(paper)), 1)
        cmd.import_manuscript(self.copy(mark='again'), PROXY_DOI)
        manuscript = self.manuscript()
        self.assertEqual(pages(self.stored(paper)), 1 + pages(self.stored(manuscript)))

    def test_a_real_pdf_is_never_replaced(self):
        cmd.import_file(self.copy(), PROXY_DOI)
        paper = self.entry(PROXY_DOI)
        before = nodoi.file_hash(self.stored(paper))
        cmd.import_manuscript(self.copy(mark='ms'), PROXY_DOI)
        self.assertEqual(nodoi.file_hash(self.stored(paper)), before)


class LintTests(PlaceholderTest):
    def old_style(self, paper):
        """The cover-only placeholder xlibris made before"""
        with mock.patch.object(xplaceholder, 'version_to_show', return_value=(None, [])):
            xplaceholder.write(paper)

    def run_lint(self, fix=False):
        out = io.StringIO()
        try:
            with mock.patch('sys.stdout', out):
                load_script().lint(argparse.Namespace(fix=fix))
            code = 0
        except SystemExit as e:
            code = e.code
        return code, out.getvalue()

    def test_an_old_placeholder_is_listed_and_made_again(self):
        paper, manuscript = self.paper_with_manuscript()
        self.old_style(paper)
        self.assertEqual([a.id for a in xlint.find()['placeholders']], [paper.id])
        code, out = self.run_lint()
        self.assertEqual(code, 1)
        self.assertIn("should show its author's manuscript %s" % manuscript.filename, out)
        self.assertEqual(pages(self.stored(paper)), 1)
        code, out = self.run_lint(fix=True)
        self.assertEqual(code, 0)
        self.assertIn('1 placeholder made again', out)
        self.assertEqual(pages(self.stored(paper)), 1 + pages(self.stored(manuscript)))
        self.assertEqual(self.run_lint(), (0, 'Nothing found.\n'))

    def test_an_up_to_date_placeholder_is_not_listed(self):
        self.paper_with_manuscript()
        self.assertEqual(xlint.find()['placeholders'], [])
