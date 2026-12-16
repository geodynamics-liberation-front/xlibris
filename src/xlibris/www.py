import http.cookiejar
import re
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zlib
from bs4 import BeautifulSoup
from collections import defaultdict
from io import BytesIO
from . import LOG
from . import client
from . import doi
from . import settings as xlsettings
from .interaction import NullProgress

BS4_PARSER="html.parser"
try:
    import html5lib
    html5lib
    BS4_PARSER="html5lib"
except ImportError:
    pass

DX_URL="https://doi.org/%s"

# The header sent when a publisher refuses xlibris's own: an academic who
# never updates their browser.  browser_user_agent in the settings
# replaces it, and None there turns the second try off.
BROWSER_USER_AGENT='Mozilla/5.0 (Macintosh; Intel Mac OS X 10.8; rv:24.0) Gecko/20100101 Firefox/24.0'

# Sites that refused xlibris's header and are sent the browser's instead,
# so they are not asked twice for each page
_browser_hosts=set()

# Text in a response that means a person has to prove they are not a script
_CHALLENGE=re.compile(r'just a moment|captcha|are you a robot|verify you are human|'
                      r'enable javascript|unusual traffic|cf-chl',re.I)

class PageUnavailable(Exception):
    """
    A page could not be read, most often because the site blocks scripts.
    refused is True when the site turned the request away (HTTP 403 or a
    page asking to prove you are human), which another header might fix;
    not for missing pages, logins or paywalls.
    """
    def __init__(self,url,reason,refused=False):
        Exception.__init__(self,'%s: %s'%(url,reason))
        self.url=url
        self.reason=reason
        self.refused=refused

def browser_user_agent():
    """The header for the second try, or None when it is turned off"""
    return getattr(xlsettings.settings,'browser_user_agent',BROWSER_USER_AGENT)

def _host(url):
    return urllib.parse.urlsplit(url).netloc.lower()

class WebPage(object):
    def __init__(self,url,response,source):
        self.original_url=url
        self.url=response.url
        self.source=source
        self.text=source.decode(response.headers.get_content_charset() or 'utf-8','replace')
        self.soup=BeautifulSoup(self.text,BS4_PARSER)

def open_url(url,progress=NullProgress()):
    """
    Fetches url.  Returns ('pdf', name of a temporary file) when it is a
    PDF, or ('page', WebPage) otherwise.  Raises PageUnavailable when it
    cannot be read.

    It is asked for with xlibris's own header first.  Only if the site
    refuses that is it asked once more, with the browser header, and that
    site is then sent the browser header from the start.
    """
    host=_host(url)
    agent=browser_user_agent()
    if agent and host in _browser_hosts:
        return _open_url(url,progress,agent)
    try:
        return _open_url(url,progress,client.user_agent())
    except PageUnavailable as e:
        if not (e.refused and agent):
            raise
        LOG.info('%s refused xlibris, trying again as a browser',host)
    result=_open_url(url,progress,agent)
    _browser_hosts.add(host)
    return result

def _open_url(url,progress,user_agent):
    try:
        response=get_response(url,user_agent)
        status=response.status
    except urllib.error.HTTPError as e:
        # Some publishers answer 401 to readers without a subscription but
        # still send the page and its metadata
        if e.code!=401:
            with e:
                body=e.read(65536)
            if _CHALLENGE.search(body.decode('utf-8','replace')):
                raise PageUnavailable(url,'the site blocks automated access (HTTP %d)'%e.code,refused=True)
            raise PageUnavailable(url,'HTTP %d %s'%(e.code,e.reason),refused=e.code==403)
        response=e
        status=e.code
    except (urllib.error.URLError,OSError) as e:
        raise PageUnavailable(url,str(getattr(e,'reason',e)))
    buffer=BytesIO()
    download(response,buffer,progress)
    source=buffer.getvalue()
    if response.headers.get('Content-Encoding')=='gzip':
        source=zlib.decompress(source,16+zlib.MAX_WBITS)
    content_type=response.headers.get_content_type()
    if content_type=='application/pdf' or source.startswith(b'%PDF-'):
        f=tempfile.NamedTemporaryFile(suffix='.pdf',dir=xlsettings.settings.download_dir,delete=False)
        f.write(source)
        f.close()
        return ('pdf',f.name)
    if status==202 or (len(source)<65536 and _CHALLENGE.search(source.decode('utf-8','replace'))):
        raise PageUnavailable(url,'the site blocks automated access',refused=True)
    return ('page',WebPage(url,response,source))

