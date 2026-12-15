import re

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
