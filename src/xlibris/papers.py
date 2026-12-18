"""
Finding the paper a command is given, from whatever identifier is at hand.

Every command that takes a paper accepts:

- its stored name, such as Abers,etal-NatGeo-2017-10.1038\\ngeo2922.pdf;
- a path to its file, in the library or any of the mount's views
  (all/, tag/, author/, venue/, publication_year/);
- a DOI: 10.1038/ngeo2922, doi:10.1038/ngeo2922, or a doi.org link, in
  any case, or with '\\' for '/' as in stored names;
- an arXiv identifier: 2101.00001, arXiv:2101.00001v2, hep-th/9901001,
  or an arxiv.org link;
- an identifier recorded with import --id, such as a report number.

A DOI finds the paper with that DOI and the versions filed under it (a
preprint, an author's manuscript, a supplement).  When an identifier finds
more than one, they are listed and, at a terminal, the user is asked
which; otherwise the command is told to use a stored name.
"""
import json
import os
import re
import sys
import urllib.parse

from . import settings
from . import placeholder as xplaceholder
from .registry import ARXIV_PREFIX

ACCEPTED = ('a stored name, a path to the file (also in the mount\'s views), a DOI (10.1038/ngeo2922, '
            'doi:10.1038/ngeo2922 or https://doi.org/10.1038/ngeo2922), or an arXiv identifier '
            '(2101.00001 or arXiv:2101.00001)')

_DOI = re.compile(r'^(?:doi:\s*|(?:https?://)?(?:dx\.)?doi\.org/)?(10\.\d{4,9}/\S+)$', re.I)
_ARXIV_ID = r'(\d{4}\.\d{4,5}|[a-z][a-z-]*(?:\.[a-z]{2})?/\d{7})(?:v\d+)?'
_ARXIV = re.compile(r'^(?:arxiv:\s*|(?:https?://)?(?:www\.|export\.)?arxiv\.org/(?:abs|pdf)/)?'
                    + _ARXIV_ID + r'(?:\.pdf)?/?$', re.I)
# Kinds of entry, as the user would name them
KIND = {'manuscript': "author's manuscript", 'preprint': 'preprint', 'supplement': 'supplement'}


# Exit statuses of commands that take papers
NOT_FOUND = 1
SEVERAL = 3
# show: a DOI found only a version filed under it, not the paper
VERSION_ONLY = 4


class NotResolved(LookupError):
    """
    An identifier that names no single entry.  kind is 'not_found' (nothing
    in the library, or a path outside it) or 'ambiguous' (several entries,
    and none chosen); candidates are the entries, for 'ambiguous'.
    """
    def __init__(self, message, query, kind, candidates=()):
        super().__init__(message)
        self.query = query
        self.kind = kind
        self.candidates = list(candidates)

    def status(self):
        return SEVERAL if self.kind == 'ambiguous' else NOT_FOUND

    def as_json(self):
        found = {'query': self.query, 'error': self.kind, 'message': str(self)}
        if self.kind == 'ambiguous':
            found['candidates'] = [{'filename': a.filename, 'type': a.type, 'doi': a.doi or a.version_of,
                                    'held': held(a)} for a in self.candidates]
        else:
            # A paper on the list of papers to download is an entry, and is found
            found['wanted'] = False
        return found


def doi_in(text):
    """The DOI an identifier gives, DOI or arXiv, or None"""
    text = urllib.parse.unquote(text.strip())
    found = _DOI.match(text) or _DOI.match(text.replace('\\', '/'))
    if found:
        return found.group(1).rstrip('.,;')
    found = _ARXIV.match(text)
    if found:
        number = found.group(1)
        # Old identifiers keep their archive's case: math.AG/0501001
        archive, slash, n = number.partition('/')
        if slash and '.' in archive:
            head, _, sub = archive.partition('.')
            number = '%s.%s/%s' % (head.lower(), sub.upper(), n)
        elif slash:
            number = '%s/%s' % (archive.lower(), n)
        return ARXIV_PREFIX + number
    return None


def _normalized(text):
    return re.sub(r'[^A-Z0-9]', '', text.upper())


