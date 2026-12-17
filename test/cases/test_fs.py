"""
The mounted filesystem.  FSTests call the filesystem's operations
directly; MountTests mount it for real, and are skipped where FUSE can't
be used (no libfuse, no /dev/fuse, no fusermount).
"""
import errno
import multiprocessing
import os
import shutil
import signal
import stat
import subprocess
import sys
import time
import unittest
from unittest import mock

from . import fixtures
from .test_import import LibraryTest
import xlibris.command as cmd
import xlibris.xlibris_store as xlstore

try:
    import mfusepy
    import xlibris.xlibris_fs as xlfs
    FUSE_ERROR = None
except (ImportError, OSError) as e:
    FUSE_ERROR = 'mfusepy or libfuse is missing: %s' % e

JELLINEK = '10.1038/nature09828'
SHARED_ISSUE = '10.1038/nature09839'
OTHER_ISSUE = '10.1038/nature12037'
CHAPTER = '10.7551/mitpress/6703.003.0008'


def can_mount():
    if FUSE_ERROR:
        return FUSE_ERROR
    if not os.access('/dev/fuse', os.R_OK | os.W_OK):
        return '/dev/fuse is not usable'
    if not (shutil.which('fusermount3') or shutil.which('fusermount')):
        return 'fusermount is missing'
    return None


