"""
The papers the library holds only as a placeholder, to download.

Each is listed with its title, year and doi.org link, and the version its
placeholder shows, if any.  With open_access, Unpaywall is asked for a
legal copy of each (one request a paper, and only with the user_email
setting).  A PDF downloaded for one is imported as any other:
`xlibris import FILE` finds its DOI and puts it in place of the
placeholder.
"""
import json
import os

from . import placeholder as xplaceholder
from . import settings


def find():
    """The entries with a DOI whose stored PDF is a placeholder, by stored name"""
    store = settings.settings.store
    doc_dir = settings.settings.doc_dir
    return sorted((a for a in store.get_all_article()
                   if a.doi and a.filename and os.path.isfile(os.path.join(doc_dir, a.filename))
                   and xplaceholder.is_placeholder(a)),
                  key=lambda a: a.filename)


def _year(article):
    try:
        return article.get_earliest_publication().year
    except Exception:
        return None


def describe(article, open_access_url=None):
    shown, _ = xplaceholder.version_to_show(article)
    entry = {'filename': article.filename, 'doi': article.doi, 'title': article.title,
             'year': _year(article), 'url': 'https://doi.org/' + article.doi,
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
    if not entries:
        out.write('No placeholders: the library has a PDF of every paper with a DOI.\n')
        return 0
    out.write('Papers held only as a placeholder (%d).  Download one, then xlibris import FILE puts it '
              'in place of the placeholder:\n' % len(entries))
    for e in entries:
        out.write('  %s\n    %s%s\n    %s\n' % (e['filename'], e['title'],
                                              ' (%s)' % e['year'] if e['year'] else '', e['url']))
        if e['shows']:
            out.write('    shows its %s %s\n' % (e['shows_kind'], e['shows']))
        if open_access:
            out.write('    %s\n' % ('open access: %s' % e['open_access'] if e['open_access']
                                    else 'no open-access copy known to Unpaywall'))
    return len(entries)
