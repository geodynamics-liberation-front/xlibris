"""
Documents without a DOI: theses, meeting abstracts, reports, chapters,
lecture notes, articles, manuscripts and supplements, whose details are
given at import instead of fetched from a registry.

They are checked against the PDF as a DOI's record is: the title and at
least one author must be on its first pages.  Other permanent identifiers
(a handle, URN, ISBN, report or abstract number) are kept, and two entries
can't share one.  Their stored names have nodoi-KEY where a DOI would be,
KEY being from the PDF's SHA-256, and are not changed when details are
corrected later.  `xlibris set-doi` turns one into an ordinary DOI entry.

An entry can be marked as not expected to have a DOI, such as lecture notes
or a workshop's abstracts: `xlibris nodoi --search`, which looks up a DOI
for each entry, leaves those out unless forced.
"""
import hashlib
import json
import os
import re
import shlex
import sys
import time

from unidecode import unidecode

from . import lookup
from . import check as xcheck
from . import registry
from . import settings
from . import xlibris_store as xlstore


class NoDoiError(ValueError):
    """Details that can't be used, before anything is looked at"""


# --kind: (type, whether --in is required, what --in is)
KINDS = {
    'thesis': (xlstore.PHD_THESIS, True, 'the university'),
    'abstract': (xlstore.ABSTRACT, True, 'the meeting'),
    'report': (xlstore.REPORT, True, 'the institution or report series'),
    'chapter': (xlstore.BOOK_CHAPTER, True, 'the book'),
    'lecture-notes': (xlstore.LECTURE_NOTES, False, 'the course or collection of notes'),
    'article': (xlstore.JOURNAL_ARTICLE, True, 'the journal or magazine'),
    'manuscript': (xlstore.MANUSCRIPT, False, 'where it was submitted'),
    'supplement': (xlstore.SUPPLEMENT, False, ''),
    'poster': (xlstore.POSTER, True, 'the meeting'),
    'slides': (xlstore.SLIDES, True, 'the meeting or the course'),
    'manual': (xlstore.MANUAL, False, 'the organization or project that publishes it'),
    'other': (xlstore.OTHER, False, 'where it was published or found'),
}
DEGREES = {'phd': xlstore.PHD_THESIS, 'masters': xlstore.MASTERS_THESIS}
# What stands as the journal of an entry given no --in
DEFAULT_CONTAINERS = {
    xlstore.LECTURE_NOTES: 'Lecture notes',
    xlstore.MANUSCRIPT: 'Unpublished manuscripts',
    xlstore.SUPPLEMENT: 'Supplementary material',
    xlstore.MANUAL: 'Manuals',
    xlstore.OTHER: 'Other documents',
}
SCHEMES = ('handle', 'urn', 'isbn', 'report', 'abstract')
KEY_LENGTH = 8


# Identifiers
def parse_identifier(text):
    """
    'SCHEME:VALUE' as (scheme, value, normalized), normalized being what is
    compared to tell whether two entries share it
    """
    scheme, sep, value = (text or '').partition(':')
    scheme = scheme.strip().lower()
    value = value.strip()
    if not sep or scheme not in SCHEMES or not value:
        raise NoDoiError("an identifier is SCHEME:VALUE, SCHEME one of %s, not %r"
                         % (', '.join(SCHEMES), text))
    if scheme == 'handle':
        value = re.sub(r'^(hdl:|https?://hdl\.handle\.net/)', '', value, flags=re.I)
        normalized = value.lower()
    elif scheme == 'urn':
        value = 'urn:' + value
        normalized = value.lower()
    elif scheme == 'isbn':
        normalized = isbn13(value)
        if normalized is None:
            raise NoDoiError('%r is not an ISBN' % value)
    else:
        # SAND92-1382, SAND 92-1382 and sand921382 are one report
        normalized = re.sub(r'[\s_\-./]+', '', unidecode(value)).upper()
    return scheme, value, normalized


