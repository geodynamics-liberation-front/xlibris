"""
The xlibris filesystem: a read-only view of the library, mounted with FUSE.

    all/                         every PDF
    author/Surname, Given/       the PDFs an author wrote or edited
    venue/Title/                 the PDFs of a venue: a journal, meeting, book series or book, a university
    tag/name/                    a tag's PDFs; mkdir and rmdir here add and
                                 remove (empty) tags
    publication_year/1998/       PDFs by year of publication

A '/' in a name, which a filename can't hold, is shown as '\\', as it is
in the stored filenames.

FUSE is reached through mfusepy, which loads libfuse 3 (or 2) with ctypes,
so nothing has to be compiled against FUSE headers.
"""
import errno
import os
import shutil
import stat
import subprocess
import time

import mfusepy
from mfusepy import FuseOSError

from .xlibris_store import Tag
from . import LOG

FSNAME = 'xlibris'
SLASH = '\\'

ALL = 'all'
AUTHOR = 'author'
JOURNAL = 'venue'
TAG = 'tag'
YEAR = 'publication_year'
CATEGORIES = (ALL, AUTHOR, JOURNAL, TAG, YEAR)

WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC


def to_name(text):
    """A name for a directory: '/' can't be in one"""
    return str(text).replace('/', SLASH)


def from_name(name):
    return name.replace(SLASH, '/')


def author_name(author):
    if author.given_name:
        return to_name('%s, %s' % (author.surname, author.given_name))
    return to_name(author.surname)


def _seconds_to_ns(seconds):
    return int(seconds * 1e9)


class Index(object):
    """
    Every directory of the filesystem and the files in it, read from the
    store at once.  Listing a directory of N files makes N+1 lookups, so
    reading the store for each one would be slow; instead the index is
    rebuilt only when the database file changes.
    """
    def __init__(self, store, doc_dir):
        self.store = store
        self.doc_dir = doc_dir
        self.files = {}          # filename -> modification time (ns)
        self.dirs = {c: {} for c in CATEGORIES if c != ALL}   # category -> name -> set(filename)
        self._build()

    def _add(self, category, name, filename):
        if name:
            self.dirs[category].setdefault(name, set()).add(filename)

    def _build(self):
        # Names more than one person has: their folders add the person's #id
        names = {}
        for row in self.store.db.get_all_author():
            if row['alias_to'] in (None, ''):
                name = author_name(self.store.author_from_row(row))
                names[name] = names.get(name, 0) + 1
        self._shared = {n for n, count in names.items() if count > 1}
        for tag in self.store.get_all_tag():
            self.dirs[TAG].setdefault(to_name(tag.name), set())
        for article in self.store.get_all_article():
            filename = article.filename
            if not filename:
                continue
            try:
                self._add_article(article, filename)
            except Exception:
                # One bad record must not hide the rest of the library
                LOG.exception('Indexing %s', filename)
                self.files.setdefault(filename, None)

    def _add_article(self, article, filename):
        self.files[filename] = self._time(article)
        for person in list(article.authors) + list(article.editors):
            name = author_name(person)
            if name in self._shared and person.id is not None:
                name = '%s #%d' % (name, person.id)
            self._add(AUTHOR, name, filename)
        issue = article.issue
        if issue is not None and issue.journal is not None and issue.journal.title:
            self._add(JOURNAL, to_name(issue.journal.title), filename)
        for tag in article.tags:
            self._add(TAG, to_name(tag.name), filename)
        try:
            year = article.get_publication_year()
        except (IndexError, KeyError, AttributeError):
            year = None
        if year not in (None, ''):
            self._add(YEAR, str(year), filename)

    def _time(self, article):
        """The publication date, or None to use the PDF's own time"""
        try:
            return _seconds_to_ns(article.get_earliest_publication().time())
        except Exception:
            pass
        try:
            # Dates kept only on the issue
            pubs = sorted(article.issue.publications.values(), key=lambda p: p.time())
            return _seconds_to_ns(pubs[0].time())
        except Exception:
            return None

    def lookup(self, parts):
        """
        ('dir', [names]) or ('file', filename) for a path's parts;
        None when there is no such path
        """
        depth = len(parts)
        if depth == 0:
            return ('dir', list(CATEGORIES))
        category = parts[0]
        if category not in CATEGORIES:
            return None
        if category == ALL:
            if depth == 1:
                return ('dir', list(self.files))
            if depth == 2 and parts[1] in self.files:
                return ('file', parts[1])
            return None
        entries = self.dirs[category]
        if depth == 1:
            return ('dir', list(entries))
        if parts[1] not in entries:
            return None
        if depth == 2:
            return ('dir', list(entries[parts[1]]))
        if depth == 3 and parts[2] in entries[parts[1]]:
            return ('file', parts[2])
        return None


