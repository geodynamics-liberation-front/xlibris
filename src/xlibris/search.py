"""
Searching the library's text, and the commands that keep the text: see
fulltext for how it is stored, and docs/search.md for the design.
"""
import json
import os
import re
import sys

from unidecode import unidecode

from . import LOG
from . import fulltext as ft
from . import settings

# How many passages of one paper a search returns, unless asked otherwise
PER_PAPER = 3
LIMIT = 20
# Words shown on each side of the first match, for people
CONTEXT_WORDS = 30
# The JSON output's format, documented in docs/search.md
JSON_VERSION = 1

# The ranking methods search can use.  Each takes the query a person typed
# and the papers to search, and yields fulltext.Results, best first.
METHODS = {}


def method(name):
    def register(f):
        METHODS[name] = f
        return f
    return register


@method('keyword')
def keyword(store, query, article_ids):
    return store.keyword_search(ft.keyword_query(query), article_ids)


def fuse(ranked_lists, k=60):
    """
    Results from several ranking methods as one list, by reciprocal rank
    fusion: a passage's score is the sum over the methods of 1/(k + rank).
    Results are told apart by their passage, so a passage found by two
    methods is listed once, with the marks of all of them.
    """
    fused = {}
    for results in ranked_lists:
        for rank, r in enumerate(results, 1):
            key = (r.article_id, r.page, r.position)
            if key not in fused:
                fused[key] = ft.Result(r.article_id, r.page, r.position, r.passage_id, r.text,
                                       list(r.marks), 0.0, r.method)
            else:
                f = fused[key]
                f.marks = sorted(set(map(tuple, f.marks)) | set(map(tuple, r.marks)))
                f.marks = [list(m) for m in f.marks]
                if r.method not in f.method.split('+'):
                    f.method += '+' + r.method
            fused[key].score += 1.0 / (k + rank)
    return sorted(fused.values(), key=lambda r: -r.score)


def _error(message):
    # The import's interaction, when there is one, so its output stays together
    from . import command
    if command._interaction is not None:
        command._interaction.error(message)
    else:
        sys.stderr.write(message)


# Keeping the text
# How much where a match is counts: in a paper whose title has the query's
# words, on a paper's first page, or in a reference list, where a paper is
# only mentioned
TITLE_WEIGHT = 2.0
FIRST_PAGE_WEIGHT = 1.5
REFERENCES_WEIGHT = 0.4
_YEAR = re.compile(r'\b(1[89]|20)\d\d[a-z]?\b')
_QUERY_WORD = re.compile(r'\w+')
_OPERATORS = {'and', 'or', 'not', 'near'}


_CITED = re.compile(r'\d+\s*(\(\d+\))?\s*[,:]\s*\d+\s*[-\u2013]\s*\d+|\bdoi\b', re.I)


def looks_like_references(text):
    """
    Whether a passage reads like a reference list: a year every 30 words
    or so, and page ranges ('211, 676-681') or DOIs, which text citing
    papers in passing doesn't have
    """
    words = len(text.split())
    years = len(_YEAR.findall(text))
    return years >= 4 and years * 30 >= words and len(_CITED.findall(text)) >= 2


def _query_words(query):
    return [w for w in (_fold(w) for w in _QUERY_WORD.findall(query))
            if len(w) >= 3 and w not in _OPERATORS]


def _in_title(words, title):
    """Whether every word, or a form of it, is in the title"""
    if not words:
        return False
    title_words = _QUERY_WORD.findall(_fold(title or ''))
    return all(any(t.startswith(w[:max(3, len(w) - 2)]) for t in title_words) for w in words)


def rerank(query, results):
    """
    Results, best first, after weighing where each match is: see
    TITLE_WEIGHT, FIRST_PAGE_WEIGHT and REFERENCES_WEIGHT
    """
    results = list(results)
    if not results:
        return results
    words = _query_words(query)
    titles = {i: p['title'] for i, p in _papers({r.article_id for r in results}).items()}
    for r in results:
        weight = 1.0
        if _in_title(words, titles.get(r.article_id)):
            weight *= TITLE_WEIGHT
        if r.page == 1:
            weight *= FIRST_PAGE_WEIGHT
        if looks_like_references(r.text):
            weight *= REFERENCES_WEIGHT
        r.score *= weight
    return sorted(results, key=lambda r: -r.score)


