"""
OpenAlex, an open index of scholarly works: https://docs.openalex.org
xlibris asks it for works by title when CrossRef finds none, and for the
published paper of a preprint whose record doesn't name one: OpenAlex
merges a preprint into the paper it became.  It also gives the ORCIDs of
a paper's authors, as it has linked them (orcids_for).
"""
import json
import urllib.parse

from . import LOG
from . import authors as xauthors
from . import client

WORKS_URL = 'https://api.openalex.org/works'
SEARCH_ROWS = 5
# DOIs in one request for works, OpenAlex's most
BATCH = 50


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


def fetch_works(dois):
    """OpenAlex's JSON for up to BATCH works by DOI, in one request; None if it fails"""
    query = urllib.parse.urlencode({'filter': 'doi:' + '|'.join(dois), 'per-page': str(BATCH)})
    try:
        return client.get('%s?%s' % (WORKS_URL, query))
    except client.ServiceError as e:
        LOG.warning('OpenAlex: %s', e)
        return None


def works_for(dois):
    """{doi, lower case: the work's JSON record} for the DOIs OpenAlex knows, BATCH at a request"""
    found = {}
    dois = list(dois)
    for start in range(0, len(dois), BATCH):
        text = fetch_works(dois[start:start + BATCH])
        results = []
        if text:
            try:
                results = json.loads(text).get('results') or []
            except ValueError:
                pass
        for work in results:
            doi = (work.get('doi') or '').lower()
            for prefix in ('https://doi.org/', 'http://doi.org/', 'doi:'):
                if doi.startswith(prefix):
                    doi = doi[len(prefix):]
            if doi:
                found[doi] = work
    return found


def orcids_from(authors, work):
    """
    Gives the authors who have no ORCID the ones OpenAlex has in its work, a
    parsed record, matched in order and by surname: an OpenAlex author whose
    name doesn't show the surname is left out.  Returns how many were given.
    """
    given = 0
    for author, authorship in zip(authors, (work or {}).get('authorships') or []):
        if getattr(author, 'orcid', None):
            continue
        orcid = xauthors.normalize_orcid((authorship.get('author') or {}).get('orcid'))
        names = ' '.join(n for n in (authorship.get('raw_author_name'),
                                      (authorship.get('author') or {}).get('display_name')) if n)
        surname = ''.join(xauthors.fold(author.surname).split())
        if orcid and surname and surname in ''.join(xauthors.fold(names).split()):
            author.orcid, author.orcid_source = orcid, 'openalex'
            given += 1
    return given


def orcids_for(article, text=None):
    """
    Gives the article's authors who have no ORCID the ones OpenAlex has for
    its work, matched in order and by surname: an OpenAlex author whose name
    doesn't show the surname is left out.  text: the work's JSON, else it is
    fetched.  Returns how many were given.
    """
    if text is None:
        if not article.doi:
            return 0
        text = fetch_work(article.doi)
    if not text:
        return 0
    try:
        authorships = json.loads(text).get('authorships') or []
    except ValueError:
        return 0
    return orcids_from(article.authors, {'authorships': authorships})