def _errors(method):
    """Turns an unexpected exception into EIO, after logging it"""
    def wrapper(self, *args, **kwargs):
        try:
            return method(self, *args, **kwargs)
        except FuseOSError:
            raise
        except Exception:
            LOG.exception('%s%r', method.__name__, args)
            raise FuseOSError(errno.EIO)
    wrapper.__name__ = method.__name__
    wrapper.__doc__ = method.__doc__
    return wrapper


class XLibrisFS(mfusepy.Operations):
    use_ns = True

    def __init__(self, store, settings):
        self.store = store
        self.doc_dir = settings.doc_dir
        self.db_file = settings.db_file
        self.uid = os.getuid()
        self.gid = os.getgid()
        self.started = time.time_ns()
        self._index = None
        self._index_key = None

    # The index, rebuilt when the database changes
    def index(self):
        try:
            st = os.stat(self.db_file)
            key = (st.st_mtime_ns, st.st_size, st.st_ino)
        except OSError:
            key = None
        if self._index is None or key != self._index_key or key is None:
            self._index = Index(self.store, self.doc_dir)
            self._index_key = key
        return self._index

    def invalidate(self):
        self._index = None

    def _lookup(self, path):
        parts = [p for p in path.split('/') if p]
        found = self.index().lookup(parts)
        if found is None:
            raise FuseOSError(errno.ENOENT)
        return parts, found

    def _pdf(self, filename):
        return os.path.join(self.doc_dir, filename)

    # Reading
    @_errors
    def getattr(self, path, fh=None):
        parts, (kind, value) = self._lookup(path)
        if kind == 'dir':
            writable = len(parts) == 1 and parts[0] == TAG
            return dict(st_mode=stat.S_IFDIR | (0o755 if writable else 0o555),
                        st_nlink=2, st_uid=self.uid, st_gid=self.gid,
                        st_atime=self.started, st_mtime=self.started, st_ctime=self.started)
        try:
            file_st = os.stat(self._pdf(value))
        except FileNotFoundError:
            LOG.warning('The PDF of %s is missing from %s', value, self.doc_dir)
            raise FuseOSError(errno.ENOENT)
        published = self.index().files.get(value) or file_st.st_mtime_ns
        return dict(st_mode=stat.S_IFREG | 0o444, st_nlink=1, st_size=file_st.st_size,
                    st_uid=self.uid, st_gid=self.gid,
                    st_atime=published, st_mtime=published, st_ctime=file_st.st_ctime_ns)

    @_errors
    def readdir(self, path, fh):
        parts, (kind, names) = self._lookup(path)
        if kind != 'dir':
            raise FuseOSError(errno.ENOTDIR)
        return ['.', '..'] + sorted(names)

    @_errors
    def open(self, path, flags):
        if flags & WRITE_FLAGS:
            raise FuseOSError(errno.EROFS)
        parts, (kind, value) = self._lookup(path)
        if kind == 'dir':
            raise FuseOSError(errno.EISDIR)
        return os.open(self._pdf(value), os.O_RDONLY)

    @_errors
    def read(self, path, size, offset, fh):
        return os.pread(fh, size, offset)

    @_errors
    def release(self, path, fh):
        os.close(fh)
        return 0

    @_errors
    def statfs(self, path):
        sv = os.statvfs(self.doc_dir)
        return dict(f_bsize=sv.f_bsize, f_frsize=sv.f_frsize, f_blocks=sv.f_blocks,
                    f_bfree=sv.f_bfree, f_bavail=sv.f_bavail, f_files=sv.f_files,
                    f_ffree=sv.f_ffree, f_favail=sv.f_favail, f_namemax=255)

    # Tags are the only thing that can be changed
    def _tag_path(self, path):
        parts = [p for p in path.split('/') if p]
        if len(parts) != 2 or parts[0] != TAG:
            raise FuseOSError(errno.EROFS)
        return from_name(parts[1])

    @_errors
    def mkdir(self, path, mode):
        name = self._tag_path(path)
        if self.store.get_tag_by_name(name) is not None:
            raise FuseOSError(errno.EEXIST)
        self.store.store_tag(Tag(name))
        self.invalidate()
        return 0

    @_errors
    def rmdir(self, path):
        name = self._tag_path(path)
        tag = self.store.get_tag_by_name(name)
        if tag is None:
            raise FuseOSError(errno.ENOENT)
        if len(self.store.get_article_from_tag(tag)) > 0:
            raise FuseOSError(errno.ENOTEMPTY)
        self.store.db.del_tag(tag.id)
        self.invalidate()
        return 0