def text_store():
    return ft.text_store(settings.settings)


def _pdf_path(filename):
    return os.path.join(settings.settings.doc_dir, filename)


def store_text(article):
    """
    Extracts and keeps the text of an article's PDF, as part of importing
    it.  A failure is logged, and never fails the import.
    """
    try:
        status, _ = text_store().update(article.id, _pdf_path(article.filename), force=True)
        return status
    except Exception as e:
        LOG.warning('Could not keep the text of %s: %s', article.filename, e)
        _error('The text of %s was not kept (%s); xlibris extract will try again.\n'
               % (article.filename, e))
        return None


def remove_text(article_id):
    try:
        text_store().remove(article_id)
    except Exception as e:
        LOG.warning('Could not remove the text of article %s: %s', article_id, e)


def _library_files():
    """{article id: filename} of every paper in the library"""
    rows = settings.settings.store.db._select('SELECT id, filename FROM article',
                                              ['id', 'filename'], ())
    return {r['id']: r['filename'] for r in rows}


def extract(force=False, rebuild_index=False, out=None):
    """
    Extracts the text of every paper whose text is not kept, or whose PDF
    has changed since, and forgets the text of papers no longer in the
    library.  Each paper is saved as it is done, so it can be stopped and run
    again.  Returns {status: papers extracted now}.
    """
    out = out or sys.stdout
    store = text_store()
    files = _library_files()
    for gone in set(store.article_ids()) - set(files):
        store.remove(gone)
    if rebuild_index:
        out.write('Rebuilding the keyword index\n')
        store.rebuild_keyword_index()
    done = {}
    total = len(files)
    try:
        for n, (article_id, filename) in enumerate(sorted(files.items(), key=lambda i: i[1] or ''), 1):
            if not filename:
                continue
            status, extracted = store.update(article_id, _pdf_path(filename), force=force)
            if extracted:
                done[status] = done.get(status, 0) + 1
                out.write('[%d/%d] %s: %s\n' % (n, total, filename, status))
                out.flush()
    except KeyboardInterrupt:
        out.write('\nStopped.  The papers done so far are kept; run xlibris extract again to go on.\n')
        raise
    papers, passages = store.counts()
    out.write('Extracted %d papers now.  In all: %s; %d passages.\n'
              % (sum(done.values()), ', '.join('%d %s' % (v, k) for k, v in sorted(papers.items())) or 'none',
                 passages))
    if papers.get(ft.NO_TEXT):
        out.write('%d papers have no text, such as scans; xlibris scans lists them.\n' % papers[ft.NO_TEXT])
    return done


def scans(out=None):
    """Lists the papers whose PDFs have no text to extract, and those that failed"""
    out = out or sys.stdout
    store = text_store()
    files = _library_files()
    listed = 0
    for status, why in ((ft.NO_TEXT, 'no text'), (ft.FAILED, 'could not be read'),
                        (ft.MISSING, 'PDF missing')):
        for article_id in store.with_status(status):
            if article_id in files:
                out.write('%s\t%s\n' % (files[article_id], why))
                listed += 1
    return listed


def page_text(filename, pages, out=None):
    """Prints the stored text of pages of a paper"""
    out = out or sys.stdout
    article = settings.settings.store.get_article_by_filename(filename)
    if article is None:
        _error('Unable to find article for file %s\n' % os.path.basename(filename))
        return False
    store = text_store()
    doc = store.document(article.id)
    if doc is None:
        _error('The text of %s is not kept yet; run xlibris extract.\n' % article.filename)
        return False
    if doc[1] != ft.TEXT:
        _error('%s has no stored text: %s.\n' % (article.filename, doc[1]))
        return False
    ok = True
    for page in pages:
        passages = store.page(article.id, page)
        if not passages:
            _error('%s has no page %d with text (it has %d pages).\n'
                               % (article.filename, page, doc[2]))
            ok = False
            continue
        out.write('== %s, page %d of %d\n%s\n' % (article.filename, page, doc[2], '\n\n'.join(passages)))
    return ok


# Searching
class SearchError(ValueError):
    pass


