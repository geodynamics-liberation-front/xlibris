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
    """The DOIs of the works best matching a title, best first"""
    dois = crossref.dois_for_bibliographic(title, rows)
    LOG.debug('DOIs for title %r: %s', title, dois)
    return dois


# How alike a found title must be to one read from a PDF's metadata for the
# work to be offered, 0 to 1
TITLE_SIMILARITY = 0.8


def _letters(title):
    return re.sub(r'[^a-z0-9]', '', unidecode(title or '').lower())


def title_similarity(a, b):
    """How alike two titles are, 0 to 1, ignoring case, spacing and punctuation"""
    return difflib.SequenceMatcher(None, _letters(a), _letters(b)).ratio()
