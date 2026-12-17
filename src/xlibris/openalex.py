"""
OpenAlex, an open index of scholarly works: https://docs.openalex.org
xlibris asks it for works by title when CrossRef finds none, and for the
published paper of a preprint whose record doesn't name one: OpenAlex
merges a preprint into the paper it became.
"""
import json
import urllib.parse

from . import LOG
from . import client

WORKS_URL = 'https://api.openalex.org/works'
SEARCH_ROWS = 5


def _strip_doi(url):
    """10.1/x from https://doi.org/10.1/x"""
    if not url:
        return None
    for prefix in ('https://doi.org/', 'http://doi.org/', 'doi:'):
        if url.lower().startswith(prefix):
            return url[len(prefix):]
    return url


def fetch_search(title):
    url = '%s?%s' % (WORKS_URL, urllib.parse.urlencode({'search': title, 'per_page': SEARCH_ROWS}))
    try:
        return client.get(url)
    except client.ServiceError as e:
        LOG.warning('OpenAlex: %s', e)
        return None


def fetch_work(doi):
    try:
        return client.get('%s/doi:%s' % (WORKS_URL, urllib.parse.quote(doi, safe='/')))
    except client.ServiceError as e:
        LOG.warning('OpenAlex: %s', e)
        return None


def dois_for_title(title, rows=SEARCH_ROWS):
    """The DOIs of works OpenAlex finds whose titles are close to title, best first"""
    from . import lookup
    text = fetch_search(title)
    if not text:
        return []
    try:
        results = json.loads(text).get('results') or []
    except ValueError:
        return []
    dois = []
    for work in results[:rows]:
        doi = _strip_doi(work.get('doi'))
        if doi and lookup.title_similarity(work.get('display_name') or '', title) >= lookup.TITLE_SIMILARITY:
            dois.append(doi)
    LOG.debug('OpenAlex DOIs for title %r: %s', title, dois)
    return dois


def published_doi(preprint):
    """
    The DOI of the paper a preprint became, if OpenAlex has merged them:
    asked about the preprint's DOI, it answers with the paper.  The paper's
    title must be close to the preprint's.
    """
    from . import lookup
    text = fetch_work(preprint.doi)
    if not text:
        return None
    try:
        work = json.loads(text)
    except ValueError:
        return None
    doi = _strip_doi(work.get('doi'))
    if not doi or doi.lower() == preprint.doi.lower() or work.get('type') == 'preprint':
        return None
    if lookup.title_similarity(work.get('display_name') or '', preprint.title) < lookup.TITLE_SIMILARITY:
        LOG.debug('OpenAlex merged %s into %s, whose title differs', preprint.doi, doi)
        return None
    return doi