def _years(spec):
    m = re.fullmatch(r'\s*(\d{4})\s*(?:-\s*(\d{4})\s*)?', spec)
    if not m:
        raise SearchError('a year is 2011, or a range like 2005-2011, not %r' % spec)
    return int(m.group(1)), int(m.group(2) or m.group(1))


def _fold(s):
    return unidecode(s or '').lower()


def papers_matching(tags=(), authors=(), journals=(), years=None):
    """
    The ids of the papers that have all the tags, an author with each
    surname, a journal or book title (or abbreviation) containing each of
    journals, and a year in years (first, last).  None when nothing limits
    them.
    """
    db = settings.settings.store.db
    ids = None

    def narrow(found):
        nonlocal ids
        found = set(found)
        ids = found if ids is None else ids & found
    for tag in tags:
        narrow(r['article_id'] for r in db._select(
            'SELECT at.article_id FROM article_tag at JOIN tag t ON t.id=at.tag_id WHERE t.name=?',
            ['article_id'], (tag,)))
    if authors:
        people = db._select('SELECT aa.article_id, au.surname FROM author_article aa '
                            'JOIN author au ON au.id=aa.author_id', ['article_id', 'surname'], ())
        for name in authors:
            # A word of a surname is enough: Damste for Sinninghe Damsté
            wanted = _fold(name).split()
            narrow(r['article_id'] for r in people
                   if _fold(r['surname']) == ' '.join(wanted)
                   or (len(wanted) == 1 and wanted[0] in _fold(r['surname']).replace('-', ' ').split()))
    if journals:
        rows = db._select('SELECT a.id, j.title, j.abbreviation, i.title FROM article a '
                          'JOIN issue i ON i.id=a.issue_id LEFT JOIN journal j ON j.id=i.journal_id',
                          ['id', 'journal', 'abbreviation', 'book'], ())
        for name in journals:
            narrow(r['id'] for r in rows
                   if any(_fold(name) in _fold(r[k]) for k in ('journal', 'abbreviation', 'book')))
    if years:
        first, last = years
        narrow(r['article_id'] for r in db._select(
            'SELECT article_id FROM article_publication WHERE year BETWEEN ? AND ? '
            'UNION SELECT a.id FROM article a JOIN issue_publication ip ON ip.issue_id=a.issue_id '
            'WHERE ip.year BETWEEN ? AND ?', ['article_id'], (first, last, first, last)))
    return ids


def _papers(ids):
    """{id: what a result shows of the paper}"""
    if not ids:
        return {}
    db = settings.settings.store.db
    marks = ','.join('?' * len(ids))
    papers = {}
    for r in db._select('SELECT a.id, a.doi, a.filename, a.title, a.type, a.version_of, '
                        '(SELECT min(year) FROM article_publication WHERE article_id=a.id) '
                        'FROM article a WHERE a.id IN (%s)' % marks,
                        ['id', 'doi', 'filename', 'title', 'type', 'version_of', 'year'], tuple(ids)):
        papers[r['id']] = dict(r, authors=[], surnames=[])
    for r in db._select('SELECT aa.article_id, au.given_name, au.surname FROM author_article aa '
                        'JOIN author au ON au.id=aa.author_id WHERE aa.article_id IN (%s) '
                        'ORDER BY aa.author_position' % marks,
                        ['article_id', 'given_name', 'surname'], tuple(ids)):
        papers[r['article_id']]['authors'].append(
            ' '.join(p for p in (r['given_name'], r['surname']) if p))
        papers[r['article_id']]['surnames'].append(r['surname'] or '')
    return papers


