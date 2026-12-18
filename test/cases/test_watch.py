"""xlibris watch: importing each PDF that arrives in a folder"""
import io
import os
import shutil
import tempfile
import threading
import time
import unittest

from unittest import mock

from .test_agent_import import AgentTest, load_script, pdf, PROXY_PDF, PROXY_DOI
from . import fixtures
import xlibris.command as cmd
import xlibris.watch as xwatch

PDF = b'%PDF-1.4\n% a paper\n'


class WatcherTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)

    def write(self, name, data=PDF):
        with open(os.path.join(self.dir, name), 'wb') as f:
            f.write(data)
        return os.path.join(self.dir, name)

    def test_takes_each_new_finished_pdf_once(self):
        self.write('old.pdf')
        watcher = xwatch.Watcher(self.dir)
        first = self.write('first.pdf')
        self.write('second.pdf.crdownload')
        self.write('notes.txt', b'not a pdf')
        # Seen once, growing or not: taken when its size holds at the next look
        self.assertEqual(watcher.take(), [])
        second = self.write('second.pdf')
        self.assertEqual(watcher.take(), [first])
        self.assertEqual(watcher.take(), [second])
        self.assertEqual(watcher.take(), [])

    def test_a_file_still_growing_waits(self):
        watcher = xwatch.Watcher(self.dir)
        path = self.write('paper.pdf')
        self.assertEqual(watcher.take(), [])
        with open(path, 'ab') as f:
            f.write(b'more\n')
        self.assertEqual(watcher.take(), [])
        self.assertEqual(watcher.take(), [path])

    def test_downloaded_again_is_taken_again(self):
        watcher = xwatch.Watcher(self.dir)
        path = self.write('paper.pdf')
        watcher.take()
        self.assertEqual(watcher.take(), [path])
        time.sleep(0.01)
        self.write('paper.pdf', PDF + b'% again\n')
        os.utime(path, ns=(time.time_ns(), time.time_ns() + 10**9))
        watcher.take()
        self.assertEqual(watcher.take(), [path])


class WatchTests(unittest.TestCase):
    """The queue: one import at a time, in order, until Ctrl-C"""
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)

    def write(self, name):
        with open(os.path.join(self.dir, name), 'wb') as f:
            f.write(PDF)
        return os.path.join(self.dir, name)

    def test_queues_what_arrives_during_an_import(self):
        seen = []

        def import_one(path):
            seen.append(os.path.basename(path))
            if len(seen) == 1:
                # Two more arrive while this one is being imported
                self.write('b.pdf')
                self.write('c.pdf')
                time.sleep(0.2)
                return True
            if len(seen) == 2:
                return False
            raise KeyboardInterrupt

        self.write('old.pdf')
        out, err = io.StringIO(), io.StringIO()
        threading.Timer(0.05, self.write, ('a.pdf',)).start()
        imported, refused, left = xwatch.watch(self.dir, import_one, interval=0.02, out=out, err=err)
        self.assertEqual(seen, ['a.pdf', 'b.pdf', 'c.pdf'])
        self.assertEqual([os.path.basename(p) for p in imported], ['a.pdf'])
        self.assertEqual([os.path.basename(p) for p in refused], ['b.pdf'])
        self.assertEqual([os.path.basename(p) for p in left], ['c.pdf'])
        text = out.getvalue()
        self.assertIn('Watching %s for new PDFs; Ctrl-C to stop.' % self.dir, text)
        self.assertIn('\nb.pdf (1 more waiting)\n', text)
        self.assertIn('Imported 1, not imported 1.', text)
        self.assertIn('Not imported:\n    %s\n' % os.path.join(self.dir, 'b.pdf'), text)
        self.assertIn('Not finished or still waiting, in the folder as they were:\n    %s' % os.path.join(self.dir, 'c.pdf'), text)

    def test_stopped_with_pdfs_waiting(self):
        def import_one(path):
            self.write('b.pdf')
            self.write('c.pdf')
            time.sleep(0.2)
            raise KeyboardInterrupt

        threading.Timer(0.05, self.write, ('a.pdf',)).start()
        imported, refused, left = xwatch.watch(self.dir, import_one, interval=0.02, out=io.StringIO(),
                                               err=io.StringIO())
        self.assertEqual(([os.path.basename(p) for p in left], imported, refused), (['a.pdf', 'b.pdf', 'c.pdf'], [], []))

    def test_an_error_is_reported_and_watching_goes_on(self):
        calls = []

        def import_one(path):
            calls.append(path)
            if len(calls) == 1:
                self.write('b.pdf')
                raise ValueError('a broken record')
            raise KeyboardInterrupt

        err = io.StringIO()
        threading.Timer(0.05, self.write, ('a.pdf',)).start()
        imported, refused, left = xwatch.watch(self.dir, import_one, interval=0.02, out=io.StringIO(), err=err)
        self.assertEqual([os.path.basename(p) for p in refused], ['a.pdf'])
        self.assertEqual([os.path.basename(p) for p in left], ['b.pdf'])
        self.assertIn('a.pdf was not imported: a broken record', err.getvalue())


