# vim: set fileencoding=utf-8 :
import email.utils
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from . import LOG, PROJECT_URL, __version__
from bs4 import BeautifulSoup
from . import xlibris_store as xlstore
from .xlibris_store import Journal,Issue,Article,Author,Publication


def get_article_from_doi(doi_number):
    article=None
    doi_xml=get_doi_xml(doi_number)
    if doi_xml != None:
        article=parse_doi_xml(doi_xml)
    return article

#
# Talking to CrossRef, as its API etiquette asks: say who is asking, one
# request at a time, and wait when told to slow down.
# https://www.crossref.org/documentation/retrieve-metadata/rest-api/tips-for-using-the-crossref-rest-api/
#
# The user's email, from the crossref_email setting, or None
contact_email=None
# Seconds between requests
MIN_INTERVAL=0.25
# Times a request is retried when CrossRef is busy, and the longest wait
MAX_RETRIES=3
MAX_WAIT=60
TIMEOUT=60
_last_request=None

EMAIL=re.compile(r'^[^@\s;()<>]+@[^@\s;()<>]+\.[^@\s;()<>]+$')

class CrossRefError(Exception):
    pass

def set_contact_email(address):
    """
    Sets the email sent to CrossRef, or clears it for None or ''.  Returns
    False, and sends none, for something that isn't an email address.
    """
    global contact_email
    address=(address or '').strip()
    if address and not EMAIL.match(address):
        contact_email=None
        return False
    contact_email=address or None
    return True

def user_agent():
    """In the form CrossRef asks for: Name/Version (URL; mailto:email)"""
    contact='; mailto:%s'%contact_email if contact_email else ''
    return 'xlibris/%s (%s%s)'%(__version__,PROJECT_URL,contact)

def _pace():
    global _last_request
    if _last_request is not None:
        wait=MIN_INTERVAL-(time.monotonic()-_last_request)
        if wait>0:
            time.sleep(wait)
    _last_request=time.monotonic()

def _retry_after(value,attempt):
    """Seconds to wait: from a Retry-After header if there is one"""
    wait=None
    if value:
        value=value.strip()
        if value.isdigit():
            wait=int(value)
        else:
            try:
                wait=email.utils.parsedate_to_datetime(value).timestamp()-time.time()
            except (TypeError,ValueError):
                wait=None
    if wait is None or wait<0:
        wait=2**(attempt+1)
    return min(wait,MAX_WAIT)

def get(url):
    """
    The text at a CrossRef URL, or None if CrossRef has nothing there.
    Raises CrossRefError if CrossRef can't be reached or stays busy.
    """
    request=urllib.request.Request(url,headers={'User-Agent':user_agent()})
    for attempt in range(MAX_RETRIES+1):
        _pace()
        LOG.debug("Fetching %s",url)
        try:
            with urllib.request.urlopen(request,timeout=TIMEOUT) as page:
                return page.read().decode('utf-8')
        except urllib.error.HTTPError as e:
            if e.code==404:
                return None
            if e.code in (429,503) and attempt<MAX_RETRIES:
                wait=_retry_after(e.headers.get('Retry-After'),attempt)
                LOG.warning('CrossRef is busy (%s); trying again in %d seconds',e.code,wait)
                time.sleep(wait)
                continue
            raise CrossRefError('CrossRef answered %s %s'%(e.code,e.reason))
        except (urllib.error.URLError,OSError) as e:
            raise CrossRefError('CrossRef could not be reached: %s'%getattr(e,'reason',e))

CROSSREF_URL="https://api.crossref.org/works/%s/transform/application/vnd.crossref.unixref+xml"

def fetch_unixref(doi_number):
    """
    Downloads the CrossRef unixref XML for a DOI.  Returns the XML text,
    or None if CrossRef does not know the DOI or can't be reached.
    """
    url=CROSSREF_URL % urllib.parse.quote(doi_number,safe='/')
    try:
        return get(url)
    except CrossRefError as e:
        LOG.warning('Looking up %s: %s',doi_number,e)
        return None

WORKS_URL="https://api.crossref.org/works?%s"