def isbn13(text):
    """An ISBN as 13 digits, checked; None if it is not one"""
    digits = re.sub(r'[^0-9Xx]', '', text).upper()
    if len(digits) == 10:
        if not re.fullmatch(r'\d{9}[\dX]', digits):
            return None
        total = sum((10 - i) * (10 if c == 'X' else int(c)) for i, c in enumerate(digits))
        if total % 11:
            return None
        digits = '978' + digits[:9]
        check = (10 - sum((1 if i % 2 == 0 else 3) * int(c) for i, c in enumerate(digits)) % 10) % 10
        return digits + str(check)
    if len(digits) == 13 and digits.isdigit():
        if sum((1 if i % 2 == 0 else 3) * int(c) for i, c in enumerate(digits)) % 10:
            return None
        return digits
    return None


def identifiers(article_id):
    return ['%s:%s' % (r['scheme'], r['value'])
            for r in settings.settings.store.db.get_identifiers(article_id)]


# The same file
def file_hash(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            digest.update(chunk)
    return digest.hexdigest()


def find_duplicate(path):
    """The entry whose stored PDF is the same file as path, or None"""
    store = settings.settings.store
    size = os.path.getsize(path)
    digest = None
    for row in store.db._select('SELECT id, filename FROM article', ['id', 'filename'], ()):
        if not row['filename']:
            continue
        stored = os.path.join(settings.settings.doc_dir, row['filename'])
        try:
            if os.path.getsize(stored) != size:
                continue
        except OSError:
            continue
        digest = digest or file_hash(path)
        if file_hash(stored) == digest:
            return store.get_article_by_filename(row['filename'])
    return None


# Importing
def _interaction():
    from . import command
    return command._interaction


def _authors(texts):
    from . import edit
    people = []
    for text in texts or ():
        try:
            people.extend(edit.parse_people(text))
        except edit.EditError as e:
            raise NoDoiError(str(e))
    return people


def place_typed_authors(store, people):
    """
    Places each typed author whom nobody in the library has exactly the
    name of with the one person whose name they may be, if there is only
    one (authors.similar_person): 'Quill, Dana' with 'Quill, Dana Q.'.  So
    a typed name doesn't make a second person, whom lint would list
    beside the first.  Returns what was done, as lines.
    """
    from . import authors as xauthors
    said = []
    used = []
    for p in people:
        pid = xauthors.similar_person(store, p.given_name, p.surname, used)
        if pid is None:
            continue
        used.append(pid)
        p.id, p._store, p._placed_by = pid, store, 'similar'
        name = '%s, %s' % (p.surname, p.given_name)
        said.append('%s is taken as %s, the only person in the library whose name it may be '
                    '(xlibris alias --undo %s makes it its own person)'
                    % (name, xauthors.handle(store, pid), shlex.quote(name)))
    return said


def _scan_note(f):
    from . import ocr as xocr
    return xocr.scan_note(f)


def _pages(text):
    if not text:
        return None, None
    first, _, last = text.replace('--', '-').partition('-')
    return first.strip() or None, last.strip() or None


def check_against_pdf(f, title, authors):
    """
    The check of the title and authors against the PDF (a check.Result):
    the title and at least one author must reach their thresholds
    """
    return xcheck.check_pdf(f, title, [a.surname for a in authors], need_authors='any')


def refusal(result):
    """What a failed check says: each failing score and its threshold"""
    said = []
    if not result.title_passed:
        said.append("the title's best score is %.2f%s, below the threshold %.2f"
                    % (result.title.score, ' on page %d' % result.title.page if result.title.page else '',
                       result.title_threshold))
    if not result.authors_passed:
        said.append("no author reaches the threshold: %s"
                    % ', '.join('%s %.2f (needs %.2f)' % (s, m.score, t) for s, m, t in result.authors))
    return '; '.join(said)


def import_document(f, kind, title, authors, year, container=None, publisher=None, place=None,
                    date=None, volume=None, issue=None, pages=None, degree='phd', ids=(), url=None,
                    supplement_of=None, doi_expected=True):
    """
    Imports a PDF without a DOI, with the details given.  Returns the
    entry, or None when it was refused, after saying why.  Raises
    NoDoiError for details that can't be used at all.
    """
    from . import command
    out = _interaction()
    store = settings.settings.store
    # Details that are wrong whatever the PDF
    if kind not in KINDS:
        raise NoDoiError('the kind is one of %s, not %r' % (', '.join(KINDS), kind))
    type_, container_needed, container_is = KINDS[kind]
    if kind == 'thesis':
        if degree not in DEGREES:
            raise NoDoiError('a degree is one of %s, not %r' % (', '.join(DEGREES), degree))
        type_ = DEGREES[degree]
    if not (title or '').strip():
        raise NoDoiError('a title is needed')
    people = _authors(authors)
    if not people:
        raise NoDoiError('at least one author is needed')
    if not re.fullmatch(r'\d{4}', str(year or '')):
        raise NoDoiError('the year is four digits, not %r' % year)
    if container_needed and not (container or '').strip():
        raise NoDoiError('a %s needs --in, %s' % (kind, container_is))
    if kind == 'supplement':
        if not supplement_of:
            raise NoDoiError('a supplement needs --supplement-of, the DOI of its paper')
        if container:
            raise NoDoiError("a supplement's paper is given with --supplement-of, not --in")
    elif supplement_of:
        raise NoDoiError('--supplement-of is only for --kind supplement')
    parsed = [parse_identifier(i) for i in ids or ()]
    if len({(s, n) for s, _, n in parsed}) != len(parsed):
        raise NoDoiError('the same identifier is given twice')
    first_page, last_page = _pages(pages)

    # The same file is never stored twice
    duplicate = find_duplicate(f)
    if duplicate is not None:
        _tag_existing(duplicate, f)
        return duplicate
    for scheme, value, normalized in parsed:
        row = store.db.get_identifier(scheme, normalized)
        if row:
            other = store.db._select('SELECT filename FROM article WHERE id=?', ['filename'],
                                     (row['article_id'],))
            out.error('%s:%s is already the identifier of %s, so %s was not imported.\n'
                      % (scheme, value, other[0]['filename'] if other else 'another entry', f))
            return None
    if supplement_of:
        from . import doi as xdoi
        found = xdoi.doi_from_string(supplement_of)
        if not found:
            raise NoDoiError('%r is not a DOI' % supplement_of)
        supplement_of = found[0]
        if store.get_article_by_doi(supplement_of) is None and registry.get_article_from_doi(supplement_of) is None:
            out.error('doi:%s, given as the paper %s is a supplement of, has no record, '
                      'so it was not imported.\n' % (supplement_of, f))
            return None
    result = check_against_pdf(f, title, people)
    out.write('Checked %s: %s.\n' % (f, result.scores()))
    if not result.passed:
        out.error("%s was not imported: %s.  Check the details: the title as printed, and the "
                  "authors' surnames.  (Of its pages, %s.)%s\n" % (f, refusal(result), result.pages.describe(),
                                                                  result.exact_title_note()
                                                                  + _scan_note(f)))
        return None

    for line in place_typed_authors(store, people):
        out.write(line + '\n')

    article = xlstore.Article(None, title.strip(), url or None, None, first_page, last_page, type=type_)
    article.version_of = supplement_of
    name = (container or '').strip() or DEFAULT_CONTAINERS.get(type_, KINDS[kind][2])
    article.issue = xlstore.Issue(volume or '', issue or '', title=name if type_ == xlstore.BOOK_CHAPTER else '',
                                  publisher=publisher or '',
                                  conference=name if type_ in (xlstore.ABSTRACT, xlstore.POSTER) else '',
                                  conference_location=place or '', conference_date=date or '')
    article.issue.journal = store.get_journal_by_title(name) or xlstore.Journal(name, _abbreviation(name))
    article.issue.add_publication(xlstore.Publication('print', int(year), '', ''))
    article.add_publication(xlstore.Publication('print', int(year), '', ''))
    article._authors = people
    article._editors = []
    article.nodoi_key = _key(f, article)
    out.write('Importing %s without a DOI, as %s: %s (%s)%s\n'
              % (f, type_, article.title, ', '.join(a.surname for a in people),
                 ''.join(', %s:%s' % (s, v) for s, v, _ in parsed)))
    article.check_result = result
    stored = command.import_article(article, f, check_duplicate=False, import_published=False)
    if stored is None:
        return None
    for scheme, value, normalized in parsed:
        store.db.add_identifier(stored.id, scheme, value, normalized)
    if not doi_expected:
        store.db.set_doi_not_expected(stored.id, time.strftime('%Y-%m-%dT%H:%M:%S'))
    return stored


def _abbreviation(title):
    """
    A new container's abbreviation, made quietly: an entry without a DOI is
    not named after it, but a DOI entry in the same journal later may be
    """
    from . import abbrev as xabbrev
    own_rule = getattr(settings.settings, 'abbreviate_journal', None)
    if own_rule:
        return own_rule(title)
    taken = [j['abbreviation'] for j in settings.settings.store.db.get_all_journal()]
    return xabbrev.abbreviate(title, taken)


def _key(f, article):
    """The part of the stored name that stands for a DOI: from the PDF's SHA-256"""
    digest = file_hash(f)
    length = KEY_LENGTH
    while length < len(digest):
        article.nodoi_key = digest[:length]
        name = settings.settings.format_filename(xlstore.FilenameView(article))
        taken = settings.settings.store.db._select('SELECT id FROM article WHERE filename LIKE ?',
                                                   ['id'], (name + '.%',))
        if not taken:
            return digest[:length]
        length += 4
    return digest


def _tag_existing(existing, f):
    from . import command
    store = settings.settings.store
    # As an import would, the published paper of a preprint or manuscript
    # gets the same tags
    paper = store.get_article_by_doi(existing.version_of) if existing.version_of else None
    for name in command.import_tags:
        store.tag_article(existing, xlstore.Tag(name))
        if paper is not None:
            store.tag_article(paper, xlstore.Tag(name))
    tagged = ', tagged %s' % ', '.join(command.import_tags) if command.import_tags else ''
    # Done: the file is in the library, with the tags asked for
    command.imported.append(existing.filename)
    _interaction().write('%s is the same file as %s, already in the library%s.\n'
                         % (f, existing.filename, tagged))


# A DOI found later
def is_nodoi(article):
    return article is not None and not article.doi and not (
        article.type == xlstore.MANUSCRIPT and article.version_of)


def set_doi(filename, doi_number):
    """
    Turns an entry without a DOI into an ordinary entry for doi_number, if
    the DOI's record matches its PDF, keeping its tags and identifiers.
    Returns the new entry, or None after saying why not.
    """
    from . import command
    from . import search as xsearch
    out = _interaction()
    store = settings.settings.store
    article = store.get_article_by_filename(filename)
    if article is None:
        out.error('Unable to find article for file %s\n' % os.path.basename(filename))
        return None
    if not is_nodoi(article):
        out.error('%s is not an entry without a DOI.\n' % article.filename)
        return None
    pdf = os.path.join(settings.settings.doc_dir, article.filename)
    record = command._checked_article(pdf, doi_number)
    if record is None:
        return None
    existing = store.get_article_by_doi(record.doi)
    if existing is not None:
        out.error('doi:%s is already in the library as %s, so %s was left as it is.\n'
                  % (record.doi, existing.filename, article.filename))
        return None
    tags = [t.name for t in article.tags]
    saved = command.import_tags
    command.import_tags = tuple(tags)
    try:
        stored = command.import_article(record, pdf, check_duplicate=False)
    finally:
        command.import_tags = saved
    if stored is None:
        return None
    store.db.move_identifiers(article.id, stored.id)
    store.db.move_check_settings(article.id, stored.id)
    with store.db.transaction():
        store.remove_article(article)
    xsearch.remove_text(article.id)
    os.remove(pdf)
    out.write('%s is now doi:%s, stored as %s\n' % (article.filename, record.doi, stored.filename))
    return stored


# The report
def entries(find=None):
    """Every entry without a DOI, as dicts; find limits them to those whose
    title, authors or identifiers contain it"""
    store = settings.settings.store
    rows = store.db._select('SELECT id, filename FROM article WHERE doi IS NULL AND version_of IS NULL '
                            'ORDER BY filename',
                            ['id', 'filename'], ())
    result = []
    for row in rows:
        article = store.get_article_by_filename(row['filename'])
        if article is None:
            continue
        pub = article.get_earliest_publication()
        entry = {
            'filename': article.filename,
            'type': article.type,
            'title': article.title,
            'authors': ['%s, %s' % (a.surname, a.given_name) if a.given_name else a.surname
                        for a in article.authors],
            'year': pub.year if pub else None,
            'in': article.issue.journal.title,
            'identifiers': identifiers(article.id),
            'version_of': article.version_of,
            'tags': sorted(t.name for t in article.tags),
            'doi_expected': not store.db.is_doi_not_expected(article.id),
        }
        if find:
            wanted = _fold(find)
            haystack = [entry['title']] + entry['authors'] + entry['identifiers']
            folded = [_fold(h) for h in haystack] + [re.sub(r'[\s_-]+', '', _fold(i)) for i in entry['identifiers']]
            if not any(wanted in h or re.sub(r'[\s_-]+', '', wanted) in h for h in folded):
                continue
        result.append(entry)
    return result


def _fold(text):
    return unidecode(text or '').lower()


def report(find=None, as_json=False, out=None):
    out = out or sys.stdout
    found = entries(find)
    if as_json:
        json.dump(found, out, ensure_ascii=False, indent=1)
        out.write('\n')
        return found
    for e in found:
        out.write('%s\n   %s, %s: %s (%s), in %s\n' % (e['filename'], e['type'], e['year'], e['title'],
                                                     '; '.join(e['authors']), e['in']))
        if e['version_of']:
            out.write('   of doi:%s\n' % e['version_of'])
        if e['identifiers']:
            out.write('   %s\n' % ', '.join(e['identifiers']))
        if e['tags']:
            out.write('   tags: %s\n' % ', '.join(e['tags']))
        if not e['doi_expected']:
            out.write('   no DOI expected\n')
    out.write('%d entries without a DOI.\n' % len(found))
    return found


def mark_doi_expected(filenames, expected=False):
    """
    Marks entries without a DOI as not expected to have one, or, with
    expected, takes the mark off.  Returns the number changed; says why for
    each file that is not such an entry.
    """
    out = _interaction()
    store = settings.settings.store
    changed = 0
    for filename in filenames:
        article = store.get_article_by_filename(os.path.basename(filename))
        if article is None:
            out.error('Unable to find article for file %s' % os.path.basename(filename))
            continue
        if article.doi:
            out.error('%s has a DOI: doi:%s' % (article.filename, article.doi))
            continue
        marked = store.db.is_doi_not_expected(article.id)
        if expected and marked:
            store.db.del_doi_not_expected(article.id)
            out.write('%s may have a DOI: xlibris nodoi --search looks for it\n' % article.filename)
            changed += 1
        elif not expected and not marked:
            store.db.set_doi_not_expected(article.id, time.strftime('%Y-%m-%dT%H:%M:%S'))
            out.write('%s is not expected to have a DOI\n' % article.filename)
            changed += 1
        else:
            out.write('%s is %s already\n' % (article.filename, 'not marked' if expected else 'marked'))
    return changed


def _candidate(found, entry):
    """A work found for an entry's title, as a dict, with the surnames it shares with the entry"""
    from . import authors as xauthors
    pub = found.get_earliest_publication()
    surnames = [a.split(',')[0] for a in entry['authors']]
    shared = [p.surname for p in found.authors if any(xauthors.same_surname(p.surname, s) for s in surnames)]
    return {'doi': found.doi, 'type': found.type, 'title': found.title,
            'authors': [p.surname for p in found.authors],
            'year': int(pub.year) if pub and str(pub.year).isdigit() else None,
            'in': found.issue.journal.title if found.issue and found.issue.journal else None,
            'similarity': round(lookup.title_similarity(found.title, entry['title']), 2),
            'shared_authors': shared}


def search(find=None, force=False, as_json=False, out=None):
    """
    Looks up a DOI for each entry without one, by its title, as find-doi
    does, leaving out those not expected to have one unless force.  Lists
    the works found, and an xlibris set-doi command for each that shares
    an author with the entry.  Returns [(entry, [candidate])] for the
    entries searched.
    """
    from . import command
    out = out or sys.stdout
    found = entries(find)
    searched = [e for e in found if force or e['doi_expected']]
    left_out = len(found) - len(searched)
    results = []
    for n, e in enumerate(searched, 1):
        sys.stderr.write('[%d/%d] %s\n' % (n, len(searched), e['filename']))
        candidates = [_candidate(a, e) for a in command.get_titled_articles(e['title'])]
        results.append((e, candidates))
        if as_json:
            continue
        out.write('%s\n   %s, %s: %s (%s)\n' % (e['filename'], e['type'], e['year'], e['title'],
                                                '; '.join(a.split(',')[0] for a in e['authors'])))
        if not candidates:
            out.write('   no work with a close title\n')
        for c in candidates:
            out.write('   doi:%s  %s (%s) %s [%s], in %s: title %.2f, %s\n'
                      % (c['doi'], ', '.join(c['authors'][:4]), c['year'], c['title'], c['type'], c['in'],
                         c['similarity'], 'authors in common: %s' % ', '.join(c['shared_authors'])
                         if c['shared_authors'] else 'no author in common'))
            if c['shared_authors']:
                out.write('      xlibris set-doi %s %s\n' % (shlex.quote(e['filename']), c['doi']))
        out.flush()
    if as_json:
        json.dump([dict(e, found=c) for e, c in results], out, ensure_ascii=False, indent=1)
        out.write('\n')
        return results
    with_works = sum(1 for _, c in results if any(x['shared_authors'] for x in c))
    out.write('Searched %d entries; %d have a work found with an author in common.  Run set-doi only for '
              'the document itself: a paper published from a poster, abstract or thesis is another '
              'work, to import on its own.\n' % (len(results), with_works))
    if left_out:
        out.write('Left out %d entries not expected to have a DOI (--force searches them too).\n' % left_out)
    return results


def find_doi(title, as_json=False, out=None):
    """
    Looks a title up in CrossRef, then OpenAlex, then DataCite, and lists
    the works found with close titles.  Returns them.
    """
    from . import command
    out = out or sys.stdout
    found = command.get_titled_articles(title)
    rows = []
    for a in found:
        pub = a.get_earliest_publication()
        rows.append({'doi': a.doi, 'type': a.type, 'title': a.title,
                     'authors': [p.surname for p in a.authors],
                     'year': int(pub.year) if pub and str(pub.year).isdigit() else None,
                     'in': a.issue.journal.title if a.issue and a.issue.journal else None,
                     'similarity': round(lookup.title_similarity(a.title, title), 2)})
    if as_json:
        json.dump(rows, out, ensure_ascii=False, indent=1)
        out.write('\n')
    else:
        for r in rows:
            out.write('doi:%s  %s, %s (%s), %s [%s]\n' % (r['doi'], ', '.join(r['authors'][:3]), r['year'],
                                                          r['title'], r['in'], r['type']))
        out.write('%d works found with a title close to this one.\n' % len(rows))
    return rows
