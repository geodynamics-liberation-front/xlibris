"""
Checks of the library's files against its entries.  A file in the
documents folder that no entry names is one of:

- a copy: the same bytes as an entry's file, such as the file an older
  xlibris left behind when it renamed an entry, or what a failed import
  left (.importing-...).  The library already holds it.
- another version: named for an entry's DOI, with other bytes, such as a
  scan from before it was OCR'd.  Which to keep is the operator's call.
- a PDF not in the library: neither of these.  It should be imported.

Entries whose file is missing are listed too, placeholders that don't
show the preprint or manuscript the library now holds of their paper (see
the placeholder module), people who may be one person, and papers placed
with one of several people of a name by a guess (see the authors module).

find() changes nothing; fix() removes the copies and makes out-of-date
placeholders again.
"""
import hashlib
import os
import shlex

from . import authors as xauthors
from . import placeholder as xplaceholder
from . import settings


def _sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def _doi_in_name(doi):
    """A DOI as xlibris's file names end with it"""
    return doi.replace('/', '\\')


def find(ignore_affirmed=False):
    """
    ignore_affirmed: list people affirmed different too, if they may be one.
    {'copies': [(name, entry)], 'versions': [(name, entry)],
     'not_imported': [name], 'missing': [entry]}
    """
    store = settings.settings.store
    doc_dir = settings.settings.doc_dir
    named = {}
    for article in store.get_all_article():
        if article.filename:
            named[article.filename] = article
    present = sorted(n for n in os.listdir(doc_dir) if os.path.isfile(os.path.join(doc_dir, n)))
    unnamed = [n for n in present if n not in named]
    found = {'copies': [], 'versions': [], 'not_imported': [],
             'missing': [named[n] for n in sorted(named) if not os.path.isfile(os.path.join(doc_dir, n))],
             'placeholders': [a for n, a in sorted(named.items())
                              if a.doi and os.path.isfile(os.path.join(doc_dir, n))
                              and xplaceholder.is_placeholder(a) and xplaceholder.out_of_date(a)],
             'similar_authors': xauthors.similar(store, ignore_affirmed),
             'guessed_authors': xauthors.guesses(store)}
    if not unnamed:
        return found
    by_hash = {}
    for name, article in named.items():
        path = os.path.join(doc_dir, name)
        if os.path.isfile(path):
            by_hash.setdefault(_sha256(path), article)
    for name in unnamed:
        held = by_hash.get(_sha256(os.path.join(doc_dir, name)))
        if held is not None:
            found['copies'].append((name, held))
            continue
        stem = os.path.splitext(name)[0]
        same_doi = [a for a in named.values() if a.doi and stem.endswith('-' + _doi_in_name(a.doi))]
        if same_doi:
            found['versions'].append((name, same_doi[0]))
        else:
            found['not_imported'].append(name)
    return found


def report(found, out):
    """Writes what find() found; returns the number of problems"""
    doc_dir = settings.settings.doc_dir

    def path(name):
        return shlex.quote(os.path.join(doc_dir, name))
    if found['copies']:
        out.write('Extra copies of files the library already holds, under old names '
                  '(xlibris lint --fix removes them):\n')
        for name, held in found['copies']:
            out.write('  %s\n    a copy of %s\n' % (name, held.filename))
    if found['versions']:
        out.write('Other versions of an entry\'s PDF, for you to decide.  To use one instead of the '
                  'entry\'s file, import it; otherwise delete it:\n')
        for name, held in found['versions']:
            out.write('  %s\n    the entry holds %s\n    xlibris import --doi %s %s\n'
                      % (name, held.filename, held.doi, path(name)))
    if found['not_imported']:
        out.write('PDFs not in the library (import them):\n')
        for name in found['not_imported']:
            out.write('  %s\n    xlibris import %s\n' % (name, path(name)))
    if found['missing']:
        out.write('Entries whose file is missing (import the PDF again, or xlibris remove the entry):\n')
        for article in found['missing']:
            out.write('  %s\n' % article.filename)
    if found['placeholders']:
        out.write("Placeholders that don't show what the library holds of their paper "
                  "(xlibris lint --fix makes them again):\n")
        for article in found['placeholders']:
            shown, _ = xplaceholder.version_to_show(article)
            out.write('  %s\n    %s\n' % (article.filename, 'should show its %s %s'
                      % (xplaceholder.KIND.get(shown.type, shown.type), shown.filename) if shown
                      else 'shows a version the library no longer holds'))
    store = settings.settings.store
    if found['similar_authors']:
        out.write('People who may be one person, with their papers.  The command under each joins them '
                  'under the name of the one with an ORCID, or else the most fully written name, once '
                  'you have checked they are one; '
                  'xlibris different A B affirms they are not:\n')
        for group in xauthors.groups(found['similar_authors']):
            out.write('  %s\n' % ';  '.join('%s (%d)' % (xauthors.handle(store, p), store.paper_count(p))
                                             for p in group))
            affirmed = [(a, b) for a, b, yes in found['similar_authors'] if yes and a in group]
            for a, b in affirmed:
                out.write('    [affirmed different: #%d and #%d]\n' % (a, b))
            if affirmed:
                continue
            command, why_not = xauthors.alias_command(store, group)
            out.write('    %s\n' % (command or 'no one command joins them: %s' % why_not))
    if found['guessed_authors']:
        out.write('Papers placed with one of several people of a name by a guess '
                  '(xlibris assign FILE NAME #id places one):\n')
        for article, person in found['guessed_authors']:
            out.write('  %s: %s\n' % (article.filename, xauthors.handle(store, person)))
    n = sum(len(found[k]) for k in ('copies', 'versions', 'not_imported', 'missing', 'placeholders',
                                    'guessed_authors'))
    n += len([p for p in found['similar_authors'] if not p[2]])
    if not n:
        out.write('Nothing found.\n')
    return n


def fix_placeholders(found, out):
    """Makes the out-of-date placeholders again, if each still is one; returns how many"""
    n = 0
    for article in found['placeholders']:
        if xplaceholder.is_placeholder(article) and xplaceholder.out_of_date(article):
            xplaceholder.write(article)
            out.write('Made %s again\n' % article.filename)
            n += 1
    return n


def fix(found, out):
    """Removes the extra copies, if still a copy and named by no entry; returns how many"""
    doc_dir = settings.settings.doc_dir
    store = settings.settings.store
    removed = 0
    for name, held in found['copies']:
        path = os.path.join(doc_dir, name)
        held_path = os.path.join(doc_dir, held.filename)
        # Named, or changed, since find() ran: keep it
        if store.db.get_article_by_filename(name) is not None or not os.path.isfile(path):
            continue
        if not os.path.isfile(held_path) or _sha256(path) != _sha256(held_path):
            continue
        os.remove(path)
        out.write('Removed %s\n' % name)
        removed += 1
    return removed