def library_folders():
    """The folders a path to a library file is in: the stored PDFs', the library's, and the mount's"""
    from . import command
    s = settings.settings
    found = [getattr(s, k, None) for k in ('doc_dir', 'xlibris_dir', 'mountpoint_dir')]
    try:
        found.append(command.mounted_at())
    except Exception:
        pass
    return [os.path.abspath(os.path.expanduser(f)) for f in found if f]


def in_library(path):
    """Whether a path is inside the library's folder or its mount"""
    path = os.path.abspath(os.path.expanduser(path))
    return any(path == f or path.startswith(f.rstrip(os.sep) + os.sep) for f in library_folders())


def _by_name(store, name):
    """The entry stored under a name, with or without its .pdf"""
    for n in (name, name + '.pdf') if not name.lower().endswith('.pdf') else (name,):
        article = store.get_article_by_filename(n)
        if article is not None:
            return article
    return None


def _by_doi(store, doi):
    """(the entries whose own DOI it is, the versions filed under it)"""
    def entries(sql):
        rows = store.db._select(sql, ['filename'], (doi,))
        return [store.get_article_by_filename(r['filename']) for r in rows if r['filename']]
    owners = entries('SELECT filename FROM article WHERE lower(doi)=lower(?) ORDER BY filename')
    versions = entries('SELECT filename FROM article WHERE lower(version_of)=lower(?) ORDER BY filename')
    return owners, versions


def matches(text, store=None):
    """
    The entries an identifier finds, the one it names first: a list of one
    when it names one, as a DOI does the entry whose own DOI it is.
    Raises NotResolved for a path outside the library.
    """
    store = store or settings.settings.store
    text = text.strip()
    folder, name = os.path.split(text)
    if name and not folder:
        article = _by_name(store, name)
        if article is not None:
            return [article]
    doi = doi_in(text)
    if doi:
        owners, versions = _by_doi(store, doi)
        if len(owners) == 1:
            return owners
        if owners or versions:
            return owners + versions
    if name and folder:
        if in_library(text):
            article = _by_name(store, name)
            if article is not None:
                return [article]
        elif not doi:
            raise NotResolved("%s is not in the library's folder or its mount, so it isn't taken for the "
                              "library's %s: a file elsewhere may share a stored name and be another paper."
                              % (text, name), text, 'not_found')
    key = _normalized(text)
    if key:
        rows = store.db._select('SELECT a.filename FROM identifier i JOIN article a ON a.id=i.article_id '
                                'WHERE i.normalized=? ORDER BY a.filename', ['filename'], (key,))
        return [store.get_article_by_filename(r['filename']) for r in rows if r['filename']]
    return []


def versions_left(text, article, store=None):
    """The versions filed under the DOI an identifier gives, when it named the entry that owns it"""
    doi = doi_in(text)
    if not doi or not article.doi or article.doi.lower() != doi.lower():
        return []
    return _by_doi(store or settings.settings.store, doi)[1]


def held(article):
    """'pdf', or 'placeholder' for a paper whose PDF the library doesn't have"""
    return 'placeholder' if article.doi and xplaceholder.is_placeholder(article) else 'pdf'


def kind(article):
    """What an entry is, in words: 'published paper', 'preprint', 'placeholder for ...'"""
    if article.version_of:
        return '%s of doi:%s' % (KIND.get(article.type, article.type), article.version_of)
    if held(article) == 'placeholder':
        return 'placeholder (the PDF is not held)'
    if article.doi:
        return 'published paper'
    return '%s without a DOI' % article.type


def _ask(text, found, interaction):
    interaction.write("'%s' finds %d entries:\n" % (text, len(found)))
    for i, a in enumerate(found, 1):
        interaction.write('  %d) %s  (%s)\n' % (i, a.filename, kind(a)))
    while True:
        answer = interaction.read('Which? Give a number, or Enter for none: ').strip()
        if not answer:
            return None
        if answer.isdigit() and 1 <= int(answer) <= len(found):
            return found[int(answer) - 1]


def _at_terminal():
    try:
        return sys.stdin.isatty()
    except (AttributeError, ValueError):
        return False


