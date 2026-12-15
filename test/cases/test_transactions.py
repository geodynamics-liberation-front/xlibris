"""A failed import, edit or removal leaves the library as it was"""
import contextlib
import os
import shutil
import sqlite3
from unittest import mock

from . import fixtures
from .test_import import LibraryTest
import xlibris.command as cmd

JELLINEK = '10.1038/nature09828'
# Another journal, so the import also writes a new journal and its ISSNs
GJI = '10.1046/j.1365-246X.1998.00521.x'
TABLES = ('article', 'journal', 'issue', 'issn', 'author', 'author_article',
          'article_publication', 'issue_publication', 'tag', 'article_tag')


class Failure(Exception):
    pass


def fail(*args, **kwargs):
    raise Failure()


class TransactionTests(LibraryTest):
    def snapshot(self):
        """Every row of every table, and the files in the library"""
        rows = {t: sorted(self.query('SELECT * FROM %s' % t), key=repr) for t in TABLES}
        return rows, sorted(os.listdir(self.settings.doc_dir))

    def download(self):
        pdf = os.path.join(self.settings.download_dir, 'download.pdf')
        shutil.copy(os.path.join(fixtures.PDF_DIR, 'book.pdf'), pdf)
        return pdf

    def import_failing(self, doi, where):
        """Imports doi with the store's method where raising"""
        pdf = self.download()
        with mock.patch.object(self.settings.store.db, where, fail):
            with self.assertRaises(Failure):
                cmd.import_article(fixtures.parse_fixture(doi), pdf)
        return pdf

    def test_a_failed_import_leaves_nothing(self):
        self.import_dois([GJI])
        before = self.snapshot()
        # Each fails after earlier parts of the article were written
        for where in ('add_issn', 'add_article', 'add_author_article', 'add_article_publication'):
            self.import_failing(JELLINEK, where)
            self.assertEqual(self.snapshot(), before, where)

    def test_a_failed_save_after_the_pdf_is_placed(self):
        # The PDF goes in place just before the final save; if that save
        # fails, the PDF is taken out again
        self.import_dois([GJI])
        before = self.snapshot()
        db = self.settings.store.db
        real = db.transaction

        @contextlib.contextmanager
        def save_fails():
            with real():
                yield
                raise Failure()
        with mock.patch.object(db, 'transaction', save_fails):
            with self.assertRaises(Failure):
                cmd.import_article(fixtures.parse_fixture(JELLINEK), self.download())
        self.assertEqual(self.snapshot(), before)

    def test_the_import_after_a_failure_works(self):
        self.import_failing(JELLINEK, 'add_author_article')
        filenames = self.import_dois([JELLINEK])
        self.assertEqual(self.count('article'), 1)
        self.assertEqual(os.listdir(self.settings.doc_dir), [filenames[JELLINEK]])

    def test_a_failed_reimport_keeps_the_pdf(self):
        filename = self.import_dois([JELLINEK])[JELLINEK]
        stored = os.path.join(self.settings.doc_dir, filename)
        with open(stored, 'rb') as f:
            original = f.read()
        before = self.snapshot()
        pdf = os.path.join(self.settings.download_dir, 'other.pdf')
        shutil.copy(os.path.join(fixtures.PDF_DIR, 'article_doi_prefix.pdf'), pdf)
        with mock.patch.object(self.settings.store.db, 'add_author_article', fail):
            with self.assertRaises(Failure):
                cmd.import_article(fixtures.parse_fixture(JELLINEK), pdf)
        self.assertEqual(self.snapshot(), before)
        with open(stored, 'rb') as f:
            self.assertEqual(f.read(), original)

    def test_move_file_keeps_the_original_until_the_import_succeeds(self):
        self.settings.move_file = True
        pdf = self.import_failing(JELLINEK, 'add_article')
        self.assertTrue(os.path.exists(pdf))
        cmd.import_article(fixtures.parse_fixture(JELLINEK), pdf)
        self.assertFalse(os.path.exists(pdf))
        self.assertEqual(self.count('article'), 1)

    def test_a_failed_edit_changes_nothing(self):
        filename = self.import_dois([JELLINEK])[JELLINEK]
        before = self.snapshot()
        with mock.patch.object(self.settings.store.db, 'del_orphan_author', fail):
            with self.assertRaises(Failure):
                cmd.edit(filename, ['title=New title', 'authors=Someone, A.'])
        self.assertEqual(self.snapshot(), before)

    def test_a_failed_removal_changes_nothing(self):
        filename = self.import_dois([JELLINEK])[JELLINEK]
        before = self.snapshot()
        with mock.patch.object(self.settings.store.db, 'del_orphan_journal', fail):
            with self.assertRaises(Failure):
                cmd.remove([filename])
        self.assertEqual(self.snapshot(), before)


class DatabaseTransactionTests(LibraryTest):
    def tag_names(self):
        return [n for (n,) in self.query('SELECT name FROM tag ORDER BY name')]

    def test_saved_when_the_block_ends(self):
        db = self.settings.store.db
        with db.transaction():
            db.add_tag('a')
            # Not yet visible to other connections
            self.assertEqual(self.tag_names(), [])
            # but visible inside the transaction
            self.assertIsNotNone(db.get_tag_by_name('a'))
        self.assertEqual(self.tag_names(), ['a'])

    def test_nothing_saved_when_it_raises(self):
        db = self.settings.store.db
        with self.assertRaises(Failure):
            with db.transaction():
                db.add_tag('a')
                with db.transaction():
                    db.add_tag('b')
                fail()
        self.assertEqual(self.tag_names(), [])
        # and the database is usable afterwards
        db.add_tag('c')
        self.assertEqual(self.tag_names(), ['c'])

    def test_a_constraint_failure_rolls_back(self):
        db = self.settings.store.db
        db.add_tag('a')
        with self.assertRaises(sqlite3.IntegrityError):
            with db.transaction():
                db.add_tag('b')
                db.add_tag('a')
        self.assertEqual(self.tag_names(), ['a'])
