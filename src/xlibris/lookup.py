"""
Finding DOIs from other things that identify an article: an Elsevier PII
or a title.  Both are answered by CrossRef.
"""
import difflib
import re

from unidecode import unidecode

from . import LOG
from . import crossref
from . import pii as xpii

# How many works a title search offers to choose from
TITLE_MATCHES = 5
# Fewer words than this is not taken for a title: a stray 'y' at a prompt
# should not start a search
TITLE_MIN_WORDS = 3


def dois_for_pii(pii):
    """
    The DOIs for a PII: those CrossRef records it for, or else the DOI an
    older Elsevier article would have, if CrossRef knows it.
    """
    pii = xpii.normalize(pii)
    if pii is None:
        return []
    dois = crossref.dois_for_alternative_id(pii)
    if len(dois) == 0:
        derived = xpii.elsevier_doi(pii)
        if crossref.get_doi_xml(derived) is not None:
            dois = [derived]
    LOG.debug('DOIs for PII %s: %s', pii, dois)
    return dois


def is_title(text):
    return len(text.split()) >= TITLE_MIN_WORDS


def dois_for_title(title, rows=TITLE_MATCHES):
    """The DOIs of the works CrossRef finds best matching a title, best first"""
    dois = crossref.dois_for_bibliographic(title, rows)
    LOG.debug('DOIs for title %r: %s', title, dois)
    return dois


def title_searches():
    """
    The services searched for a title, in the order they are asked: each
    only if those before found no work with a close title.  OpenAlex and
    DataCite give titles with their results, so they return only close
    ones; CrossRef's are checked once their records are read.
    """
    from . import datacite, openalex
    return [('CrossRef', dois_for_title),
            ('OpenAlex', openalex.dois_for_title),
            ('DataCite', datacite.dois_for_title)]


def articles_for_title(title, get_articles, keep_all=False):
    """
    The works with titles close to title, from the first service that finds
    any.  get_articles turns DOIs into Articles.  With keep_all, for a
    person to choose from, the rest of that service's matches follow the
    close ones, and CrossRef's matches are returned when no service finds
    a close title.
    """
    first = None
    for name, search in title_searches():
        articles = [a for a in get_articles(search(title)) if a is not None]
        close = [a for a in articles if title_similarity(a.title, title) >= TITLE_SIMILARITY]
        LOG.debug('%s: works titled like %r: %s', name, title, [a.doi for a in close])
        if close:
            return close + [a for a in articles if a not in close] if keep_all else close
        if first is None:
            first = articles
    return (first or []) if keep_all else []


# How alike a found title must be to one read from a PDF's metadata for the
# work to be offered, 0 to 1
TITLE_SIMILARITY = 0.8


def _letters(title):
    return re.sub(r'[^a-z0-9]', '', unidecode(title or '').lower())


def title_in_text(title, text):
    """
    Whether title appears in text, such as a PDF's first page, ignoring
    case, accents, punctuation, line breaks and hyphenation.  Failing an
    exact match, most of the title's words must be there.
    """
    title = re.sub(r'<[^>]+>', ' ', title or '')  # CrossRef's <i> and the like
    if not _letters(title):
        return False
    if _letters(title) in _letters(text):
        return True
    words = lambda s: re.findall(r'[a-z0-9]+', unidecode(s or '').lower())
    wanted = [w for w in words(title) if len(w) >= 3]
    found = set(words(text))
    return bool(wanted) and sum(w in found for w in wanted) / len(wanted) >= TITLE_SIMILARITY


def _words(text):
    return set(re.findall(r'[a-z0-9]+', unidecode(text or '').lower()))


def title_printed(title, text):
    """
    Whether a title someone read off a PDF is printed in its text, exactly,
    ignoring only case, accents, spacing, punctuation and line breaks.  It
    must be at least three words long.
    """
    if len([w for w in _words(title) if len(w) >= 3]) < 3:
        return False
    return _letters(title) in _letters(text)


def authors_in_text(authors, text):
    """Whether every author's surname is a word, or words, in text"""
    words = _words(text)
    return bool(authors) and all(_words(a.surname) and _words(a.surname) <= words for a in authors)


def title_similarity(a, b):
    """How alike two titles are, 0 to 1, ignoring case, spacing and punctuation"""
    return difflib.SequenceMatcher(None, _letters(a), _letters(b)).ratio()