def not_found_message(text):
    doi = doi_in(text)
    message = "No paper in the library matches '%s'.  Give %s." % (text, ACCEPTED)
    if doi:
        message += ('  It is not on the list of papers to download either: xlibris want %s puts it there.'
                    % doi)
    return message


def resolve(text, store=None, interaction=None, ask=None):
    """
    The entry an identifier names.  Several are listed and, at a terminal
    (or with ask), the user chooses.  Raises NotResolved, with the message
    to show, when none is found or chosen.
    """
    from . import command
    interaction = interaction or command._interaction
    found = matches(text, store)
    if not found:
        raise NotResolved(not_found_message(text), text, 'not_found')
    if len(found) == 1:
        return found[0]
    if ask if ask is not None else _at_terminal():
        chosen = _ask(text, found, interaction)
        if chosen is not None:
            return chosen
        raise NotResolved("None of the entries '%s' finds was chosen." % text, text, 'ambiguous', found)
    raise NotResolved("'%s' finds %d entries; give the stored name of the one meant:\n%s"
                      % (text, len(found), '\n'.join('  %s  (%s)' % (a.filename, kind(a)) for a in found)),
                      text, 'ambiguous', found)


def resolve_all(texts, store=None, interaction=None, ask=None, err=None, changing=False):
    """
    The entries the identifiers name, in order, each once; and the exit
    status: 0 when all were found, else 1 (NOT_FOUND) if any wasn't, else
    3 (SEVERAL).  Says why for each that wasn't found.  For a command that
    changes entries (changing), says which versions a DOI left alone.
    """
    err = err or sys.stderr
    found, failures, seen = [], [], set()
    for text in texts:
        try:
            article = resolve(text, store, interaction, ask)
        except NotResolved as e:
            err.write('%s\n' % e)
            failures.append(e)
            continue
        note = version_note(text, article)
        if note:
            err.write(note + '\n')
        if changing:
            left = versions_left(text, article, store)
            if left:
                err.write('Only %s; not the %s filed under doi:%s: %s.\n'
                          % (article.filename, 'version' if len(left) == 1 else 'versions', article.doi,
                             ', '.join(a.filename for a in left)))
        if article.id not in seen:
            seen.add(article.id)
            found.append(article)
    return found, status(failures)


def status(failures, version_only=0):
    """
    The exit status for the identifiers that weren't resolved: 1 if any
    isn't in the library, else 3 if any finds several entries, else 4 if
    any DOI found only a version (version_only of them), else 0
    """
    codes = [e.status() for e in failures] + [VERSION_ONLY] * version_only
    return min(codes) if codes else 0


def match(text, article):
    """
    How an identifier found an entry: 'name' (its stored name or a path),
    'own' (its own DOI or arXiv identifier), 'version' (the DOI of the
    paper it is a version of, which the library doesn't hold), or
    'identifier' (one given to import --id)
    """
    name = os.path.basename(text.strip())
    stem = article.filename[:-4] if article.filename.lower().endswith('.pdf') else article.filename
    if name in (article.filename, stem):
        return 'name'
    doi = doi_in(text)
    if doi and article.doi and article.doi.lower() == doi.lower():
        return 'own'
    if doi and article.version_of and article.version_of.lower() == doi.lower():
        return 'version'
    return 'identifier'


def version_note(text, article):
    """A line saying the paper a DOI names is not held, only this version of it; or None"""
    if match(text, article) != 'version':
        return None
    return ('The paper doi:%s itself is not in the library; %s is its %s.'
            % (article.version_of, article.filename, KIND.get(article.type, article.type)))


# xlibris show