@unittest.skipIf(FUSE_ERROR, FUSE_ERROR)
class FSTests(LibraryTest):
    def setUp(self):
        LibraryTest.setUp(self)
        self.filenames = self.import_dois([JELLINEK, SHARED_ISSUE, OTHER_ISSUE, CHAPTER])
        self.fs = xlfs.XLibrisFS(self.settings.store, self.settings)

    def errno_of(self, call, *args):
        with self.assertRaises(mfusepy.FuseOSError) as caught:
            call(*args)
        return caught.exception.errno

    def article(self, doi):
        return self.settings.store.get_article_by_filename(self.filenames[doi])

    def listing(self, path):
        names = self.fs.readdir(path, None)
        self.assertEqual(names[:2], ['.', '..'])
        return names[2:]

    def test_top_level(self):
        self.assertEqual(self.listing('/'), sorted(xlfs.CATEGORIES))
        self.assertTrue(stat.S_ISDIR(self.fs.getattr('/')['st_mode']))

    def test_all_lists_every_pdf(self):
        self.assertEqual(self.listing('/all'), sorted(self.filenames.values()))

    def test_file_attributes(self):
        name = self.filenames[JELLINEK]
        st = self.fs.getattr('/all/' + name)
        self.assertTrue(stat.S_ISREG(st['st_mode']))
        self.assertEqual(st['st_mode'] & 0o777, 0o444)
        self.assertEqual(st['st_size'], os.path.getsize(os.path.join(self.settings.doc_dir, name)))
        self.assertEqual(st['st_uid'], os.getuid())
        # The publication date, in nanoseconds
        published = self.article(JELLINEK).get_earliest_publication().time()
        self.assertEqual(st['st_mtime'], int(published * 1e9))

    def test_read_whole_and_in_parts(self):
        name = self.filenames[JELLINEK]
        with open(os.path.join(self.settings.doc_dir, name), 'rb') as f:
            data = f.read()
        fh = self.fs.open('/all/' + name, os.O_RDONLY)
        try:
            self.assertEqual(self.fs.read('/all/' + name, len(data) + 100, 0, fh), data)
            self.assertEqual(self.fs.read('/all/' + name, 10, 5, fh), data[5:15])
        finally:
            self.fs.release('/all/' + name, fh)

    def test_writing_is_refused(self):
        path = '/all/' + self.filenames[JELLINEK]
        for flags in (os.O_WRONLY, os.O_RDWR, os.O_RDONLY | os.O_TRUNC):
            self.assertEqual(self.errno_of(self.fs.open, path, flags), errno.EROFS)

    def test_authors(self):
        jellinek = self.article(JELLINEK).authors[0]
        name = xlfs.author_name(jellinek)
        self.assertEqual(name, '%s, %s' % (jellinek.surname, jellinek.given_name))
        self.assertIn(name, self.listing('/author'))
        self.assertIn(self.filenames[JELLINEK], self.listing('/author/' + name))
        self.fs.getattr('/author/%s/%s' % (name, self.filenames[JELLINEK]))

    def test_editors_are_listed(self):
        chapter = self.article(CHAPTER)
        # Hovius edited the book but wrote none of the chapter
        (editor,) = [e for e in chapter.editors if e.surname not in [a.surname for a in chapter.authors]]
        self.assertIn(self.filenames[CHAPTER], self.listing('/author/' + xlfs.author_name(editor)))

    def test_a_pdf_only_in_its_own_directories(self):
        # The old filesystem found any PDF under any author or journal
        jellinek = xlfs.author_name(self.article(JELLINEK).authors[0])
        other = self.filenames[OTHER_ISSUE]
        self.assertEqual(self.errno_of(self.fs.getattr, '/author/%s/%s' % (jellinek, other)), errno.ENOENT)
        self.assertEqual(self.errno_of(self.fs.getattr, '/tag/none/' + other), errno.ENOENT)

    def test_journal_and_year(self):
        article = self.article(JELLINEK)
        journal = article.issue.journal.title
        self.assertIn(self.filenames[JELLINEK], self.listing('/journal/' + journal))
        year = str(article.get_publication_year())
        self.assertIn(year, self.listing('/publication_year'))
        self.assertIn(self.filenames[JELLINEK], self.listing('/publication_year/' + year))

    def test_year_kept_only_on_the_issue(self):
        # get_earliest_publication only looks at the article's own dates
        article = self.article(JELLINEK)
        self.settings.store.db.del_article_publication_from_article(article.id)
        fs = xlfs.XLibrisFS(self.settings.store, self.settings)
        year = str(self.article(JELLINEK).get_publication_year())
        self.assertIn(self.filenames[JELLINEK], fs.readdir('/publication_year/' + year, None))
        self.assertTrue(stat.S_ISREG(fs.getattr('/all/' + self.filenames[JELLINEK])['st_mode']))

    def test_slash_in_a_journal_title(self):
        article = self.article(JELLINEK)
        article.issue.journal.title = 'Nature/Physics'
        self.settings.store.store_journal(article.issue.journal)
        self.assertIn('Nature\\Physics', self.listing('/journal'))
        self.assertIn(self.filenames[JELLINEK], self.listing('/journal/Nature\\Physics'))

    def test_author_with_no_given_name(self):
        article = self.article(OTHER_ISSUE)
        article._editors = list(article.editors)
        article._authors = [xlstore.Author('', 'Plato')]
        self.settings.store.store_article(article)
        self.assertIn('Plato', self.listing('/author'))
        self.assertIn(self.filenames[OTHER_ISSUE], self.listing('/author/Plato'))

    def test_tags(self):
        self.fs.mkdir('/tag/to read', 0o755)
        self.assertIn('to read', self.listing('/tag'))
        self.assertEqual(self.listing('/tag/to read'), [])
        self.assertEqual(self.errno_of(self.fs.mkdir, '/tag/to read', 0o755), errno.EEXIST)
        cmd.tag([self.filenames[JELLINEK]], ['to read'])
        self.assertEqual(self.listing('/tag/to read'), [self.filenames[JELLINEK]])
        self.assertEqual(self.errno_of(self.fs.rmdir, '/tag/to read'), errno.ENOTEMPTY)
        cmd.untag([self.filenames[JELLINEK]], ['to read'])
        self.fs.mkdir('/tag/empty', 0o755)
        self.fs.rmdir('/tag/empty')
        self.assertNotIn('empty', self.listing('/tag'))

    def test_only_tags_can_be_made(self):
        for path in ('/new', '/author/Someone', '/tag/a/b', '/journal/J'):
            self.assertEqual(self.errno_of(self.fs.mkdir, path, 0o755), errno.EROFS)

    def test_missing_paths(self):
        for path in ('/nothing', '/all/nothing.pdf', '/author/Nobody, A', '/publication_year/1066',
                     '/publication_year/.Trash', '/all/%s/x' % self.filenames[JELLINEK]):
            self.assertEqual(self.errno_of(self.fs.getattr, path), errno.ENOENT, path)

    def test_missing_pdf(self):
        os.remove(os.path.join(self.settings.doc_dir, self.filenames[JELLINEK]))
        self.assertEqual(self.errno_of(self.fs.getattr, '/all/' + self.filenames[JELLINEK]), errno.ENOENT)

    def test_changes_appear_without_remounting(self):
        self.listing('/all')
        cmd.remove([self.filenames[OTHER_ISSUE]])
        self.assertNotIn(self.filenames[OTHER_ISSUE], self.listing('/all'))

    def test_an_unexpected_error_is_EIO(self):
        def broken(*args):
            raise ValueError('broken')
        self.fs.index = broken
        self.assertEqual(self.errno_of(self.fs.getattr, '/all'), errno.EIO)