def fetch_works(query):
    """
    Downloads a CrossRef works list, the DOIs only.  query holds the search
    parameters, such as {'filter':...}.  Returns the JSON text, or None on
    failure.
    """
    url=WORKS_URL % urllib.parse.urlencode(dict(query,select='DOI'))
    try:
        return get(url)
    except CrossRefError as e:
        LOG.warning('Searching CrossRef: %s',e)
        return None

def parse_works(text):
    """The DOIs in a works list from fetch_works, in CrossRef's order"""
    if text==None:
        return []
    return [item['DOI'] for item in json.loads(text)['message']['items'] if 'DOI' in item]

def fetch_alternative_id(alternative_id):
    """The works list for an alternative id, such as an Elsevier PII"""
    return fetch_works({'filter':'alternative-id:%s'%alternative_id,'rows':20})

def dois_for_alternative_id(alternative_id):
    """
    The DOIs of the works CrossRef records with an alternative id.  The id
    must be written exactly as the publisher deposited it: for a PII, the
    compact upper case form.
    """
    return parse_works(fetch_alternative_id(alternative_id))

def fetch_bibliographic(text,rows):
    """The works list best matching a title or citation, best first"""
    return fetch_works({'query.bibliographic':text,'rows':rows})

def dois_for_bibliographic(text,rows=5):
    """The DOIs of the works best matching a title or citation, best first"""
    return parse_works(fetch_bibliographic(text,rows))

def parse_unixref(text):
    """
    Parses unixref XML text.  Returns the <doi_records> element, or None if
    the text holds an error or no records.
    """
    xml_start=text.find("<?xml")
    xml_end=text.find("</doi_records>",xml_start)+14
    xml=text[xml_start:xml_end]
    page_tree=BeautifulSoup(xml,"xml")
    error=page_tree.find('error')
    if error!=None:
        LOG.debug('Lookup resulted in error: %s',error.string)
        return None
    doi_xml=page_tree.find("doi_records")
    if doi_xml==None:
        LOG.debug("No doi records found in :\n%s"%text)
    return doi_xml

def get_doi_xml(doi_number):
    text=fetch_unixref(doi_number)
    if text==None:
        return None
    return parse_unixref(text)

def parse_doi_xml(doi_xml):
    """
    Builds an Article from a <doi_records> element.  Journal articles, book
    chapters, whole books and conference papers are supported.  For books
    and proceedings the series, or the volume when it is not part of a
    series, stands in for the journal, and the volume itself is the issue.
    Returns None for other kinds of record.
    """
    record_xml=doi_xml.doi_record.crossref
    journal_xml=record_xml.find('journal',recursive=False)
    book_xml=record_xml.find('book',recursive=False)
    conference_xml=record_xml.find('conference',recursive=False)
    if journal_xml!=None:
        document_xml=journal_xml.find('journal_article',recursive=False)
        if document_xml==None:
            # The DOI of a whole journal or issue rather than of an article
            LOG.debug('CrossRef journal record has no article')
            return None
        article=parse_document(document_xml,parse_journal_issue(journal_xml))
        article.type=xlstore.JOURNAL_ARTICLE
        return article
    if book_xml!=None:
        return parse_book(book_xml)
    if conference_xml!=None:
        return parse_conference(conference_xml)
    LOG.debug('Unsupported CrossRef record: %s',[t.name for t in record_xml.find_all(recursive=False)])
    return None

def parse_journal_issue(journal_xml):
    #   <journal_metadata language="en">
    #       <full_title>Brain Cell Biology</full_title>
    #       <issn media_type="print">1559-7105</issn>
    #   </journal_metadata>
    #   <journal_issue>
    #       <publication_date media_type="print"><month>8</month><year>2008</year></publication_date>
    #       <journal_volume><volume>36</volume></journal_volume>
    #       <issue>1-4</issue>
    #   </journal_issue>
    journal=Journal('','')
    metadata_xml=journal_xml.find('journal_metadata',recursive=False)
    if metadata_xml!=None:
        journal.title=tostr(metadata_xml.find('full_title'))
        add_issns(journal,metadata_xml)
    issue_xml=journal_xml.find('journal_issue',recursive=False)
    volume=''
    issue_number=''
    if issue_xml!=None:
        volume_xml=issue_xml.find('journal_volume')
        if volume_xml!=None:
            volume=tostr(volume_xml.find('volume'))
        issue_number=tostr(issue_xml.find('issue',recursive=False))
    issue=Issue(volume,issue_number)
    issue.journal=journal
    if issue_xml!=None:
        add_publications(issue,issue_xml)
    return issue