def search(query, tags=(), authors=(), journals=(), year=None, limit=LIMIT,
           per_paper=PER_PAPER, methods=('keyword',)):
    """
    Searches the library's stored text.  Returns (results, papers, unsearched):
    results are fulltext.Results, best first; papers says what each result's
    paper is, by id; unsearched counts the papers in the search that have no
    stored text.
    """
    for m in methods:
        if m not in METHODS:
            raise SearchError('no search method %r; there is %s' % (m, ', '.join(sorted(METHODS))))
    years = _years(year) if year else None
    store = text_store()
    library = set(_library_files())
    wanted = papers_matching(tags, authors, journals, years)
    wanted = library if wanted is None else wanted & library
    try:
        lists = [METHODS[m](store, query, wanted) for m in methods]
    except ft.QueryError as e:
        raise SearchError(str(e))
    ranked = lists[0] if len(lists) == 1 else fuse([list(results) for results in lists])
    ranked = rerank(query, ranked)
    results = []
    count = {}
    for r in ranked:
        if r.article_id not in wanted:
            continue
        if per_paper and count.get(r.article_id, 0) >= per_paper:
            continue
        count[r.article_id] = count.get(r.article_id, 0) + 1
        results.append(r)
        if limit and len(results) >= limit:
            break
    # A placeholder stands in for a PDF xlibris doesn't have: it is not
    # counted as a paper whose text was not searched
    with_text = set(store.with_status(ft.TEXT)) | set(store.with_status(ft.PLACEHOLDER))
    unsearched = len([i for i in wanted if i not in with_text])
    return results, _papers({r.article_id for r in results}), unsearched


def snippet(result, words=CONTEXT_WORDS, start_mark='**', end_mark='**'):
    """The passage around its first match, with the matches marked"""
    text = result.text
    marked = []
    last = 0
    for s, e in result.marks:
        marked.append(text[last:s] + start_mark + text[s:e] + end_mark)
        last = e
    marked.append(text[last:])
    text = ''.join(marked)
    tokens = text.split(' ')
    first = next((i for i, t in enumerate(tokens) if start_mark in t), 0)
    lo = max(0, first - words)
    hi = min(len(tokens), first + words + 1)
    return ('… ' if lo else '') + ' '.join(tokens[lo:hi]) + (' …' if hi < len(tokens) else '')


def result_dict(rank, result, paper):
    return {
        'rank': rank,
        'filename': paper['filename'],
        'doi': paper['doi'],
        'type': paper['type'],
        'version_of': paper['version_of'],
        'title': paper['title'],
        'authors': paper['authors'],
        'year': paper['year'],
        'page': result.page,
        'passage': {'page': result.page, 'position': result.position},
        'text': result.text,
        'marks': result.marks,
        'score': round(result.score, 6),
        'method': result.method,
    }


def cited_authors(surnames):
    """Authors as a citation gives them: Hansen, Hansen & Yuen, Hansen et al."""
    surnames = [s for s in surnames if s]
    if len(surnames) > 2:
        return '%s et al.' % surnames[0]
    return ' & '.join(surnames)


def print_results(query, results, papers, unsearched, as_json=False, out=None, methods=('keyword',)):
    out = out or sys.stdout
    if as_json:
        json.dump({'version': JSON_VERSION, 'query': query, 'methods': list(methods),
                   'unsearched_papers': unsearched,
                   'results': [result_dict(n, r, papers[r.article_id]) for n, r in enumerate(results, 1)]},
                  out, ensure_ascii=False, indent=1)
        out.write('\n')
        return
    bold = out.isatty() if hasattr(out, 'isatty') else False
    start, end = ('\x1b[1m', '\x1b[0m') if bold else ('**', '**')
    for n, r in enumerate(results, 1):
        p = papers[r.article_id]
        who = cited_authors(p['surnames'])
        if p['doi']:
            ident = 'doi:%s' % p['doi']
        elif p['version_of']:
            ident = '%s of doi:%s' % (p['type'], p['version_of'])
        else:
            ident = '%s, no DOI' % p['type']
        out.write('%d. %s, page %d\n   %s  %s (%s) %s\n   %s\n\n'
                  % (n, p['filename'], r.page, ident, who, p['year'] or 'n.d.', p['title'],
                     snippet(r, start_mark=start, end_mark=end)))
    papers_found = len({r.article_id for r in results})
    out.write('%d passage%s from %d paper%s.' % (len(results), '' if len(results) == 1 else 's',
                                                 papers_found, '' if papers_found == 1 else 's'))
    if unsearched:
        out.write('  %d papers in the search have no stored text (xlibris scans lists those without any; '
                  'xlibris extract extracts the rest).' % unsearched)
    out.write('\nPassages are extracted text, which garbles equations, tables and columns: '
              'read the page before relying on one.\n')