def _serve(settings, mountpoint, record):
    """Runs in a child process: mounts in the foreground until unmounted"""
    xlfs.mount(settings.store, settings, mountpoint, foreground=True, record=record)


@unittest.skipIf(can_mount(), can_mount())
class MountTests(LibraryTest):
    def setUp(self):
        LibraryTest.setUp(self)
        self.filenames = self.import_dois([JELLINEK, OTHER_ISSUE])
        self.mountpoint = os.path.join(self.settings.xlibris_dir, 'mnt')
        self.record = os.path.join(self.settings.xlibris_dir, 'mountpoint')
        self.addCleanup(self.cleanup)
        self.children = []

    def cleanup(self):
        if xlfs.state(self.mountpoint) in ('mounted', 'stale'):
            xlfs.unmount(self.mountpoint)
        for child in self.children:
            child.join(10)
            if child.is_alive():
                child.kill()

    def serve(self):
        child = multiprocessing.get_context('fork').Process(
            target=_serve, args=(self.settings, self.mountpoint, self.record))
        child.start()
        self.children.append(child)
        self.wait_for('mounted')
        return child

    def wait_for(self, wanted):
        for _ in range(100):
            if xlfs.state(self.mountpoint) == wanted:
                return
            time.sleep(0.1)
        self.fail('%s never became %s' % (self.mountpoint, wanted))

    def test_mount_read_and_unmount(self):
        child = self.serve()
        with open(self.record) as f:
            self.assertEqual(f.read(), self.mountpoint)
        name = self.filenames[JELLINEK]
        self.assertEqual(sorted(os.listdir(os.path.join(self.mountpoint, 'all'))),
                         sorted(self.filenames.values()))
        with open(os.path.join(self.settings.doc_dir, name), 'rb') as f:
            original = f.read()
        with open(os.path.join(self.mountpoint, 'all', name), 'rb') as f:
            self.assertEqual(f.read(), original)
        with self.assertRaises(OSError):
            open(os.path.join(self.mountpoint, 'all', name), 'ab')
        # Mounting again changes nothing
        self.assertFalse(xlfs.mount(self.settings.store, self.settings, self.mountpoint, record=self.record))
        xlfs.unmount(self.mountpoint)
        child.join(10)
        self.assertEqual(child.exitcode, 0)
        self.assertEqual(xlfs.state(self.mountpoint), 'unmounted')
        with open(self.record) as f:
            self.assertEqual(f.read(), '')

    def test_tags_through_the_mount(self):
        self.serve()
        tag_dir = os.path.join(self.mountpoint, 'tag', 'to read')
        os.mkdir(tag_dir)
        self.assertIsNotNone(self.settings.store.get_tag_by_name('to read'))
        os.rmdir(tag_dir)
        self.assertIsNone(self.settings.store.get_tag_by_name('to read'))
        with self.assertRaises(OSError):
            os.mkdir(os.path.join(self.mountpoint, 'all', 'x'))

    def test_a_crashed_mount_is_recovered(self):
        child = self.serve()
        os.kill(child.pid, signal.SIGKILL)
        child.join(10)
        self.wait_for('stale')
        with self.assertRaises(OSError) as caught:
            os.listdir(self.mountpoint)
        self.assertEqual(caught.exception.errno, errno.ENOTCONN)
        # Mounting again clears the stale mount first
        self.serve()
        self.assertIn(self.filenames[JELLINEK], os.listdir(os.path.join(self.mountpoint, 'all')))

    def test_mounting_in_the_background(self):
        # The mounting process returns once the filesystem is up; the
        # filesystem is served by a background process it leaves behind
        script = ('import sys; sys.path.insert(0, %r)\n'
                  'import xlibris.xlibris_fs as xlfs, xlibris.xlibris_db as xldb\n'
                  'import xlibris.xlibris_store as xlstore, xlibris.settings as xlsettings\n'
                  's = xlsettings.Bunch(doc_dir=%r, db_file=%r)\n'
                  's.store = xlstore.XLibrisStore(xldb.XLibrisDB(s.db_file))\n'
                  'xlfs.mount(s.store, s, %r, record=%r)\n') % (
                      fixtures.SRC_DIR, self.settings.doc_dir, self.settings.db_file,
                      self.mountpoint, self.record)
        result = subprocess.run([sys.executable, '-c', script],
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(xlfs.state(self.mountpoint), 'mounted')
        self.assertIn(self.filenames[JELLINEK], os.listdir(os.path.join(self.mountpoint, 'all')))

    def test_a_mount_in_use_needs_a_lazy_unmount(self):
        # As when a shell's current folder is inside the library
        old = self.serve()
        user = subprocess.Popen(['sleep', '30'], cwd=os.path.join(self.mountpoint, 'all'))
        self.addCleanup(user.kill)
        with self.assertRaises(xlfs.MountError):
            xlfs.unmount(self.mountpoint)
        self.assertEqual(xlfs.state(self.mountpoint), 'mounted')
        xlfs.unmount(self.mountpoint, lazy=True)
        self.assertEqual(xlfs.state(self.mountpoint), 'unmounted')
        # A new mount takes its place while the old one is still in use
        self.serve()
        self.assertIn(self.filenames[JELLINEK], os.listdir(os.path.join(self.mountpoint, 'all')))
        # The old server exits once nothing uses its mount
        user.kill()
        user.wait()
        old.join(10)
        self.assertEqual(old.exitcode, 0)

    def test_refuses_a_non_empty_directory(self):
        os.makedirs(self.mountpoint)
        open(os.path.join(self.mountpoint, 'x'), 'w').close()
        with self.assertRaises(xlfs.MountError):
            xlfs.mount(self.settings.store, self.settings, self.mountpoint)


@unittest.skipIf(FUSE_ERROR, FUSE_ERROR)
class UnmountCommandTests(unittest.TestCase):
    """The fusermount command used, without mounting anything"""

    def run_unmount(self, lazy, which):
        with mock.patch.object(xlfs.shutil, 'which', side_effect=which), \
                mock.patch.object(xlfs.subprocess, 'run',
                                  return_value=subprocess.CompletedProcess([], 0, '', '')) as run:
            xlfs.unmount('/mnt/x', lazy=lazy)
        return run.call_args.args[0]

    def test_fusermount(self):
        which = lambda name: '/usr/bin/' + name if name == 'fusermount3' else None
        self.assertEqual(self.run_unmount(False, which), ['/usr/bin/fusermount3', '-u', '/mnt/x'])
        self.assertEqual(self.run_unmount(True, which), ['/usr/bin/fusermount3', '-u', '-z', '/mnt/x'])

    def test_umount_without_fusermount(self):
        which = lambda name: None
        self.assertEqual(self.run_unmount(False, which), ['umount', '/mnt/x'])
        self.assertEqual(self.run_unmount(True, which), ['umount', '-l', '/mnt/x'])


@unittest.skipIf(FUSE_ERROR, FUSE_ERROR)
class MountCommandTests(LibraryTest):
    """xlibris mount when the library is already mounted by another process"""

    def mount(self, **kwargs):
        with mock.patch.object(xlfs, 'mount', return_value=False):
            return cmd.mount(os.path.join(self.settings.xlibris_dir, 'mnt'), **kwargs)

    def test_in_the_background_it_is_fine(self):
        self.assertTrue(self.mount())

    def test_lazy_is_passed_on(self):
        mountpoint = os.path.join(self.settings.xlibris_dir, 'mnt')
        for lazy in (False, True):
            with mock.patch.object(xlfs, 'state', return_value='mounted'), \
                    mock.patch.object(xlfs, 'unmount') as unmount:
                self.assertTrue(cmd.unmount(mountpoint, lazy=lazy))
            unmount.assert_called_once_with(mountpoint, lazy=lazy)

    def test_in_the_foreground_it_is_a_failure(self):
        # The service runs it in the foreground and must see that it failed
        self.assertFalse(self.mount(foreground=True))
        self.assertFalse(self.mount(debug=True))
