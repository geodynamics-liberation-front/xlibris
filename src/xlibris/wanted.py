"""
The papers the library holds only as a placeholder, to download.

`xlibris want DOI` puts a paper on the list: its record, with a placeholder
PDF, and the links it may be downloaded from (a free copy first, say) and
a note on why it is wanted.  Each is listed with its title, year, links
and doi.org link, and the version its placeholder shows, if any.  With
open_access, Unpaywall is asked for a legal copy of each (one request a
paper, and only with the user_email setting).

A PDF downloaded for one is imported as any other: `xlibris import FILE`
finds its DOI and puts it in place of the placeholder, and its links are
dropped.  `xlibris fetch` goes through the list, opening the link chosen
in the browser and importing the PDF that arrives.
"""
import json
import os
import re
import sys
import time

from . import placeholder as xplaceholder
from . import settings
from . import xlibris_store as xlstore


def find(taken_off=False):
    """
    The entries with a DOI whose stored PDF is a placeholder, by stored
    name: those on the list of papers to download, or with taken_off those
    taken off it (xlibris unwant)
    """
    store = settings.settings.store
    doc_dir = settings.settings.doc_dir
    off = store.db.get_not_wanted_ids()
    return sorted((a for a in store.get_all_article()
                   if a.doi and a.filename and (a.id in off) == taken_off
                   and os.path.isfile(os.path.join(doc_dir, a.filename))
                   and xplaceholder.is_placeholder(a)),
                  key=lambda a: a.filename)


def still_wanted(article):
    """Whether a paper is on the list still: not imported, nor taken off it, since it was found"""
    store = settings.settings.store
    now = store.get_article_by_doi(article.doi)
    return now is not None and not store.db.is_not_wanted(now.id) and xplaceholder.is_placeholder(now)


def _year(article):
    try:
        return article.get_earliest_publication().year
    except Exception:
        return None


def doi_url(doi):
    return 'https://doi.org/' + doi


def links(article):
    """The links to download a wanted paper from: those given, then its doi.org link"""
    found = settings.settings.store.db.get_wanted_urls(article.id) if article.id else []
    url = doi_url(article.doi)
    return found + ([url] if url not in found else [])


def describe(article, open_access_url=None):
    shown, _ = xplaceholder.version_to_show(article)
    db = settings.settings.store.db
    entry = {'filename': article.filename, 'doi': article.doi, 'title': article.title,
             'year': _year(article), 'url': doi_url(article.doi),
             'links': links(article), 'note': db.get_wanted_note(article.id),
             'tags': sorted(t.name for t in article.tags),
             'shows': shown.filename if shown else None,
             'shows_kind': xplaceholder.KIND.get(shown.type, shown.type) if shown else None}
    if open_access_url is not None:
        entry['open_access'] = open_access_url or None
    return entry


def open_access_url(doi):
    """Unpaywall's best open-access PDF of a DOI, or ''"""
    from . import unpaywall
    urls = unpaywall.pdf_urls(doi)
    return urls[0] if urls else ''


def citation(article):
    """'Surname, Surname & Surname (2017), Title, Journal 269, 112-130', as a reader writes one"""
    names = [a.surname for a in article.authors]
    if len(names) > 3:
        who = '%s et al.' % names[0]
    elif len(names) > 1:
        who = '%s & %s' % (', '.join(names[:-1]), names[-1])
    else:
        who = names[0] if names else 'Anonymous'
    year = _year(article)
    issue = article.issue
    journal = issue.journal.title if issue and issue.journal else ''
    where = ' '.join(p for p in (journal, issue.volume if issue else '') if p)
    if article.first_page not in (None, ''):
        where += ', %s' % article.first_page
        if article.last_page not in (None, '') and article.last_page != article.first_page:
            where += '-%s' % article.last_page
    return '%s (%s), %s%s' % (who, year or 'n.d.', article.title, ', ' + where if where else '')


def _md(text):
    """Text that markdown shows as it is"""
    return re.sub(r'([\\`*_\[\]<>|])', r'\\\1', text or '')


