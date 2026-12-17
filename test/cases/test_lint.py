"""
An import that renames an entry removes its old file, and xlibris lint
finds and removes files no entry names.
"""
import argparse
import io
import os
from unittest import mock

from .test_agent_import import load_script, PROXY_DOI
from .test_duplicates import DuplicateTest
import xlibris.command as cmd
import xlibris.lint as xlint


class RenameTests(DuplicateTest):
    def rename_entry(self, old):
        """Gives the entry for PROXY_DOI an older name, as older xlibris named entries"""
        paper = self.entry(PROXY_DOI)
        os.rename(self.stored(paper), os.path.join(self.settings.doc_dir, old))
        self.settings.store.db.update_article(paper.id, paper.doi, paper.title, paper.url, old,
                                              paper.first_page, paper.last_page, paper.type,
                                              paper.issue.id, paper.version_of, paper.pdf_title)

    def test_an_import_that_renames_removes_the_old_file(self):
        cmd.import_file(self.copy(), PROXY_DOI)
        self.rename_entry('Old,etal-Nat-2011-old.pdf')
        cmd.import_file(self.copy(), PROXY_DOI)
        paper = self.entry(PROXY_DOI)
        self.assertNotEqual(paper.filename, 'Old,etal-Nat-2011-old.pdf')
        self.assertEqual(sorted(os.listdir(self.settings.doc_dir)), [paper.filename])
        self.assertIn('Removed Old,etal-Nat-2011-old.pdf', self.output())

    def test_a_file_another_entry_names_is_kept(self):
        cmd.import_file(self.copy(), PROXY_DOI)
        self.rename_entry('shared.pdf')
        cmd.remove_unused_file(self.settings.store, 'shared.pdf')
        self.assertTrue(os.path.exists(os.path.join(self.settings.doc_dir, 'shared.pdf')))

    def test_the_same_name_keeps_the_file(self):
        cmd.import_file(self.copy(), PROXY_DOI)
        cmd.import_file(self.copy(), PROXY_DOI)
        paper = self.entry(PROXY_DOI)
        self.assertEqual(os.listdir(self.settings.doc_dir), [paper.filename])


class LintTests(DuplicateTest):
    def leave(self, name):
        with open(os.path.join(self.settings.doc_dir, name), 'w') as f:
            f.write('left behind')

    def run_lint(self, fix=False):
        out = io.StringIO()
        try:
            with mock.patch('sys.stdout', out):
                load_script().lint(argparse.Namespace(fix=fix))
            code = 0
        except SystemExit as e:
            code = e.code
        return code, out.getvalue()

    def test_report_only_changes_nothing(self):
        cmd.import_file(self.copy(), PROXY_DOI)
        self.leave('Becker,etal-G3-2001-old.pdf')
        self.leave('.importing-x1.pdf')
        code, out = self.run_lint()
        self.assertEqual(code, 1)
        self.assertIn('Becker,etal-G3-2001-old.pdf', out)
        self.assertIn('.importing-x1.pdf', out)
        self.assertNotIn(self.entry(PROXY_DOI).filename, out)
        self.assertTrue(os.path.exists(os.path.join(self.settings.doc_dir, 'Becker,etal-G3-2001-old.pdf')))

    def test_fix_removes_only_unnamed_files(self):
        cmd.import_file(self.copy(), PROXY_DOI)
        self.leave('Becker,etal-G3-2001-old.pdf')
        code, out = self.run_lint(fix=True)
        self.assertEqual(code, 0)
        self.assertIn('1 file removed', out)
        self.assertEqual(os.listdir(self.settings.doc_dir), [self.entry(PROXY_DOI).filename])
        self.assertEqual(self.run_lint()[0], 0)

    def test_a_missing_file_is_reported_not_fixed(self):
        cmd.import_file(self.copy(), PROXY_DOI)
        paper = self.entry(PROXY_DOI)
        os.remove(self.stored(paper))
        code, out = self.run_lint(fix=True)
        self.assertEqual(code, 1)
        self.assertIn('Entries whose file is missing', out)
        self.assertIn(paper.filename, out)
        self.assertIsNotNone(self.entry(PROXY_DOI))

    def test_a_clean_library(self):
        cmd.import_file(self.copy(), PROXY_DOI)
        self.assertEqual(self.run_lint(), (0, 'Nothing found.\n'))

    def test_fix_keeps_a_file_named_since_the_report(self):
        cmd.import_file(self.copy(), PROXY_DOI)
        self.leave('soon-named.pdf')
        found = xlint.find()
        RenameTests.rename_entry(self, 'soon-named.pdf')
        self.assertEqual(xlint.fix(found, io.StringIO()), 0)
        self.assertTrue(os.path.exists(os.path.join(self.settings.doc_dir, 'soon-named.pdf')))

    def test_find_is_a_dry_run(self):
        self.leave('stray.pdf')
        found = xlint.find()
        self.assertEqual(found['unused'], ['stray.pdf'])
        self.assertTrue(os.path.exists(os.path.join(self.settings.doc_dir, 'stray.pdf')))
