"""
Finding the record for a DOI, whichever agency registered it.  CrossRef
registers most papers' DOIs and is asked first.  If it has no record,
doi.org says which agency has: DataCite's (arXiv, Zenodo) are read from
DataCite, and any other agency's (mEDRA, JaLC, ...) through doi.org in
CSL-JSON, the format citation software reads.
"""
import json
import re
import urllib.parse

from . import LOG
from . import authors as xauthors
from . import client
from . import crossref
from . import datacite
from . import xlibris_store as xlstore
from .xlibris_store import Journal, Issue, Article, Author, Publication

AGENCY_URL = 'https://doi.org/doiRA/%s'
DOI_URL = 'https://doi.org/%s'
CSL_JSON = 'application/vnd.citationstyles.csl+json'

# Prefixes registered with DataCite, so CrossRef isn't asked about them
DATACITE_PREFIXES = ('10.48550', '10.5281')

ARXIV_PREFIX = '10.48550/arXiv.'
# arXiv identifiers as printed on a paper: arXiv:2001.03852v2, and the old
# arXiv:hep-th/9901001
ARXIV_ID = re.compile(r'\barXiv:\s*((?:\d{4}\.\d{4,5})|(?:[a-z][a-z-]*(?:\.[A-Z]{2})?/\d{7}))(?:v\d+)?',
                      re.I)


def get_article_from_doi(doi_number):
    """The Article for a DOI from whichever agency has it, or None"""
    if not doi_number.split('/')[0] in DATACITE_PREFIXES:
        article = crossref.get_article_from_doi(doi_number)
        if article is not None:
            return article
    found = agency(doi_number)
    LOG.debug('doi.org says %s is registered with %s', doi_number, found)
    if found is None or found == 'crossref':
        # Unknown, or CrossRef's but of a kind xlibris doesn't read
        return None
    if found == 'datacite':
        return datacite.get_article_from_doi(doi_number)
    return csl_article(doi_number)


def fetch_agency(doi_number):
    try:
        return client.get(AGENCY_URL % urllib.parse.quote(doi_number, safe='/'))
    except client.ServiceError as e:
        LOG.warning('doi.org: %s', e)
        return None


def agency(doi_number):
    """The agency that registered a DOI, lower case, such as 'datacite'; None if unknown"""
    if doi_number.split('/')[0] in DATACITE_PREFIXES:
        return 'datacite'
    text = fetch_agency(doi_number)
    if not text:
        return None
    try:
        records = json.loads(text)
    except ValueError:
        return None
    for record in records:
        if record.get('RA'):
            return record['RA'].lower()
    return None


def fetch_csl(doi_number):
    try:
        return client.get(DOI_URL % urllib.parse.quote(doi_number, safe='/'), accept=CSL_JSON)
    except client.ServiceError as e:
        LOG.warning('doi.org: %s', e)
        return None


CSL_TYPES = {
    'article-journal': xlstore.JOURNAL_ARTICLE,
    'chapter': xlstore.BOOK_CHAPTER,
    'book': xlstore.BOOK,
    'paper-conference': xlstore.PROCEEDINGS_ARTICLE,
    'posted-content': xlstore.PREPRINT,
}


def csl_article(doi_number):
    text = fetch_csl(doi_number)
    if not text:
        return None
    return parse_csl(text, doi_number)


def parse_csl(text, doi_number=None):
    """The Article for a CSL-JSON record, or None for something that isn't a paper"""
    try:
        record = json.loads(text)
    except ValueError:
        return None
    kind = CSL_TYPES.get(record.get('type'))
    if kind is None:
        LOG.debug('CSL record of a %s, not a paper', record.get('type'))
        return None
    doi = record.get('DOI') or doi_number
    if doi_number and doi_number.lower() == (doi or '').lower():
        doi = doi_number
    container = record.get('container-title') or record.get('publisher') or ''
    if isinstance(container, list):
        container = container[0] if container else ''
    journal = Journal(container, '')
    issue = Issue(str(record.get('volume') or ''), str(record.get('issue') or ''))
    issue.journal = journal
    first, _, last = str(record.get('page') or '').partition('-')
    title = record.get('title') or ''
    if isinstance(title, list):
        title = title[0] if title else ''
    article = Article(doi, title, record.get('URL') or '', '', first or None, last or None)
    article.issue = issue
    article.type = kind
    for person in record.get('author') or []:
        if person.get('family'):
            author = Author(person.get('given') or '', person['family'])
        elif person.get('literal'):
            author = Author('', person['literal'])
        else:
            continue
        orcid = xauthors.normalize_orcid(person.get('ORCID'))
        if orcid:
            author.orcid, author.orcid_source = orcid, 'doi.org'
        article.authors.append(author)
    parts = ((record.get('issued') or {}).get('date-parts') or [[None]])[0]
    parts = [str(p) if p is not None else None for p in parts] + [None] * 3
    article.add_publication(Publication('online', parts[0], parts[1], parts[2]))
    return article


ARXIV_URL = re.compile(r'^https?://(?:www\.|export\.)?arxiv\.org/(?:abs|pdf)/'
                       r'((?:\d{4}\.\d{4,5})|(?:[a-z][a-z-]*(?:\.[A-Z]{2})?/\d{7}))(?:v\d+)?(?:\.pdf)?/?$',
                       re.I)


def arxiv_doi_from_url(url):
    """The DOI of an arXiv page or PDF's URL, or None"""
    match = ARXIV_URL.match(url or '')
    return ARXIV_PREFIX + match.group(1) if match else None


def arxiv_doi(text):
    """The DOI of the first arXiv identifier in text, or None"""
    match = ARXIV_ID.search(text or '')
    if not match:
        return None
    return ARXIV_PREFIX + match.group(1)
