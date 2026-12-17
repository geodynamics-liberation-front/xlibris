"""
Records of DOIs registered with DataCite, such as arXiv's and Zenodo's,
from DataCite's REST API: https://support.datacite.org/docs/api
"""
import json
import re
import urllib.parse

from . import LOG
from . import authors as xauthors
from . import client
from . import xlibris_store as xlstore
from .xlibris_store import Journal, Issue, Article, Author, Publication

DATACITE_URL = 'https://api.datacite.org/dois/%s'
SEARCH_URL = 'https://api.datacite.org/dois'
SEARCH_ROWS = 5

# resourceTypeGeneral values that are papers; data sets, software and the
# like are not
PAPER_TYPES = ('Text', 'JournalArticle', 'Preprint', 'Report', 'ConferencePaper',
               'BookChapter', 'Book', 'Dissertation')
PREPRINT_SERVERS = ('arxiv',)
# A record's own name for its kind (resourceType), as repositories give it:
# 'Doctoral Thesis', 'Master Thesis', 'Dissertation'
_THESIS = re.compile(r'thesis|dissertation|doctoral', re.I)
_NOT_DOCTORAL = re.compile(r'master|bachelor|diplom|licentiate', re.I)
_POSTER = re.compile(r'^poster', re.I)
_SLIDES = re.compile(r'^(presentation|slides|lecture slides)', re.I)
_MANUAL = re.compile(r'manual|user guide', re.I)


def fetch(doi_number):
    """DataCite's JSON for a DOI, or None"""
    try:
        return client.get(DATACITE_URL % urllib.parse.quote(doi_number, safe=''))
    except client.ServiceError as e:
        LOG.warning('DataCite: %s', e)
        return None


def fetch_search(title):
    # Only letters, digits and spaces: the query is Elasticsearch's syntax
    words = ' '.join(re.sub(r'[^\w\s]', ' ', title).split())
    url = '%s?%s' % (SEARCH_URL, urllib.parse.urlencode({'query': 'titles.title:(%s)' % words,
                                                          'page[size]': SEARCH_ROWS}))
    try:
        return client.get(url)
    except client.ServiceError as e:
        LOG.warning('DataCite: %s', e)
        return None


def dois_for_title(title, rows=SEARCH_ROWS):
    """The DOIs of papers DataCite finds whose titles are close to title, best first"""
    from . import lookup
    text = fetch_search(title)
    if not text:
        return []
    try:
        records = json.loads(text).get('data') or []
    except ValueError:
        return []
    dois = []
    for record in records[:rows]:
        attributes = record.get('attributes') or {}
        kind = (attributes.get('types') or {}).get('resourceTypeGeneral', '')
        titles = [t.get('title') or '' for t in attributes.get('titles') or []]
        if (attributes.get('doi') and kind in PAPER_TYPES and
                any(lookup.title_similarity(t, title) >= lookup.TITLE_SIMILARITY for t in titles)):
            dois.append(attributes['doi'])
    LOG.debug('DataCite DOIs for title %r: %s', title, dois)
    return dois


def get_article_from_doi(doi_number):
    text = fetch(doi_number)
    if not text:
        return None
    return parse(text, doi_number)


def parse(text, doi_number=None):
    """
    The Article for DataCite's JSON, or None for something that isn't a
    paper.  doi_number, the DOI as asked for, is kept as the DOI when it
    is the record's: DataCite gives DOIs in lower case.
    """
    attributes = json.loads(text).get('data', {}).get('attributes', {})
    kind = (attributes.get('types') or {}).get('resourceTypeGeneral', '')
    if kind not in PAPER_TYPES:
        LOG.debug('DataCite record of a %s, not a paper', kind)
        return None
    doi = attributes.get('doi') or doi_number
    if doi_number and doi_number.lower() == (doi or '').lower():
        doi = doi_number
    titles = attributes.get('titles') or [{}]
    container = attributes.get('container') or {}
    publisher = attributes.get('publisher') or ''
    if isinstance(publisher, dict):
        publisher = publisher.get('name', '')
    journal = Journal(container.get('title') or publisher or 'DataCite', '')
    issue = Issue(container.get('volume') or '', container.get('issue') or '')
    issue.journal = journal
    article = Article(doi, titles[0].get('title', ''), attributes.get('url') or '', '',
                      container.get('firstPage'), container.get('lastPage'))
    article.issue = issue
    for creator in attributes.get('creators') or []:
        article.authors.append(person(creator))
    year, month, day = date_of(attributes)
    article.add_publication(Publication('online', year, month, day))
    resource = (attributes.get('types') or {}).get('resourceType') or ''
    if kind == 'Preprint' or publisher.lower() in PREPRINT_SERVERS:
        article.type = xlstore.PREPRINT
        article.version_of = published_version(attributes, doi)
    elif kind == 'Dissertation' or _THESIS.search(resource):
        # The university, its publisher, stands as the journal: BibTeX's school
        article.type = xlstore.MASTERS_THESIS if _NOT_DOCTORAL.search(resource) else xlstore.PHD_THESIS
    elif kind == 'Report' or resource.lower().startswith('report'):
        article.type = xlstore.REPORT
    elif _POSTER.search(resource):
        # Zenodo's and figshare's posters: Text, with a resourceType of Poster
        article.type = xlstore.POSTER
    elif _SLIDES.search(resource):
        article.type = xlstore.SLIDES
    elif _MANUAL.search(resource):
        article.type = xlstore.MANUAL
    return article


def person(creator):
    """An Author from a DataCite creator, who may give only a full name"""
    person = _person(creator)
    for identifier in creator.get('nameIdentifiers') or []:
        if (identifier.get('nameIdentifierScheme') or '').upper() == 'ORCID':
            orcid = xauthors.normalize_orcid(identifier.get('nameIdentifier'))
            if orcid:
                person.orcid, person.orcid_source = orcid, 'datacite'
                break
    return person


def _person(creator):
    family = creator.get('familyName')
    if family:
        return Author(creator.get('givenName') or '', family)
    name = (creator.get('name') or '').strip()
    if ',' in name:
        family, _, given = name.partition(',')
        return Author(given.strip(), family.strip())
    if creator.get('nameType') == 'Organizational' or ' ' not in name:
        return Author('', name)
    given, _, family = name.rpartition(' ')
    return Author(given, family)


def date_of(attributes):
    """(year, month, day) the work appeared: first submitted, or issued"""
    dates = attributes.get('dates') or []
    for wanted in ('Submitted', 'Issued', 'Available'):
        found = sorted(d.get('date', '') for d in dates if d.get('dateType') == wanted and d.get('date'))
        if found:
            parts = found[0][:10].split('-')
            parts += [None] * (3 - len(parts))
            return tuple(parts[:3])
    return (str(attributes.get('publicationYear') or ''), None, None)


def published_version(attributes, doi):
    """
    The DOI of the paper a preprint became.  A version of the record under
    the same prefix, such as Zenodo's concept DOI, is not a paper.
    """
    prefix = doi.split('/')[0].lower()
    for related in attributes.get('relatedIdentifiers') or []:
        if (related.get('relationType') == 'IsVersionOf' and
                related.get('relatedIdentifierType') == 'DOI'):
            other = related.get('relatedIdentifier', '')
            if other and other.split('/')[0].lower() != prefix:
                return other
    return None