def export(out, fmt='markdown', tags=()):
    """
    Writes the list to share or keep, as markdown, a checklist, or plain
    text: each paper's citation, note, tags and links.  tags limits it to
    papers with any of them.  Returns how many there are.
    """
    entries = _chosen(find(), (), tags)
    shown = [(a, describe(a)) for a in entries]
    title = 'Papers to download (%d)%s' % (len(shown), ', tagged %s' % ', '.join(tags) if tags else '')
    if fmt == 'markdown':
        out.write('# %s\n\n' % title)
        for article, e in shown:
            out.write('- [ ] %s\n' % _md(citation(article)))
            if e['note']:
                out.write('  %s\n' % _md(e['note']))
            if e['shows']:
                out.write('  (the library holds its %s)\n' % e['shows_kind'])
            if e['tags']:
                out.write('  Tags: %s\n' % ', '.join('`%s`' % t for t in e['tags']))
            for url in e['links']:
                out.write('  - <%s>\n' % url)
    else:
        out.write('%s\n\n' % title)
        for n, (article, e) in enumerate(shown, 1):
            out.write('%d. %s\n' % (n, citation(article)))
            if e['note']:
                out.write('   %s\n' % e['note'])
            if e['shows']:
                out.write('   (the library holds its %s)\n' % e['shows_kind'])
            if e['tags']:
                out.write('   Tags: %s\n' % ', '.join(e['tags']))
            for url in e['links']:
                out.write('   %s\n' % url)
            out.write('\n')
    return len(shown)


def report(out, open_access=False, as_json=False, oa_lookup=open_access_url):
    """Writes the list; returns how many there are"""
    from . import client
    found = find()
    if open_access and not client.user_email:
        out.write('Unpaywall is only asked with the user_email setting, so open access is not looked up.\n')
        open_access = False
    entries = [describe(a, oa_lookup(a.doi) if open_access else None) for a in found]
    if as_json:
        json.dump(entries, out, ensure_ascii=False, indent=1)
        out.write('\n')
        return len(entries)
    off = len(settings.settings.store.db.get_not_wanted_ids())
    taken_off = ('%d more taken off the list (xlibris want DOI puts one back).\n' % off) if off else ''
    if not entries:
        out.write('No placeholders: the library has a PDF of every paper with a DOI.\n' if not off else
                  'No papers to download.  ' + taken_off)
        return 0
    out.write('Papers held only as a placeholder (%d).  xlibris fetch opens their links one by one; '
              'or download one, then xlibris import FILE puts it in place of the placeholder:\n' % len(entries))
    for e in entries:
        out.write('  %s\n    %s%s\n' % (e['filename'], e['title'], ' (%s)' % e['year'] if e['year'] else ''))
        if e['note']:
            out.write('    %s\n' % e['note'])
        for url in e['links']:
            out.write('    %s\n' % url)
        if e['shows']:
            out.write('    shows its %s %s\n' % (e['shows_kind'], e['shows']))
        if open_access:
            out.write('    %s\n' % ('open access: %s' % e['open_access'] if e['open_access']
                                    else 'no open-access copy known to Unpaywall'))
    out.write(taken_off)
    return len(entries)


class WantError(ValueError):
    """Details that can't be used, before anything is looked up"""


DOI_PATTERN = re.compile(r'10\.\d{4,9}/\S+')


def parse_doi(text):
    """The DOI in a DOI, doi:DOI or doi.org link"""
    found = DOI_PATTERN.search(text or '')
    if not found:
        raise WantError('%r is not a DOI' % text)
    return found.group(0).rstrip('.,;')


def want(doi_text, urls=(), note=None, out=None):
    """
    Puts a paper on the list of those to download: imported with a
    placeholder PDF if the library doesn't have it, tagged with the import
    tags, with urls to download it from and a note.  A paper the library
    holds a PDF of is only tagged.  Returns the entry, or None when its
    DOI's record could not be read.
    """
    from . import command, registry
    out = out or command._interaction
    doi = parse_doi(doi_text)
    for url in urls:
        if not re.match(r'https?://', url):
            raise WantError('a link starts with http:// or https://, not %r' % url)
    store = settings.settings.store
    article = store.get_article_by_doi(doi)
    if article is None:
        record = registry.get_article_from_doi(doi)
        if record is None:
            out.error('Unable to get metadata for DOI: %s' % doi)
            return None
        pdf = xplaceholder.make(record)
        try:
            article = command.import_article(record, pdf, import_published=False)
        finally:
            if os.path.exists(pdf):
                os.unlink(pdf)
        if article is None:
            return None
    else:
        for name in command.import_tags:
            store.tag_article(article, xlstore.Tag(name))
        if not xplaceholder.is_placeholder(article):
            out.write('%s is in the library already, with its PDF: %s%s\n'
                      % (doi, article.filename, ', tagged %s' % ', '.join(command.import_tags)
                         if command.import_tags else ''))
            return article
    store.db.del_not_wanted(article.id)
    for url in urls:
        store.db.add_wanted_url(article.id, url)
    if note is not None:
        store.db.set_wanted_note(article.id, note.strip())
    out.write('Wanted: %s, %s\n' % (article.filename, ', '.join(links(article))))
    return article


