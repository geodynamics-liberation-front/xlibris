"""
Finding the paper a command is given, from whatever identifier is at hand.

Every command that takes a paper accepts:

- its stored name, such as Abers,etal-NatGeo-2017-10.1038\\ngeo2922.pdf;
- a path to its file, in the library or any of the mount's views
  (all/, tag/, author/, journal/, publication_year/);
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


class NotResolved(LookupError):
    """An identifier that finds no paper, or more than one when no one can be asked which"""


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


def matches(text, store=None):
    """Every entry an identifier finds, the paper itself first"""
    store = store or settings.settings.store
    text = text.strip()
    name = os.path.basename(text)
    if name:
        article = store.get_article_by_filename(name)
        if article is not None:
            return [article]
    doi = doi_in(text)
    if doi:
        rows = store.db._select('SELECT filename FROM article WHERE lower(doi)=lower(?) '
                                'OR lower(version_of)=lower(?) ORDER BY version_of IS NOT NULL, filename',
                                ['filename'], (doi, doi))
        found = [store.get_article_by_filename(r['filename']) for r in rows if r['filename']]
        if found:
            return found
    key = _normalized(text)
    if key:
        rows = store.db._select('SELECT a.filename FROM identifier i JOIN article a ON a.id=i.article_id '
                                'WHERE i.normalized=? ORDER BY a.filename', ['filename'], (key,))
        return [store.get_article_by_filename(r['filename']) for r in rows if r['filename']]
    return []


def kind(article):
    """What an entry is, in words: 'published paper', 'preprint', 'placeholder for ...'"""
    if article.version_of:
        return '%s of doi:%s' % (KIND.get(article.type, article.type), article.version_of)
    if article.doi and xplaceholder.is_placeholder(article):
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
    The entry an identifier names.  More than one is listed and, at a
    terminal (or with ask), the user chooses.  Raises NotResolved, with
    the message to show, when none is found or chosen.
    """
    from . import command
    interaction = interaction or command._interaction
    found = matches(text, store)
    if not found:
        raise NotResolved(not_found_message(text))
    if len(found) == 1:
        return found[0]
    if ask if ask is not None else _at_terminal():
        chosen = _ask(text, found, interaction)
        if chosen is not None:
            return chosen
        raise NotResolved("None of the entries '%s' finds was chosen." % text)
    raise NotResolved("'%s' finds %d entries; give the stored name of the one meant:\n%s"
                      % (text, len(found), '\n'.join('  %s  (%s)' % (a.filename, kind(a)) for a in found)))


def resolve_all(texts, store=None, interaction=None, ask=None, err=None):
    """
    The entries the identifiers name, in order, each once; and whether all
    were found.  Says why for each that wasn't.
    """
    err = err or sys.stderr
    found, ok, seen = [], True, set()
    for text in texts:
        try:
            article = resolve(text, store, interaction, ask)
        except NotResolved as e:
            err.write('%s\n' % e)
            ok = False
            continue
        if article.id not in seen:
            seen.add(article.id)
            found.append(article)
    return found, ok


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
        'journal': journal or None,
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


def show(articles, out=None, as_json=False):
    out = out or sys.stdout
    records = [record(a) for a in articles]
    if as_json:
        json.dump(records, out, ensure_ascii=False, indent=1)
        out.write('\n')
        return
    for n, r in enumerate(records):
        if n:
            out.write('\n')
        out.write('%s\n' % r['filename'])
        lines = [('Title', r['title']),
                 ('Authors', '; '.join(r['authors'])),
                 ('Year', r['year']),
                 ('Journal', ', '.join(str(p) for p in (r['journal'], r['volume'], r['pages']) if p)),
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
