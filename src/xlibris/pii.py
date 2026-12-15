"""
Publisher Item Identifiers (PII), used by Elsevier and in its ScienceDirect
and linkinghub URLs.  A serial PII is 'S', the journal's ISSN, a two digit
year, a five digit item number and a check character; articles from before
about 1995 have no 'S'.  It is written compact, S0031920101002187, or
punctuated, S0031-9201(01)00218-7.

CrossRef records Elsevier's PIIs, so a PII can be looked up there.  Older
Elsevier DOIs are the punctuated PII itself, which is the fallback.
"""
import re
import urllib.parse

# Compact or punctuated; the parts are kept to rebuild the punctuated form
# The check character is usually a digit or X, but older PIIs use other
# letters too, as in 0040-1951(93)90087-Z
_PII = r"(S?)(\d{4})-?(\d{3}[\dX])\(?(\d{2})\)?(\d{5})-?([\dA-Z])"
pii_re = re.compile(r"^%s$" % _PII, re.I)
# In text only after a 'PII' label, as a long number alone could be anything
labelled_pii_re = re.compile(r"\bPII\s*:?\s*%s(?!\d)" % _PII, re.I)
# In URLs only after 'pii/' or 'pii=', as on ScienceDirect and linkinghub
url_pii_re = re.compile(r"pii[/=]%s(?!\d)" % _PII, re.I)


def _compact(groups):
    return ''.join(groups).upper()


def normalize(pii):
    """The compact upper case form CrossRef matches, or None if pii isn't one"""
    m = pii_re.match(pii.strip())
    return _compact(m.groups()) if m else None


def is_pii(s):
    return normalize(s) is not None


def pii_from_string(s):
    """PIIs labelled 'PII' in text, such as the first page of a PDF"""
    found = []
    for m in labelled_pii_re.finditer(s):
        pii = _compact(m.groups())
        if pii not in found:
            found.append(pii)
    return found


def pii_from_url(url):
    found = []
    for m in url_pii_re.finditer(urllib.parse.unquote(url)):
        pii = _compact(m.groups())
        if pii not in found:
            found.append(pii)
    return found


def elsevier_doi(pii):
    """
    The DOI an older Elsevier article has, built from its PII:
    S0031920101002187 -> 10.1016/S0031-9201(01)00218-7.  Newer articles have
    DOIs such as 10.1016/j.tecto.2009.10.008, so this is only a guess for
    CrossRef to confirm.
    """
    m = pii_re.match(pii)
    if not m:
        return None
    s, issn1, issn2, year, item, check = m.groups()
    return '10.1016/%s%s-%s(%s)%s-%s' % (s.upper(), issn1, issn2.upper(), year, item, check.upper())