def unwant(names, out=None):
    """
    Takes papers, by stored name or DOI, off the list of those to download,
    keeping their entries and placeholders.  Returns how many were taken off.
    """
    from . import command
    out = out or command._interaction
    store = settings.settings.store
    changed = 0
    for name in names:
        article = store.get_article_by_filename(os.path.basename(name))
        if article is None and DOI_PATTERN.search(name):
            article = store.get_article_by_doi(parse_doi(name))
        if article is None:
            out.error('Unable to find article for %s' % name)
        elif not xplaceholder.is_placeholder(article):
            out.error('%s is held with its PDF, so it is not on the list' % article.filename)
        elif store.db.is_not_wanted(article.id):
            out.write('%s is off the list already\n' % article.filename)
        else:
            store.db.set_not_wanted(article.id, time.strftime('%Y-%m-%dT%H:%M:%S'))
            out.write('%s is off the list; its entry and placeholder are kept (xlibris want %s puts it back)\n'
                      % (article.filename, article.doi))
            changed += 1
    return changed


def _chosen(entries, names, tags):
    if names:
        keys = {os.path.basename(n).lower() for n in names}
        keys |= {parse_doi(n).lower() for n in names if DOI_PATTERN.search(n)}
        entries = [a for a in entries if a.filename.lower() in keys or a.doi.lower() in keys]
    if tags:
        entries = [a for a in entries if {t.name for t in a.tags} & set(tags)]
    return entries


# The most links fetch shows at once, each opened by one key, 1 to 9
PAGE = 9


def fetch(names=(), tags=(), move=False, terminal=None, out=None):
    """
    Goes through the wanted papers, or those named or tagged: shows each
    one's links, numbered; opens the one chosen in the browser and imports
    the PDF that arrives in the downloads folder in place of the
    placeholder (removing the download, with move).  Returns ([imported],
    [passed over]), by stored name.
    """
    from . import command
    terminal = terminal or command._interaction
    out = out or sys.stdout
    entries = _chosen(find(), names, tags)
    if not entries:
        out.write('No wanted papers%s.\n' % (' of those named or tagged' if names or tags else ''))
        return [], []
    got, passed = [], []
    for n, article in enumerate(entries, 1):
        # Imported meanwhile, as by xlibris watch, or taken off the list
        if not still_wanted(article):
            out.write('\n[%d/%d] %s is no longer on the list.\n' % (n, len(entries), article.filename))
            continue
        options = links(article)
        pages = (len(options) + PAGE - 1) // PAGE
        page = 0
        note = settings.settings.store.db.get_wanted_note(article.id)
        done = False
        while not done:
            shown = options[page * PAGE:(page + 1) * PAGE]
            out.write('\n[%d/%d] %s\n    %s%s\n' % (n, len(entries), article.filename, article.title,
                                                   ' (%s)' % _year(article) if _year(article) else ''))
            if note:
                out.write('    %s\n' % note)
            for i, url in enumerate(shown, 1):
                out.write('  %d) %s\n' % (i, url))
            if pages > 1:
                out.write('  links %d-%d of %d: Up and Down arrows show the others\n'
                          % (page * PAGE + 1, page * PAGE + len(shown), len(options)))
            out.flush()
            key = terminal.read_key('Press a number to open it in your browser, Enter for the next paper, '
                                    'x to take it off the list, q to stop: ')
            if key == 'q':
                passed.extend(a.filename for a in entries[n - 1:] if still_wanted(a))
                return _summary(out, got, passed)
            if key == 'x':
                unwant([article.filename], out=_Writer(out))
                break
            if key == 'enter':
                passed.append(article.filename)
                break
            if key in ('up', 'down'):
                page = (page + (1 if key == 'down' else -1)) % pages
                continue
            if not key.isdigit() or not 1 <= int(key) <= len(shown):
                out.write('Press a number from 1 to %d.\n' % len(shown))
                continue
            pdf = terminal.download_in_browser(shown[int(key) - 1])
            if pdf is None:
                continue
            before = len(command.imported)
            command.import_file(pdf, article.doi)
            if len(command.imported) > before:
                if move and os.path.exists(pdf):
                    os.remove(pdf)
                got.append(article.filename)
                done = True
            else:
                out.write('%s was not imported for it; choose a link again, or Enter for the next paper.\n'
                          % os.path.basename(pdf))
    return _summary(out, got, passed)


class _Writer(object):
    """An interaction's write and error, to out"""
    def __init__(self, out):
        self.out = out

    def write(self, s):
        self.out.write(s)

    def error(self, s):
        self.out.write(s + '\n')


def _summary(out, got, passed):
    out.write('\nImported %d.%s\n' % (len(got), '  Still wanted: %d (xlibris wanted lists them).' % len(passed)
                                       if passed else ''))
    return got, passed
