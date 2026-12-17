"""
Checks of the library's files against its entries:

- files in the documents folder that no entry names, such as a file an
  older xlibris left behind when it renamed an entry, or a copy a failed
  import left (.importing-...);
- entries whose file is missing.

find() changes nothing; fix() removes the files no entry names.  A
missing file is only reported: import the PDF again, or remove the entry.
"""
import os

from . import settings


def find():
    """{'unused': [file names], 'missing': [entries]}"""
    store = settings.settings.store
    doc_dir = settings.settings.doc_dir
    named = {}
    for article in store.get_all_article():
        if article.filename:
            named[article.filename] = article
    present = sorted(n for n in os.listdir(doc_dir) if os.path.isfile(os.path.join(doc_dir, n)))
    unused = [n for n in present if n not in named]
    missing = [named[n] for n in sorted(named) if not os.path.isfile(os.path.join(doc_dir, n))]
    return {'unused': unused, 'missing': missing}


def report(found, out):
    """Writes what find() found; returns the number of problems"""
    if found['unused']:
        out.write('Files no entry names (xlibris lint --fix removes them):\n')
        for name in found['unused']:
            out.write('  %s\n' % name)
    if found['missing']:
        out.write('Entries whose file is missing (import the PDF again, or xlibris remove the entry):\n')
        for article in found['missing']:
            out.write('  %s\n' % article.filename)
    n = len(found['unused']) + len(found['missing'])
    if not n:
        out.write('Nothing found.\n')
    return n


def fix(found, out):
    """Removes the files no entry names; returns how many"""
    doc_dir = settings.settings.doc_dir
    store = settings.settings.store
    removed = 0
    for name in found['unused']:
        # Named since find() ran: keep it
        if store.db.get_article_by_filename(name) is not None:
            continue
        path = os.path.join(doc_dir, name)
        if os.path.isfile(path):
            os.remove(path)
            out.write('Removed %s\n' % name)
            removed += 1
    return removed
