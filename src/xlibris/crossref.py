# vim: set fileencoding=utf-8 :
import urllib.error
import urllib.parse
import urllib.request
from . import LOG
from bs4 import BeautifulSoup
from .xlibris_store import Journal,Issue,Article,Author,Publication


def get_article_from_doi(doi_number):
    article=None
    doi_xml=get_doi_xml(doi_number)
    if doi_xml != None:
        article=parse_doi_xml(doi_xml)
    return article

CROSSREF_URL="https://api.crossref.org/works/%s/transform/application/vnd.crossref.unixref+xml"

def fetch_unixref(doi_number):
    """
    Downloads the CrossRef unixref XML for a DOI.  Returns the XML text,
    or None if CrossRef does not know the DOI.
    """
    url=CROSSREF_URL % urllib.parse.quote(doi_number,safe='/')
    LOG.debug("Fetching CrossRef data from: %s",url)
    try:
        page=urllib.request.urlopen(url)
    except urllib.error.HTTPError as e:
        LOG.debug('Lookup for %s failed: %s',doi_number,e)
        return None
    return page.read().decode('utf-8')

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
    Builds an Article from a <doi_records> element.  Journal articles and
    book chapters are supported; for a chapter the book series, or the book
    when it is not part of a series, stands in for the journal.  Returns
    None for other kinds of record.
    """
    record_xml=doi_xml.doi_record.crossref
    journal_xml=record_xml.find('journal',recursive=False)
    book_xml=record_xml.find('book',recursive=False)
    if journal_xml!=None:
        issue=parse_journal_issue(journal_xml)
        document_xml=journal_xml.find('journal_article',recursive=False)
    elif book_xml!=None:
        issue=parse_book_issue(book_xml)
        document_xml=book_xml.find('content_item',recursive=False)
    else:
        LOG.debug('Unsupported CrossRef record: %s',[t.name for t in record_xml.find_all(recursive=False)])
        return None
    if document_xml==None:
        # e.g. the DOI of a whole book or journal rather than of one item in it
        LOG.debug('CrossRef record has no article or chapter')
        return None
    return parse_document(document_xml,issue)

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

def parse_book_issue(book_xml):
    #   <book_series_metadata>              (or book_metadata, book_set_metadata)
    #       <series_metadata>
    #           <titles><title>Methods in Cell Biology</title></titles>
    #           <issn media_type="print">0091679X</issn>
    #       </series_metadata>
    #       <titles><title>Fluorescent Proteins</title></titles>
    #       <volume>85</volume>
    #       <publication_date media_type="print"><year>2008</year></publication_date>
    #   </book_series_metadata>
    journal=Journal('','')
    issue=Issue('','')
    issue.journal=journal
    metadata_xml=book_xml.find(['book_series_metadata','book_metadata','book_set_metadata'],recursive=False)
    if metadata_xml==None:
        return issue
    series_xml=metadata_xml.find('series_metadata',recursive=False)
    if series_xml!=None:
        journal.title=title_of(series_xml)
        add_issns(journal,series_xml)
    else:
        journal.title=title_of(metadata_xml)
    issue.volume=tostr(metadata_xml.find('volume',recursive=False))
    add_publications(issue,metadata_xml)
    return issue

def parse_document(document_xml,issue):
    """The journal_article or content_item: title, pages, dates and authors"""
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
        first_page=to_int(pages_xml.find('first_page'))
        last_page=to_int(pages_xml.find('last_page'))
    article=Article(doi_number,title_of(document_xml),url,'',first_page,last_page)
    article.issue=issue
    add_publications(article,document_xml)
    contributors_xml=document_xml.find('contributors',recursive=False)
    if contributors_xml!=None:
        for author_xml in contributors_xml.find_all('person_name'):
            article.authors.append(Author(tostr(author_xml.given_name),tostr(author_xml.surname)))
    return article

def title_of(xml):
    titles_xml=xml.find('titles',recursive=False)
    if titles_xml==None:
        return ''
    return tostr(titles_xml.find('title'))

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

def to_int(node):
    try:
        return int(tostr(node))
    except ValueError:
        return None

def tostr(node,html=True):
    str=''
    if node!=None:
        str=' '.join([s for s in node.stripped_strings]) 
        # if the string might have some HTML formatting then we want to remove it
        if html and len(str)>1: # Fixes some issue where BeautifulSoup eats a single character
            str=BeautifulSoup(str,'html.parser').string
    return str

