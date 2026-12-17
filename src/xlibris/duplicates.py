"""
Entries the library holds twice, and their repairs:

- a published paper whose stored PDF is the same file as its own preprint's
  or manuscript's, which open-access sources can give for the paper: it is
  turned into a placeholder;
- one paper under two DOIs that differ only in letter case, or where one
  lost the text between '<' and '>': the two are merged;
- any other entries whose stored PDFs are the same file, and published
  papers whose PDF looks like a preprint: for the operator to decide.
"""
import os
import re

from . import LOG
from . import settings
from . import nodoi as xnodoi
from . import pdf as xpdf
from . import xlibris_store as xlstore


def describe(article):
    """How an entry is known: its DOI, the paper it is a version of, or its kind"""
    if article.doi:
        return 'doi:%s' % article.doi
    if article.version_of:
        return '%s of doi:%s' % (article.type, article.version_of)
    return '%s without a DOI' % article.type


def same_doi(a, b):
    """Whether two DOIs are the same: DOIs are the same in any case"""
    return bool(a) and bool(b) and a.lower() == b.lower()


def same_entry(existing, article):
    """Whether article, being imported, is the entry existing already is"""
    if existing.doi or article.doi:
        return same_doi(existing.doi, article.doi)
    return (existing.type == article.type and same_doi(existing.version_of, article.version_of))


def _stripped(doi):
    """A DOI as old xlibris stored it, without the text between '<' and '>'"""
    return re.sub(r'<[^>]*>', '', doi)


def _path(article):
    return os.path.join(settings.settings.doc_dir, article.filename)


def _articles():
    store = settings.settings.store
    rows = store.db._select('SELECT filename FROM article ORDER BY id', ['filename'], ())
    return [a for a in (store.get_article_by_filename(r['filename']) for r in rows if r['filename'])
            if a is not None]


def identical_files(articles=None):
    """Lists of entries whose stored PDFs are byte for byte the same"""
    articles = _articles() if articles is None else articles
    by_size = {}
    for a in articles:
        try:
            by_size.setdefault(os.path.getsize(_path(a)), []).append(a)
        except OSError:
            continue
    groups = []
    for same_size in by_size.values():
        if len(same_size) < 2:
            continue
        by_hash = {}
        for a in same_size:
            by_hash.setdefault(xnodoi.file_hash(_path(a)), []).append(a)
        groups.extend(g for g in by_hash.values() if len(g) > 1)
    return sorted(groups, key=lambda g: g[0].filename)


def doi_forms(articles=None):
    """
    (keep, drop) pairs of entries that are one paper under DOIs written
    differently.  keep has the DOI with '<...>' where drop lost it; between
    DOIs differing only in case, the one printed on its PDF, else the
    earlier entry.
    """
    articles = _articles() if articles is None else articles
    with_doi = [a for a in articles if a.doi]
    pairs = []
    seen = set()
    for a in with_doi:
        for b in with_doi:
            if a.id >= b.id or (a.id, b.id) in seen:
                continue
            if same_doi(a.doi, b.doi):
                keep, drop = _printed_first(a, b)
            elif '<' in a.doi and same_doi(_stripped(a.doi), b.doi):
                keep, drop = a, b
            elif '<' in b.doi and same_doi(_stripped(b.doi), a.doi):
                keep, drop = b, a
            else:
                continue
            seen.add((a.id, b.id))
            pairs.append((keep, drop))
    return pairs


def _printed_first(a, b):
    """Of two entries whose DOIs differ in case, the one whose DOI its PDF prints, else a"""
    for one, other in ((a, b), (b, a)):
        try:
            if one.doi in xpdf.first_pages_text(_path(one)):
                return one, other
        except Exception:
            pass
    return a, b


def find(articles=None):
    """
    What the library holds twice, as a dict:
    'published': (paper, version) pairs, a published paper whose PDF is the
        same file as its preprint's or manuscript's;
    'doi_forms': (keep, drop) pairs, one paper under DOIs written differently;
    'same_file': other lists of entries whose PDFs are the same file;
    'looks_like_preprint': (paper, why) for published papers whose PDF
        looks like a preprint but is not the same file as one in the library.
    """
    articles = _articles() if articles is None else articles
    found = {'published': [], 'doi_forms': doi_forms(articles), 'same_file': [],
             'looks_like_preprint': []}
    merged = {frozenset((k.id, d.id)) for k, d in found['doi_forms']}
    for group in identical_files(articles):
        explained = set()
        for paper in group:
            for version in group:
                if paper.doi and version.version_of and same_doi(version.version_of, paper.doi):
                    found['published'].append((paper, version))
                    explained.update((paper.id, version.id))
        ids = frozenset(a.id for a in group)
        # Anything else sharing the file, unless it is a pair merge repairs
        if any(a.id not in explained for a in group) and ids not in merged:
            found['same_file'].append(group)
    published_ids = {p.id for p, v in found['published']}
    for a in articles:
        # A thesis is submitted to its university, and says so
        if a.type in (xlstore.PREPRINT, xlstore.MANUSCRIPT, xlstore.PHD_THESIS, xlstore.MASTERS_THESIS) \
                or not a.doi or a.id in published_ids:
            continue
        versions = [v for v in articles if v.version_of and same_doi(v.version_of, a.doi)]
        try:
            why = xpdf.preprint_marks(_path(a), versions[0].doi if versions else None)
        except Exception:
            why = None
        if why and not _is_placeholder(a):
            found['looks_like_preprint'].append((a, why))
    return found


