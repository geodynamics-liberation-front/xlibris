"""
Getting a PDF through the user's own browser: xlibris opens the article's
page, the user downloads the PDF there, with their own sign-ins, and
xlibris imports it once it appears in their downloads folder.  Nothing is
automated on the publisher's side.
"""
import os
import shutil
import subprocess
import webbrowser

from . import LOG

# Names browsers give a download that is still in progress
PARTIAL_SUFFIXES = ('.crdownload', '.part', '.download', '.partial', '.tmp')


def default_download_dir():
    """The user's downloads folder: XDG's if it is set up, else ~/Downloads"""
    xdg = shutil.which('xdg-user-dir')
    if xdg:
        try:
            path = subprocess.run([xdg, 'DOWNLOAD'], capture_output=True, text=True,
                                  timeout=5).stdout.strip()
            if path and os.path.isdir(path) and path != os.path.expanduser('~'):
                return path
        except (OSError, subprocess.SubprocessError):
            pass
    return os.path.expanduser(os.path.join('~', 'Downloads'))


def open_page(url):
    """Opens url in the user's browser; False if no browser could be opened"""
    try:
        return webbrowser.open(url)
    except webbrowser.Error as e:
        LOG.info('Opening %s: %s', url, e)
        return False


class DownloadWatcher(object):
    """
    Notices a PDF that arrives in a folder after the watcher was made, once
    the browser has finished writing it.
    """
    def __init__(self, directory):
        self.directory = directory
        # What was there before, and when it last changed
        self.before = {name: self._mtime(name) for name in self._names()}
        self.sizes = {}

    def _names(self):
        try:
            return os.listdir(self.directory)
        except OSError:
            return []

    def _mtime(self, name):
        try:
            return os.stat(os.path.join(self.directory, name)).st_mtime_ns
        except OSError:
            return None

    def poll(self):
        """The path of a finished new PDF, or None yet"""
        for name in sorted(self._names()):
            if name.startswith('.'):
                continue
            if name.lower().endswith(PARTIAL_SUFFIXES):
                continue
            path = os.path.join(self.directory, name)
            try:
                st = os.stat(path)
            except OSError:
                continue
            # Old files, unless the download replaced one of the same name
            if not os.path.isfile(path) or self.before.get(name, -1) == st.st_mtime_ns:
                continue
            # Finished when its size stops changing between polls
            size = st.st_size
            if size == 0 or self.sizes.get(name) != size:
                self.sizes[name] = size
                continue
            if self._is_pdf(path):
                return path
            # Not a PDF: ignore it unless it changes again
            self.before[name] = st.st_mtime_ns
        return None

    @staticmethod
    def _is_pdf(path):
        try:
            with open(path, 'rb') as f:
                return f.read(5) == b'%PDF-'
        except OSError:
            return False
