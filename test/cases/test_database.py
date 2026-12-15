"""Opening databases made by earlier versions."""
import glob
import os
import shutil
import sqlite3
import tempfile
import unittest

import xlibris.xlibris_db as xldb

# The issue table as earlier versions created it: (volume, issue) unique
# across every journal
OLD_ISSUE_TABLE = ('CREATE TABLE issue ( id INTEGER PRIMARY KEY, journal_id INTEGER, '
                   'volume TEXT, issue TEXT, UNIQUE (volume,issue) )')


class IssueMigrationTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='xlibris-test-')
        self.addCleanup(shutil.rmtree, self.dir)
        self.db_file = os.path.join(self.dir, 'xlibris.sql3')
        with sqlite3.connect(self.db_file) as conn:
            conn.execute(OLD_ISSUE_TABLE)
            conn.executemany('INSERT INTO issue VALUES (?,?,?,?)',
                             [(1, 10, '36', '1'), (2, 11, '470', '7335')])
        conn.close()

    def backups(self):
        return glob.glob(self.db_file + '.*.bak')

    def test_rows_are_kept(self):
        xldb.XLibrisDB(self.db_file)
        with sqlite3.connect(self.db_file) as conn:
            rows = conn.execute('SELECT id, journal_id, volume, issue FROM issue ORDER BY id').fetchall()
        conn.close()
        self.assertEqual(rows, [(1, 10, '36', '1'), (2, 11, '470', '7335')])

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
        self.assertEqual(self.backups(), [])
