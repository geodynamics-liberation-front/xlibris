"""
xlibris watch: imports each PDF that arrives in a folder, as xlibris import
does, asking what import asks, while the command runs in a terminal.

A folder is polled, which works on Linux and macOS alike, and a file is
taken once it has stopped growing: a browser's partial download
(.crdownload, .part and the like) is never taken.  PDFs that arrive while
one is being imported wait in a queue, in the order they arrived.  Files
already in the folder when it starts are left alone.
"""
import os
import queue
import sys
import threading

from . import LOG
from . import browser

# Seconds between looks at the folder; a file is taken when its size is
# the same at two looks
POLL_INTERVAL = 1.0


class Watcher(browser.DownloadWatcher):
    """Finds every finished PDF that arrived since the last look, each once"""

    def take(self):
        found = []
        while True:
            path = self.poll()
            if path is None:
                return found
            # Taken: not again unless it is downloaded again, under its name
            name = os.path.basename(path)
            try:
                self.before[name] = os.stat(path).st_mtime_ns
            except OSError:
                self.before[name] = None
            found.append(path)


def _look(watcher, waiting, stop, interval):
    while not stop.wait(interval):
        try:
            for path in watcher.take():
                waiting.put(path)
        except Exception:
            LOG.debug('Looking in %s', watcher.directory, exc_info=True)


def watch(directory, import_one, interval=POLL_INTERVAL, out=None, err=None):
    """
    Imports each PDF that arrives in directory with import_one(path), one
    at a time, until interrupted (Ctrl-C).  import_one returns whether the
    file was imported.  Returns ([imported], [not imported], [still
    waiting]).
    """
    out = out or sys.stdout
    err = err or sys.stderr
    directory = os.path.abspath(directory)
    watcher = Watcher(directory)
    waiting = queue.Queue()
    stop = threading.Event()
    looker = threading.Thread(target=_look, args=(watcher, waiting, stop, interval), daemon=True)
    looker.start()
    imported, refused, left = [], [], []
    idle = True
    try:
        while True:
            if idle:
                out.write('Watching %s for new PDFs; Ctrl-C to stop.\n' % directory)
                out.flush()
            try:
                path = waiting.get(timeout=0.5)
            except queue.Empty:
                idle = False
                continue
            more = waiting.qsize()
            out.write('\n%s%s\n' % (os.path.basename(path),
                                    ' (%d more waiting)' % more if more else ''))
            out.flush()
            try:
                done = import_one(path)
            except KeyboardInterrupt:
                left.append(path)
                raise
            except Exception as e:
                LOG.debug('Importing %s', path, exc_info=True)
                err.write('%s was not imported: %s\n' % (os.path.basename(path), e))
                done = False
            (imported if done else refused).append(path)
            idle = waiting.empty()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
    while not waiting.empty():
        left.append(waiting.get())
    out.write('\nStopped watching %s.  Imported %d%s.\n'
              % (directory, len(imported), ', not imported %d' % len(refused) if refused else ''))
    if refused:
        out.write('Not imported:\n%s\n' % '\n'.join('    %s' % p for p in refused))
    if left:
        out.write('Not finished or still waiting, in the folder as they were:\n%s\n' % '\n'.join('    %s' % p for p in left))
    return imported, refused, left