def _is_placeholder(article):
    from . import placeholder as xplaceholder
    return xplaceholder.is_placeholder(article)


def report(found, out):
    """Writes what find found, and the commands that repair it"""
    w = out.write
    if found['published']:
        w('Published papers stored with their own preprint\'s or manuscript\'s PDF '
          '(xlibris duplicates --repair turns each into a placeholder):\n')
        for paper, version in found['published']:
            w('  %s\n    holds the same file as its %s, %s\n' % (paper.filename, version.type, version.filename))
        w('\n')
    if found['doi_forms']:
        w('One paper under two forms of its DOI (xlibris merge KEEP DROP keeps the first, '
          'with the tags of both):\n')
        for keep, drop in found['doi_forms']:
            w('  xlibris merge "%s" "%s"\n' % (keep.filename, drop.filename))
        w('\n')
    if found['same_file']:
        w('Different entries whose PDFs are the same file, for you to decide:\n')
        for group in found['same_file']:
            for a in group:
                w('  %s  (%s)\n' % (a.filename, describe(a)))
            w('\n')
    if found['looks_like_preprint']:
        w('Published papers whose PDF looks like a preprint or manuscript, for you to decide '
          '(xlibris placeholder FILE stands a placeholder in for one):\n')
        for a, why in found['looks_like_preprint']:
            w('  %s: %s\n' % (a.filename, why))
        w('\n')
    if not any(found.values()):
        w('Nothing is held twice.\n')


def as_json(found):
    def entry(a):
        return {'filename': a.filename, 'doi': a.doi, 'type': a.type, 'version_of': a.version_of}
    return {
        'published': [{'paper': entry(p), 'version': entry(v)} for p, v in found['published']],
        'doi_forms': [{'keep': entry(k), 'drop': entry(d)} for k, d in found['doi_forms']],
        'same_file': [[entry(a) for a in g] for g in found['same_file']],
        'looks_like_preprint': [{'paper': entry(a), 'why': why} for a, why in found['looks_like_preprint']],
    }


# Repairs
def to_placeholder(article, out):
    """
    Stands xlibris's placeholder PDF in for an entry's stored PDF, keeping
    its name, details and tags, and its text with it.  The placeholder shows
    the paper's preprint or manuscript, if the library holds one.
    """
    from . import placeholder as xplaceholder
    xplaceholder.write(article)
    shown, _ = xplaceholder.version_to_show(article)
    out.write('%s is now a placeholder%s.\n' % (article.filename, ', showing its %s %s'
              % (xplaceholder.KIND.get(shown.type, shown.type), shown.filename) if shown else ''))


def repair(found, out):
    """Turns every published paper stored with its own version's PDF into a placeholder"""
    done = set()
    for paper, version in found['published']:
        if paper.id not in done:
            to_placeholder(paper, out)
            done.add(paper.id)
    return len(done)


class MergeError(ValueError):
    pass


def merge(keep, drop, out):
    """
    Makes drop part of keep: keep gets drop's tags and identifiers, the
    preprints and manuscripts of drop become keep's, and drop, its text and
    its PDF are removed.  Only for one paper under two forms of its DOI, or
    two entries whose PDFs are the same file.
    """
    from . import command
    store = settings.settings.store
    if keep.id == drop.id:
        raise MergeError('%s and %s are the same entry' % (keep.filename, drop.filename))
    same_paper = keep.doi and drop.doi and (same_doi(keep.doi, drop.doi)
                                            or same_doi(_stripped(keep.doi), drop.doi)
                                            or same_doi(keep.doi, _stripped(drop.doi)))
    if not same_paper:
        try:
            same_file = xnodoi.file_hash(_path(keep)) == xnodoi.file_hash(_path(drop))
        except OSError:
            same_file = False
        if not same_file:
            raise MergeError('%s (%s) and %s (%s) are neither one paper under two forms of its DOI '
                             'nor the same file' % (keep.filename, describe(keep),
                                                    drop.filename, describe(drop)))
    tags = [t.name for t in drop.tags]
    with store.db.transaction():
        for name in tags:
            store.tag_article(keep, xlstore.Tag(name))
        store.db.move_identifiers(drop.id, keep.id)
        store.db.move_check_settings(drop.id, keep.id)
        if drop.doi and keep.doi:
            store.db.relink_versions(drop.doi, keep.doi)
    command.remove([drop.filename])
    out.write('Merged %s into %s%s.\n' % (drop.filename, keep.filename,
                                          ', adding the tags %s' % ', '.join(tags) if tags else ''))
    LOG.debug('Merged %s into %s', drop.filename, keep.filename)