class CommandTests(AgentTest):
    def run_watch(self, directory, arrivals, move=False):
        """Runs xlibris watch on directory, as each path in arrivals arrives, until they are done"""
        script = load_script()
        results = []

        def fake_watch(folder, import_one):
            results.append(folder)
            results.extend(import_one(p) for p in arrivals)
        args = mock.Mock(directory=directory, tags=['research'], move=move)
        with mock.patch.object(xwatch, 'watch', side_effect=fake_watch):
            script.watch(args)
        return results

    def test_imports_tags_and_counts_a_paper_already_held(self):
        copy = os.path.join(self.settings.download_dir, 'paper.pdf')
        shutil.copy(pdf(PROXY_PDF), copy)
        with mock.patch.object(cmd, 'get_article', side_effect=lambda f: fixtures.parse_fixture(PROXY_DOI)):
            results = self.run_watch(self.settings.download_dir, [copy, copy])
        self.assertEqual(results, [self.settings.download_dir, True, True])
        article = self.settings.store.get_article_by_doi(PROXY_DOI)
        self.assertEqual([t.name for t in article.tags], ['research'])
        # The download is left where it is
        self.assertTrue(os.path.exists(copy))

    def test_move_deletes_each_pdf_once_held(self):
        copy = os.path.join(self.settings.download_dir, 'paper.pdf')
        shutil.copy(pdf(PROXY_PDF), copy)
        with mock.patch.object(cmd, 'get_article', side_effect=lambda f: fixtures.parse_fixture(PROXY_DOI)), \
                mock.patch('sys.stdout', io.StringIO()):
            self.assertEqual(self.run_watch(self.settings.download_dir, [copy], move=True)[1:], [True])
        self.assertFalse(os.path.exists(copy))

    def test_a_paper_not_imported(self):
        copy = os.path.join(self.settings.download_dir, 'paper.pdf')
        shutil.copy(pdf(PROXY_PDF), copy)
        with mock.patch.object(cmd, 'get_article', return_value=None):
            self.assertEqual(self.run_watch(self.settings.download_dir, [copy], move=True)[1:], [False])
        self.assertTrue(os.path.exists(copy))

    def test_the_current_folder_and_a_missing_one(self):
        cwd = os.getcwd()
        os.chdir(self.settings.download_dir)
        self.addCleanup(os.chdir, cwd)
        self.assertEqual(self.run_watch(None, []), [os.getcwd()])
        with mock.patch('sys.stderr', io.StringIO()) as err, self.assertRaises(SystemExit) as stopped:
            self.run_watch(os.path.join(self.settings.download_dir, 'nowhere'), [])
        self.assertEqual(stopped.exception.code, 2)
        self.assertIn('is not a folder', err.getvalue())

    def test_ctrl_c_at_a_prompt_stops_the_import(self):
        import xlibris.pdf as xpdf
        path = xpdf.simple_pdf(['Notes with no DOI', 'and nothing else to look up'])
        self.addCleanup(os.remove, path)
        with mock.patch.object(cmd._interaction, 'no_doi', side_effect=KeyboardInterrupt), \
                mock.patch.object(cmd, 'get_titled_articles', return_value=[]):
            with self.assertRaises(KeyboardInterrupt):
                cmd.get_article(path)