def pdf_urls(page):
    """
    The PDF links a page declares.  Publishers name the PDF in a
    citation_pdf_url <meta> tag for indexers such as Google Scholar.
    """
    urls=[urllib.parse.urljoin(page.url,u) for u in find_meta(page.soup,'citation_pdf_url',NullProgress())]
    return unique(urls)

def download(http_response,out,progress=NullProgress()):
    while True:
        progress.progress()
        buffer = http_response.read(8192)
        if not buffer:
            break
        out.write(buffer)

def download_pdf(url,progress=NullProgress()):
    """Returns the name of a temporary file holding the PDF, or None"""
    try:
        kind,value=open_url(url,progress)
    except PageUnavailable as e:
        LOG.info('Unable to download %s',e)
        return None
    if kind=='pdf':
        return value
    # Without a subscription publishers often send a login page instead
    LOG.info('%s is a web page, not a PDF',url)
    return None

def get_pdf(url,progress=NullProgress()):
    """Downloads the PDFs that the page at url links to"""
    try:
        kind,value=open_url(url,progress)
    except PageUnavailable as e:
        LOG.info('Unable to look for a PDF: %s',e)
        return []
    if kind=='pdf':
        return [value]
    pdfs=[]
    for u in pdf_urls(value):
        pdf=download_pdf(u,progress)
        if pdf != None:
            pdfs.append(pdf)
    return pdfs

"""
Possible meta data sources from HTML:
<meta name="prism.copyright" content="&#169; 1998 Nature Publishing Group" />
<meta name="prism.rightsAgent" content="permissions@nature.com" />
<meta name="prism.publicationDate" content="1998-04-02" />
<meta name="prism.volume" content="392" />
<meta name="prism.number" content="6675" />
<meta name="prism.section" content="Review" />
<meta name="prism.startingPage" content="461" />
<meta name="prism.endingPage" content="468" />
<meta name="prism.publicationName" content="Nature" />
<meta name="prism.issn" content="0028-0836" />
<meta name="prism.eIssn" content="1476-4687" />


Atricle Title
<meta name="citation_title" content="The core|[ndash]|mantle boundary layer and deep Earth dynamics" />
<meta name="dc.title" content="The core|[ndash]|mantle boundary layer and deep Earth dynamics" />

Pages
<meta name="citation_firstpage" content="461" />
<meta name="prism.startingPage" content="461" />
<meta name="prism.endingPage" content="468" />

Authors
<meta name="citation_authors" content="Thorne Lay, Quentin Williams, Edward J. Garnero" />
<meta name="dc.creator" content="Thorne Lay" />
<meta name="dc.creator" content="Quentin Williams" />
<meta name="dc.creator" content="Edward J. Garnero" />

Journal Name
<meta name="citation_journal_title" content="Nature" />
<meta name="prism.publicationName" content="Nature" />

Journal ISSN
<meta name="prism.issn" content="0028-0836" />
<meta name="prism.eIssn" content="1476-4687" />

Volume
<meta name="citation_volume" content="392" />
<meta name="prism.volume" content="392" />

Issue
<meta name="citation_issue" content="6675" />
<meta name="prism.number" content="6675" />

Publication Date
<meta name="citation_date" content="1998-04-02" />
<meta name="dc.date" content="1998-04-02" />
<meta name="prism.publicationDate" content="1998-04-02" />

DOI
<meta name="citation_doi" content="doi:10.1038/33083" />
<meta name="dc.identifier" content="doi:10.1038/33083" />

"""

def unique(o):
    """ 
    Returns a copy of 'o' that is unique and free of None values 
    """
    l=[]
    [l.append(v) for v in o if v!=None and v not in l]
    return l

