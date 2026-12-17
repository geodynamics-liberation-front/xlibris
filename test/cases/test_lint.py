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
    def leave(self, name, content=b'left behind'):
        with open(os.path.join(self.settings.doc_dir, name), 'wb') as f:
            f.write(content)

    def held(self):
        paper = self.entry(PROXY_DOI)
        with open(self.stored(paper), 'rb') as f:
            return paper, f.read()

    def run_lint(self, fix=False):
        out = io.StringIO()
        try:
            with mock.patch('sys.stdout', out):
                load_script().lint(argparse.Namespace(fix=fix))
            code = 0
        except SystemExit as e:
            code = e.code
        return code, out.getvalue()

    def exists(self, name):
        return os.path.exists(os.path.join(self.settings.doc_dir, name))

    def test_each_kind_is_named_for_what_it_is(self):
        cmd.import_file(self.copy(), PROXY_DOI)
        paper, content = self.held()
        doi_name = PROXY_DOI.replace('/', '\\')
        self.leave('Old,etal-Nat-2011-%s.pdf' % doi_name, content)
        self.leave('Scan-Nat-2011-%s.pdf' % doi_name, b'an older scan')
        self.leave('unknown paper.pdf')
        found = xlint.find()
        self.assertEqual([(n, a.filename) for n, a in found['copies']],
                         [('Old,etal-Nat-2011-%s.pdf' % doi_name, paper.filename)])
        self.assertEqual([(n, a.doi) for n, a in found['versions']],
                         [('Scan-Nat-2011-%s.pdf' % doi_name, PROXY_DOI)])
        self.assertEqual(found['not_imported'], ['unknown paper.pdf'])
        code, out = self.run_lint()
        self.assertEqual(code, 1)
        self.assertIn('Extra copies of files the library already holds', out)
        self.assertIn('a copy of %s' % paper.filename, out)
        self.assertIn('Other versions of an entry', out)
        self.assertIn('xlibris import --doi %s' % PROXY_DOI, out)
        self.assertIn('PDFs not in the library', out)
        self.assertNotIn('no entry names', out)
        # A report changes nothing
        self.assertTrue(self.exists('Old,etal-Nat-2011-%s.pdf' % doi_name))

    def test_fix_removes_only_copies(self):
        cmd.import_file(self.copy(), PROXY_DOI)
        paper, content = self.held()
        self.leave('copy.pdf', content)
        self.leave('.importing-x1.pdf', content)
        self.leave('unknown paper.pdf')
        code, out = self.run_lint(fix=True)
        self.assertIn('2 files removed', out)
        self.assertFalse(self.exists('copy.pdf'))
        self.assertFalse(self.exists('.importing-x1.pdf'))
        # Not in the library: never removed
        self.assertTrue(self.exists('unknown paper.pdf'))
        self.assertEqual(code, 1)

    def test_fix_keeps_another_version(self):
        cmd.import_file(self.copy(), PROXY_DOI)
        name = 'Scan-Nat-2011-%s.pdf' % PROXY_DOI.replace('/', '\\')
        self.leave(name, b'an older scan')
        self.run_lint(fix=True)
        self.assertTrue(self.exists(name))

    def test_fix_keeps_a_file_changed_or_named_since_the_report(self):
        cmd.import_file(self.copy(), PROXY_DOI)
        paper, content = self.held()
        self.leave('changed.pdf', content)
        self.leave('soon-named.pdf', content)
        found = xlint.find()
        self.leave('changed.pdf', b'other bytes now')
        RenameTests.rename_entry(self, 'soon-named.pdf')
        self.assertEqual(xlint.fix(found, io.StringIO()), 0)
        self.assertTrue(self.exists('changed.pdf'))
        self.assertTrue(self.exists('soon-named.pdf'))

    def test_fix_keeps_a_copy_an_entry_names_since_the_report(self):
        cmd.import_file(self.copy(), PROXY_DOI)
        paper, content = self.held()
        self.leave('copy.pdf', content)
        found = xlint.find()
        # Another entry now names the copy; the bytes are unchanged
        db = self.settings.store.db
        other = db.add_article('10.9999/other', 'Other', None, 'copy.pdf', None, None, paper.issue.id)
        self.addCleanup(db.del_article, other)
        self.assertEqual(xlint.fix(found, io.StringIO()), 0)
        self.assertTrue(self.exists('copy.pdf'))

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
        paper, content = self.held()
        self.leave('copy.pdf', content)
        self.assertEqual(self.run_lint(fix=True)[0], 0)
