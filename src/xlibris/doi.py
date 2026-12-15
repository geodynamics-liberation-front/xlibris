import re
import urllib.parse

# DOI regular expressions
doiurl_re=re.compile(r"doi:\s?(10\.[a-z0-9\-._:;()/<>]+)",re.U|re.I)   # Matches doi:(10. ... )
doispace_re=re.compile(r"doi\s?(10\.[a-z0-9\-._:;()/<>]+)",re.U|re.I)   # Matches doi (10. ... )
dx_re=re.compile(r"dx.doi.org/(10\.[a-z0-9\-._:;()/<>]+)",re.U|re.I) # Matches dx.doi.org/(10. ...)
doi_re=re.compile(r"(10\.[0-9.]+/[a-z0-9\-._:;()/<>]+)",re.U|re.I) # Mathces (10. ... )
#doi_re=re.compile(r"(?:\s|^)(10\.[0-9.]+/[a-z0-9\-._:;()/<>]+)",re.U|re.I) # Mathces (10. ... )

def doi_from_string(s):
    doi_numbers=[]
    if 'doi' in s.lower():
        doi_numbers.extend([clean_doi(d) for d in doiurl_re.findall(s)])
        doi_numbers.extend([clean_doi(d) for d in doispace_re.findall(s)])
        doi_numbers.extend([clean_doi(d) for d in dx_re.findall(s)])
    if "10." in s:
        doi_numbers.extend([clean_doi(d) for d in doi_re.findall(s)])
    unique_doi=[]
    [unique_doi.append(d) for d in  doi_numbers if d not in unique_doi]
    return unique_doi

# A DOI in a URL runs until a character that cannot be in one unescaped
url_doi_re=re.compile(r"(10\.\d{4,9}/[^\s?#&\"'<>]+)",re.I)
# Path endings publishers add after the DOI in their URLs
URL_SUFFIXES=('/abstract','/full','/fulltext','/pdf','/epdf','/pdfdirect','/html','/summary','.pdf','.html')

def doi_candidates_from_url(url):
    """
    The DOIs a URL might contain, most likely first.  A '/' may be part of a
    DOI, so a URL such as .../doi/10.1029/2007JB005270/abstract gives both
    10.1029/2007JB005270/abstract and 10.1029/2007JB005270; only a registry
    can say which exists.
    """
    parts=urllib.parse.urlsplit(url)
    candidates=[]
    for text in (parts.path, parts.query):
        for m in url_doi_re.finditer(urllib.parse.unquote(text)):
            d=m.group(1).rstrip('/.,;')
            # A known publisher ending makes the form without it most likely
            forms=[d[:-len(s)].rstrip('/') for s in URL_SUFFIXES if d.lower().endswith(s)]
            # Then the whole match, and each shorter form down to prefix/suffix
            forms.append(d)
            while '/' in d.partition('/')[2]:
                d=d.rsplit('/',1)[0]
                forms.append(d)
            candidates.extend(f for f in forms if f not in candidates)
    return candidates

def clean_doi(d):
    """
    Cleans the DOI of extranious but valid characters at the end.  If my regex fu were
    better I bet I wouldn't need this method.
    Removes a trailing '.' and removes a trailing ')' if '(' and ')' counts don't match
    """
    if d[-1]=='.': d=d[:-1] # end of a sentence
    if d[-1]==')' and d.count('(')!=d.count(')'): d=d[:-1] # in () not seperated by a space
    if d[-1]==';': d=d[:-1] # poorly formated list
    if d[-4:]=='</a>': d=d[:-4] # an anchor tag
    return d