def parse_book(book_xml):
    """
    A chapter when the record has a <content_item>, otherwise the whole book.
    """
    #   <book_series_metadata>              (or book_metadata, book_set_metadata)
    #       <series_metadata>
    #           <titles><title>Methods in Cell Biology</title></titles>
    #           <issn media_type="print">0091679X</issn>
    #       </series_metadata>
    #       <contributors>...editors, or the authors of a monograph...</contributors>
    #       <titles><title>Fluorescent Proteins</title></titles>
    #       <volume>85</volume>
    #       <publication_date media_type="print"><year>2008</year></publication_date>
    #       <isbn media_type="print">9780123725585</isbn>
    #       <publisher><publisher_name>Elsevier</publisher_name></publisher>
    #       <doi_data>...the book's own DOI, when it has one...</doi_data>
    #   </book_series_metadata>
    #   <content_item component_type="chapter">...as a journal_article...</content_item>
    metadata_xml=book_xml.find(['book_series_metadata','book_metadata','book_set_metadata'],recursive=False)
    if metadata_xml==None:
        LOG.debug('CrossRef book record has no book metadata')
        return None
    issue=parse_volume(metadata_xml,title_of(metadata_xml))
    book_editors=contributors_of(metadata_xml)[1]

    chapter_xml=book_xml.find('content_item',recursive=False)
    if chapter_xml==None:
        article=parse_document(metadata_xml,issue)
        article.type=xlstore.BOOK
        return article
    article=parse_document(chapter_xml,issue)
    article.type=xlstore.BOOK_CHAPTER
    # A chapter's editors are the book's
    article.editors.extend(book_editors)
    return article

def parse_conference(conference_xml):
    """A paper in a proceedings volume.  The DOI of a whole volume is skipped."""
    #   <event_metadata><conference_name>...</conference_name></event_metadata>
    #   <proceedings_series_metadata>               (or proceedings_metadata)
    #       <series_metadata>
    #           <titles><title>SPIE Proceedings</title></titles>
    #           <issn>0277786X</issn>
    #       </series_metadata>
    #       <proceedings_title>Fourth International Conference on ...</proceedings_title>
    #       <volume>7522</volume>
    #       <publisher><publisher_name>SPIE</publisher_name></publisher>
    #       <publication_date media_type="online"><year>2009</year></publication_date>
    #   </proceedings_series_metadata>
    #   <conference_paper>...as a journal_article...</conference_paper>
    metadata_xml=conference_xml.find(['proceedings_series_metadata','proceedings_metadata'],recursive=False)
    paper_xml=conference_xml.find('conference_paper',recursive=False)
    if metadata_xml==None or paper_xml==None:
        LOG.debug('CrossRef conference record has no paper')
        return None
    issue=parse_volume(metadata_xml,tostr(metadata_xml.find('proceedings_title',recursive=False)))
    article=parse_document(paper_xml,issue)
    article.type=xlstore.PROCEEDINGS_ARTICLE
    return article

def parse_volume(metadata_xml,title):
    """
    The Issue for a book or proceedings volume.  Its journal is the series,
    or the volume itself when it is not in one.
    """
    journal=Journal('','')
    issue=Issue('','')
    issue.journal=journal
    issue.title=title
    series_xml=metadata_xml.find(['series_metadata','set_metadata'],recursive=False)
    if series_xml!=None:
        journal.title=title_of(series_xml)
        add_issns(journal,series_xml)
    else:
        journal.title=title
    issue.volume=tostr(metadata_xml.find('volume',recursive=False))
    issue.publisher=tostr(metadata_xml.find('publisher_name'))
    isbns={i.attrs.get('media_type',''):tostr(i) for i in metadata_xml.find_all('isbn',recursive=False)}
    issue.isbn=isbns.get('print') or next(iter(isbns.values()),'')
    add_publications(issue,metadata_xml)
    return issue

