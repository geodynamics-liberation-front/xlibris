"""Opening databases made by earlier versions."""
import glob
import os
import shutil
import sqlite3
import tempfile
import unittest

import xlibris.xlibris_db as xldb

# Tables as earlier versions created them: (volume, issue) unique across
# every journal, and no book title, article type or author role
OLD_ISSUE_TABLE = ('CREATE TABLE issue ( id INTEGER PRIMARY KEY, journal_id INTEGER, '
                   'volume TEXT, issue TEXT, UNIQUE (volume,issue) )')
OLD_TABLES = [
    OLD_ISSUE_TABLE,
    'CREATE TABLE article ( id INTEGER PRIMARY KEY, doi TEXT UNIQUE, title TEXT, url TEXT, '
    'filename TEXT, first_page INTEGER, last_page INTEGER, issue_id INTEGER )',
    'CREATE TABLE author_article ( article_id INTEGER, author_id INTEGER, author_position INTEGER )',
]


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='xlibris-test-')
        self.addCleanup(shutil.rmtree, self.dir)
        self.db_file = os.path.join(self.dir, 'xlibris.sql3')
        with sqlite3.connect(self.db_file) as conn:
            for table in OLD_TABLES:
                conn.execute(table)
            conn.executemany('INSERT INTO issue VALUES (?,?,?,?)',
                             [(1, 10, '36', '1'), (2, 11, '470', '7335')])
            conn.execute("INSERT INTO article VALUES (5, '10.1/a', 'A', 'http://a', 'a.pdf', 1, 9, 2)")
            conn.execute('INSERT INTO author_article VALUES (5, 7, 0)')
        conn.close()

    def query(self, sql):
        with sqlite3.connect(self.db_file) as conn:
            rows = conn.execute(sql).fetchall()
        conn.close()
        return rows

    def backups(self):
        return glob.glob(self.db_file + '.*.bak')

    def test_rows_are_kept_with_defaults_for_new_columns(self):
        xldb.XLibrisDB(self.db_file)
        self.assertEqual(self.query('SELECT id, journal_id, volume, issue, title, conference, '
                                    'conference_location, conference_date FROM issue ORDER BY id'),
                         [(1, 10, '36', '1', '', '', '', ''), (2, 11, '470', '7335', '', '', '', '')])
        self.assertEqual(self.query('SELECT id, doi, title, filename, issue_id, type FROM article'),
                         [(5, '10.1/a', 'A', 'a.pdf', 2, 'journal-article')])
        self.assertEqual(self.query('SELECT article_id, author_id, author_position, role FROM author_article'),
                         [(5, 7, 0, 'author')])
        self.assertEqual(self.query('PRAGMA integrity_check'), [('ok',)])

    def test_books_table_gains_the_conference_columns(self):
        # The issue table as it was before conference details were kept
        os.remove(self.db_file)
        with sqlite3.connect(self.db_file) as conn:
            conn.execute("CREATE TABLE issue ( id INTEGER PRIMARY KEY, journal_id INTEGER, volume TEXT, "
                         "issue TEXT, title TEXT NOT NULL DEFAULT '', publisher TEXT, isbn TEXT, "
                         "UNIQUE (journal_id,volume,issue,title) )")
            conn.execute("INSERT INTO issue VALUES (3, 12, '85', '', 'Fluorescent Proteins', 'Elsevier', '978')")
        conn.close()
        xldb.XLibrisDB(self.db_file)
        self.assertEqual(self.query('SELECT * FROM issue'),
                         [(3, 12, '85', '', 'Fluorescent Proteins', 'Elsevier', '978', '', '', '')])
        self.assertEqual(len(self.backups()), 1)

    def test_journals_may_then_share_volume_and_issue(self):
        db = xldb.XLibrisDB(self.db_file)
        db.add_issue(12, '36', '1')
        self.assertEqual(len(db._get_rows('issue', {}, {'volume': '36', 'issue': '1'})), 2)

    def test_old_database_is_backed_up_once(self):
        xldb.XLibrisDB(self.db_file)
        self.assertEqual(len(self.backups()), 1)
        with sqlite3.connect(self.backups()[0]) as conn:
            (sql,) = conn.execute("SELECT sql FROM sqlite_master WHERE name='issue'").fetchone()
        conn.close()
        self.assertEqual(sql, OLD_ISSUE_TABLE)
        xldb.XLibrisDB(self.db_file)
        self.assertEqual(len(self.backups()), 1)

    def test_new_database_is_not_backed_up(self):
        os.remove(self.db_file)
        xldb.XLibrisDB(self.db_file)
        xldb.XLibrisDB(self.db_file)
        self.assertEqual(self.backups(), [])


class FailedWriteTests(unittest.TestCase):
    """A write that fails must not leave the database locked"""
    def setUp(self):
        import tempfile
        import xlibris.xlibris_db as xldb
        self.dir = tempfile.mkdtemp()
        self.addCleanup(__import__('shutil').rmtree, self.dir)
        self.db = xldb.XLibrisDB(os.path.join(self.dir, 'x.sql3'))

    def test_writes_work_after_a_duplicate_is_refused(self):
        import sqlite3
        tag = self.db.add_tag('imp')
        self.db.add_article_tag(1, tag)
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.add_article_tag(1, tag)
        # Once locked, this waited five seconds and failed
        self.assertTrue(self.db.add_tag('damage'))
        self.db.add_article_tag(1, tag + 1)