def find_meta(soup,name,progress):
    v=[]
    metas=soup.find_all('meta',attrs={'name':re.compile('^%s$'%re.escape(name),re.I)})
    for meta in metas:
        progress.progress()
        if meta.get('content'):
            v.append(meta['content'])
    return v

def add_meta(page,meta,name,meta_names,progress):
    l=[]
    for meta_name in meta_names:
        l.extend(find_meta(page.soup,meta_name,progress))
    meta[name]=unique(l)

def parse_author(name):
    """
    Returns (given_name,surname) from 'Surname, Given Name' or 'Given Name Surname'
    """
    if ',' in name:
        surname,given_name=name.split(',',1)
    else:
        given_name,surname=([''] + name.strip().rsplit(' ',1))[-2:]
    return (given_name.strip(),surname.strip())

def get_metadata(page,progress=NullProgress()):
    """The article metadata a WebPage declares in <meta> tags"""
    LOG.debug('Getting metadata from webpage : %s',page.url)
    meta=defaultdict(lambda:[])
    # Get the metadata from the page
    add_meta(page,meta,'title',['citation_title','dc.title'],progress)
    add_meta(page,meta,'first_page',['citation_firstpage','prism.startingPage'],progress)
    add_meta(page,meta,'last_page',['citation_lastpage','prism.endingPage'],progress)
    add_meta(page,meta,'author_list',['citation_authors'],progress)
    add_meta(page,meta,'author',['citation_author','dc.creator'],progress)
    add_meta(page,meta,'journal',['citation_journal_title','prism.publicationName'],progress)
    add_meta(page,meta,'issn_print',['prism.issn'],progress)
    add_meta(page,meta,'issn_electronic',['prism.eIssn'],progress)
    add_meta(page,meta,'volume',['citation_volume','prism.volume'],progress)
    add_meta(page,meta,'issue',['citation_issue','prism.number'],progress)
    add_meta(page,meta,'publication_date',['citation_date','dc.date','prism.publicationDate'],progress)
    add_meta(page,meta,'doi',['citation_doi','dc.identifier'],progress)
    # Parse the author data
    names=meta['author'][:]
    if len(names)==0:
        for author_list in meta['author_list']:
            names.extend(author_list.split(';' if ';' in author_list else ','))
    meta['authors']=unique([parse_author(name) for name in names if name.strip()!=''])
    # Parse the doi data
    d=[]
    for doi_number in meta['doi']:
        d.extend(doi.doi_from_string(doi_number))
    meta['doi']=unique(d)
    if len(meta['doi'])==0:
        doi_numbers=[]
        LOG.debug('Scaning HTML for DOI')
        for line in page.text.splitlines():
            progress.progress()
            doi_numbers.extend(doi.doi_from_string(line))
        meta['doi']=unique(doi_numbers)
    return meta

# An HTTP proxy for every request, set from the settings file
proxy_user = None
proxy_password = None
proxy_address = None
proxy_port = None

def proxy_handler():
    """A handler sending http and https requests through the proxy, or None"""
    if proxy_address == None:
        return None
    proxy_auth=''
    if proxy_user != None:
        proxy_auth="%s:%s@"%(urllib.parse.quote(proxy_user,safe=''),
                             urllib.parse.quote(proxy_password or '',safe=''))
    port=':%d'%proxy_port if proxy_port != None else ''
    proxy='http://%s%s%s'%(proxy_auth,proxy_address,port)
    # https goes through the same proxy, tunnelled with CONNECT
    return urllib.request.ProxyHandler({'http':proxy,'https':proxy})

def get_response(url,user_agent):
    handlers=[]
    proxy=proxy_handler()
    if proxy != None:
        handlers.append(proxy)
    # Authorization Handler
    handlers.append(urllib.request.HTTPBasicAuthHandler())
    # Some sites like cookies
    handlers.append(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    # Build the opener
    opener = urllib.request.build_opener(*handlers)
    req=urllib.request.Request(url)
    req.add_header('User-Agent',user_agent)
    return opener.open(req)