#
# Mounting
#
class MountError(Exception):
    pass


def _fusermount(lazy=False):
    for name in ('fusermount3', 'fusermount'):
        path = shutil.which(name)
        if path:
            return [path, '-u'] + (['-z'] if lazy else [])
    return ['umount'] + (['-l'] if lazy else [])


def _mounts():
    """(fstype, mountpoint, source) of each mount, from /proc"""
    try:
        with open('/proc/self/mounts') as f:
            lines = f.read().splitlines()
    except OSError:
        return []
    unescape = lambda s: s.encode().decode('unicode_escape').encode('latin-1').decode('utf-8', 'replace')
    mounts = []
    for line in lines:
        fields = line.split()
        if len(fields) >= 3:
            mounts.append((fields[2], unescape(fields[1]), unescape(fields[0])))
    return mounts


def state(mountpoint):
    """
    'unmounted', 'mounted' (a working xlibris mount), 'stale' (an xlibris
    whose process has gone: 'Transport endpoint is not connected') or
    'other' (something else is mounted there)
    """
    try:
        os.stat(mountpoint)
    except OSError as e:
        if e.errno == errno.ENOTCONN:
            return 'stale'
        if e.errno == errno.ENOENT:
            return 'unmounted'
        raise
    for fstype, point, source in _mounts():
        if point == mountpoint:
            if fstype.startswith('fuse') and source == FSNAME:
                return 'mounted'
            return 'other'
    return 'unmounted'


def unmount(mountpoint, lazy=False):
    """
    Unmounts the library.  This fails while a process has a file or its
    current folder in it, unless lazy: then it is detached at once, and
    whatever is still using it keeps the old view until it lets go.
    """
    result = subprocess.run(_fusermount(lazy) + [mountpoint], capture_output=True, text=True)
    if result.returncode != 0:
        raise MountError((result.stderr or result.stdout).strip() or
                         'Could not unmount %s' % mountpoint)


def mount(store, settings, mountpoint, foreground=False, debug=False, options=(), record=None):
    """
    Mounts the library at mountpoint.  An earlier xlibris left mounted there
    by a crash is unmounted first.  Unless foreground, this returns once the
    filesystem is mounted and a background process serves it.  record, a
    file, holds the mountpoint while it is mounted.
    """
    mountpoint = os.path.abspath(mountpoint)
    current = state(mountpoint)
    if current == 'mounted':
        if record:
            _write(record, mountpoint)
        return False
    if current == 'other':
        raise MountError('Something else is mounted at %s' % mountpoint)
    if current == 'stale':
        LOG.info('Unmounting a stale xlibris mount at %s', mountpoint)
        unmount(mountpoint)
    os.makedirs(mountpoint, exist_ok=True)
    if os.listdir(mountpoint):
        raise MountError('%s is not empty' % mountpoint)

    kwargs = {}
    for option in options:
        key, _, value = option.partition('=')
        kwargs[key] = value if value else True
    kwargs.update(fsname=FSNAME, subtype=FSNAME, foreground=foreground or debug,
                  debug=debug, nothreads=True, default_permissions=True)
    # The record is written first: in the background, the process that
    # mounts is not the one left running, and it exits as soon as the
    # filesystem is up
    if record:
        _write(record, mountpoint)
    try:
        mfusepy.FUSE(XLibrisFS(store, settings), mountpoint, **kwargs)
    except RuntimeError as e:
        if record:
            _clear(record, mountpoint)
        raise MountError('Could not mount %s: %s' % (mountpoint, e))
    # Unmounted
    if record:
        _clear(record, mountpoint)
    return True


def _write(record, mountpoint):
    with open(record, 'w') as f:
        f.write(mountpoint)


def _clear(record, mountpoint):
    try:
        with open(record) as f:
            if f.read().strip() != mountpoint:
                return
        open(record, 'w').close()
    except OSError:
        pass