def parse_document(document_xml,issue):
    """The journal_article, content_item or book: title, pages, dates and people"""
    #   <titles><title>Development of microscopic systems ...</title></titles>
    #   <contributors>
    #       <person_name contributor_role="author" sequence="first">
    #           <given_name>Takashi</given_name><surname>Fukano</surname>
    #       </person_name>
    #   </contributors>
    #   <publication_date media_type="print"><month>8</month><year>2008</year></publication_date>
    #   <pages><first_page>43</first_page><last_page>52</last_page></pages>
    #   <doi_data>
    #       <doi>10.1007/s11068-008-9033-8</doi>
    #       <resource>http://link.springer.com/10.1007/s11068-008-9033-8</resource>
    #   </doi_data>
    doi_number=''
    url=''
    doi_data_xml=document_xml.find('doi_data',recursive=False)
    if doi_data_xml!=None:
        doi_number=tostr(doi_data_xml.find('doi',recursive=False),False)
        url=tostr(doi_data_xml.find('resource',recursive=False),False)
    pages_xml=document_xml.find('pages',recursive=False)
    first_page=None
    last_page=None
    if pages_xml!=None:
        first_page=page_of(pages_xml.find('first_page'))
        last_page=page_of(pages_xml.find('last_page'))
    article=Article(doi_number,title_of(document_xml),url,'',first_page,last_page)
    article.issue=issue
    add_publications(article,document_xml)
    authors,editors=contributors_of(document_xml)
    article.authors.extend(authors)
    article.editors.extend(editors)
    return article

def contributors_of(xml):
    """(authors, editors) named in the <contributors> child of xml"""
    authors=[]
    editors=[]
    contributors_xml=xml.find('contributors',recursive=False)
    if contributors_xml!=None:
        # Records list people in any order and mark the first with
        # sequence="first"; the rest keep the order they are listed in
        persons=sorted(contributors_xml.find_all('person_name'),
                       key=lambda p: p.attrs.get('sequence')!='first')
        for person_xml in persons:
            person=Author(tostr(person_xml.given_name),tostr(person_xml.surname))
            role=person_xml.attrs.get('contributor_role','author')
            if role=='author':
                authors.append(person)
            elif role=='editor':
                editors.append(person)
    return authors,editors

def title_of(xml):
    """The title of xml, with its subtitle when it has one"""
    titles_xml=xml.find('titles',recursive=False)
    if titles_xml==None:
        return ''
    title=tostr(titles_xml.find('title'))
    subtitle=tostr(titles_xml.find('subtitle'))
    return '%s: %s'%(title,subtitle) if subtitle else title

def add_issns(journal,xml):
    for issn in xml.find_all('issn',recursive=False):
        journal.issn[issn.attrs.get('media_type','')]=tostr(issn)

def add_publications(item,xml):
    """Adds the <publication_date> children of xml to an Issue or Article"""
    for pub_date in xml.find_all('publication_date',recursive=False):
        item.add_publication(Publication(pub_date.attrs.get('media_type',''),
                                         tostr(pub_date.year),
                                         tostr(pub_date.month),
                                         tostr(pub_date.day)))

def page_of(node):
    """
    A page number as an int, or as text for article numbers such as SPIE's
    '75226L'.  None when there is none.
    """
    page=tostr(node)
    if page=='':
        return None
    try:
        return int(page)
    except ValueError:
        return page

def tostr(node,html=True):
    str=''
    if node!=None:
        str=' '.join([s for s in node.stripped_strings]) 
        # if the string might have some HTML formatting then we want to remove it
        if html and len(str)>1: # Fixes some issue where BeautifulSoup eats a single character
            str=BeautifulSoup(str,'html.parser').string
    return str