def record(article, store=None):
    """One entry's details, as show prints them and --json gives them"""
    from . import wanted as xwanted
    store = store or settings.settings.store
    issue = article.issue
    journal = issue.journal.title if issue and issue.journal else None
    placeholder = bool(article.doi) and xplaceholder.is_placeholder(article)
    versions = []
    if article.doi:
        rows = store.db._select('SELECT filename FROM article WHERE lower(version_of)=lower(?) ORDER BY filename',
                                ['filename'], (article.doi,))
        versions = [r['filename'] for r in rows if r['filename']]
    entry = {
        'filename': article.filename,
        'title': article.title,
        'authors': ['%s, %s' % (a.surname, a.given_name) if a.given_name else a.surname for a in article.authors],
        'year': xwanted._year(article),
        'venue': journal or None,
        'volume': (issue.volume or None) if issue else None,
        'pages': _pages(article),
        'type': article.type,
        'doi': article.doi,
        'version_of': article.version_of,
        'versions': versions,
        'identifiers': ['%s %s' % (r['scheme'], r['value']) for r in store.db._select(
            'SELECT scheme, value FROM identifier WHERE article_id=? ORDER BY scheme, value',
            ['scheme', 'value'], (article.id,))],
        'tags': sorted(t.name for t in article.tags),
        'held': 'placeholder' if placeholder else 'pdf',
    }
    if placeholder:
        entry['wanted'] = not store.db.is_not_wanted(article.id)
        entry['links'] = xwanted.links(article)
        entry['note'] = store.db.get_wanted_note(article.id)
    return entry


def _pages(article):
    first, last = article.first_page, article.last_page
    if first in (None, ''):
        return None
    return '%s-%s' % (first, last) if last not in (None, '') and last != first else str(first)


def show(texts, out=None, err=None, as_json=False, store=None, interaction=None, ask=None):
    """
    Prints the record of each paper named, in order; returns the exit
    status (see status).  With as_json, one element for each identifier,
    with its 'query': the record and how it matched ('match'), or 'error'
    and why.
    """
    out = out or sys.stdout
    err = err or sys.stderr
    elements, failures, version_only = [], [], 0
    for text in texts:
        try:
            article = resolve(text, store, interaction, ask)
        except NotResolved as e:
            failures.append(e)
            if as_json:
                elements.append(e.as_json())
            else:
                err.write('%s\n' % e)
            continue
        found = record(article, store)
        how = match(text, article)
        if how == 'version':
            version_only += 1
            if not as_json:
                err.write(version_note(text, article) + '\n')
        elements.append(dict({'query': text, 'match': how}, **found) if as_json else found)
    if as_json:
        json.dump(elements, out, ensure_ascii=False, indent=1)
        out.write('\n')
    else:
        _print(elements, out)
    return status(failures, version_only)


# What show calls an entry's venue, by its type
VENUE_LABELS = {'journal-article': 'Journal', 'manuscript': 'Journal', 'preprint': 'Server',
                'abstract': 'Meeting', 'poster': 'Meeting', 'slides': 'Meeting',
                'phd-thesis': 'University', 'masters-thesis': 'University',
                'report': 'Institution', 'manual': 'Institution', 'lecture-notes': 'Course'}


def venue_label(entry_type):
    """'Journal', 'Meeting', 'University' and so on for an entry's type, or 'Venue'"""
    return VENUE_LABELS.get(entry_type, 'Venue')


def _print(records, out):
    for n, r in enumerate(records):
        if n:
            out.write('\n')
        out.write('%s\n' % r['filename'])
        lines = [('Title', r['title']),
                 ('Authors', '; '.join(r['authors'])),
                 ('Year', r['year']),
                 (venue_label(r['type']), ', '.join(str(p) for p in (r['venue'], r['volume'], r['pages']) if p)),
                 ('Type', r['type']),
                 ('DOI', r['doi']),
                 ('Version of', 'doi:%s' % r['version_of'] if r['version_of'] else None),
                 ('Versions', ', '.join(r['versions'])),
                 ('Identifiers', ', '.join(r['identifiers'])),
                 ('Tags', ', '.join(r['tags']) or '(none)')]
        if r['held'] == 'pdf':
            lines.append(('Held', 'the PDF'))
        else:
            lines.append(('Held', 'a placeholder: %s' % ('on the list of papers to download' if r['wanted']
                                                         else 'taken off the list of papers to download')))
            lines.append(('Note', r['note']))
            lines += [('Link', u) for u in r['links']]
        for label, value in lines:
            if value not in (None, ''):
                out.write('  %-12s %s\n' % (label + ':', value))
