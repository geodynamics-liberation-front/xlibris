# vim: set fileencoding=utf-8 :
import json
import urllib.parse
from . import LOG
from .client import get, ServiceError
from bs4 import BeautifulSoup
from . import authors as xauthors
from . import xlibris_store as xlstore
from .xlibris_store import Journal,Issue,Article,Author,Publication


def get_article_from_doi(doi_number):
    article=None
    doi_xml=get_doi_xml(doi_number)
    if doi_xml != None:
        article=parse_doi_xml(doi_xml)
    return article

# Requests go through client, which says who is asking, paces them and
# waits when CrossRef is busy, as its API etiquette asks:
# https://www.crossref.org/documentation/retrieve-metadata/rest-api/tips-for-using-the-crossref-rest-api/

CROSSREF_URL="https://api.crossref.org/works/%s/transform/application/vnd.crossref.unixref+xml"

def fetch_unixref(doi_number):
    """
    Downloads the CrossRef unixref XML for a DOI.  Returns the XML text,
    or None if CrossRef does not know the DOI or can't be reached.
    """
    url=CROSSREF_URL % urllib.parse.quote(doi_number,safe='/')
    try:
        return get(url)
    except ServiceError as e:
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
    except ServiceError as e:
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
    chapters, whole books, conference papers, whole proceedings volumes and
    preprints are supported.  For books
    and proceedings the series, or the volume when it is not part of a
    series, stands in for the journal, and the volume itself is the issue.
    Returns None for other kinds of record.
    """
    record_xml=doi_xml.doi_record.crossref
    journal_xml=record_xml.find('journal',recursive=False)
    book_xml=record_xml.find('book',recursive=False)
    conference_xml=record_xml.find('conference',recursive=False)
    posted_xml=record_xml.find('posted_content',recursive=False)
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
    if posted_xml!=None:
        return parse_posted_content(posted_xml)
    LOG.debug('Unsupported CrossRef record: %s',[t.name for t in record_xml.find_all(recursive=False)])
    return None

# Kinds of posted content that are versions of a paper
PREPRINT_KINDS=('preprint','working_paper')

# Preprint servers whose records may not name them, by DOI prefix.  A
# record's group_title is a subject area, such as 'Earth Sciences'.
PREPRINT_SERVERS={
    '10.31223':'EarthArXiv',
    '10.1002':'ESS Open Archive',
    '10.31219':'OSF Preprints',
    '10.1101':'bioRxiv',
    '10.21203':'Research Square',
    '10.20944':'Preprints.org',
    '10.26434':'ChemRxiv',
    '10.2139':'SSRN',
}

def parse_posted_content(posted_xml):
    """
    A preprint, such as one on EGUsphere or ESS Open Archive.  The server
    stands in for the journal.  Returns None for other posted content,
    such as reports and dissertations.
    """
    #   <posted_content type="preprint">
    #       <group_title>Numerical methods</group_title>
    #       <contributors>...</contributors>
    #       <titles><title>Lagrangian tracking methods ...</title></titles>
    #       <posted_date><month>1</month><day>23</day><year>2026</year></posted_date>
    #       <institution><institution_name>EGUsphere</institution_name></institution>
    #       <program name="relations"><related_item>
    #           <intra_work_relation identifier-type="doi"
    #               relationship-type="isPreprintOf">10.5194/gmd-19-8877-2026</intra_work_relation>
    #       </related_item></program>
    #       <doi_data><doi>10.5194/egusphere-2025-6546</doi>...</doi_data>
    #   </posted_content>
    kind=posted_xml.attrs.get('type','')
    if kind not in PREPRINT_KINDS:
        LOG.debug('Unsupported CrossRef posted content: %s',kind)
        return None
    journal=Journal(preprint_server(posted_xml),'')
    issue=Issue('','')
    issue.journal=journal
    article=parse_document(posted_xml,issue)
    article.type=xlstore.PREPRINT
    posted=posted_xml.find('posted_date',recursive=False)
    if posted!=None:
        article.add_publication(Publication('online',tostr(posted.year),tostr(posted.month),tostr(posted.day)))
    article.version_of=published_version(posted_xml)
    return article

def preprint_server(posted_xml):
    """
    The server a preprint is on: the record's own institution (not an
    author's affiliation), else known from the DOI's prefix, else the host
    its DOI leads to, else the record's group title
    """
    institution_xml=posted_xml.find('institution',recursive=False)
    if institution_xml!=None and tostr(institution_xml.find('institution_name')):
        return tostr(institution_xml.find('institution_name'))
    doi_data_xml=posted_xml.find('doi_data',recursive=False)
    if doi_data_xml!=None:
        doi_number=tostr(doi_data_xml.find('doi',recursive=False),False)
        if doi_number.split('/')[0] in PREPRINT_SERVERS:
            return PREPRINT_SERVERS[doi_number.split('/')[0]]
        host=urllib.parse.urlsplit(tostr(doi_data_xml.find('resource',recursive=False),False)).netloc
        if host:
            return host[4:] if host.startswith('www.') else host
    return tostr(posted_xml.find('group_title',recursive=False)) or 'Preprint'

def published_version(xml):
    """The DOI of the paper a preprint record says it became, or None"""
    from . import doi
    for relation in xml.find_all(['intra_work_relation','inter_work_relation']):
        if (relation.attrs.get('relationship-type')=='isPreprintOf' and
                relation.attrs.get('identifier-type')=='doi'):
            # Some records give it as a doi.org link
            found=doi.doi_from_string(tostr(relation,False))
            return found[0] if found else None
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
    """
    A paper in a proceedings volume, or the whole volume when the record
    has no paper.  The conference's name, place and dates go on the volume.
    """
    #   <event_metadata>
    #       <conference_name>2006 International Conference on ...</conference_name>
    #       <conference_location>Madrid, Spain</conference_location>
    #       <conference_date start_year="2006" start_month="08" start_day="28"
    #                        end_year="2006" end_month="08" end_day="30">Aug. 28-30, 2006</conference_date>
    #   </event_metadata>
    #   <proceedings_series_metadata>               (or proceedings_metadata)
    #       <series_metadata>
    #           <titles><title>SPIE Proceedings</title></titles>
    #           <issn>0277786X</issn>
    #       </series_metadata>
    #       <contributors>...the volume's editors...</contributors>
    #       <proceedings_title>Fourth International Conference on ...</proceedings_title>
    #       <volume>7522</volume>
    #       <publisher><publisher_name>SPIE</publisher_name></publisher>
    #       <publication_date media_type="online"><year>2009</year></publication_date>
    #       <doi_data>...the volume's own DOI, when it has one...</doi_data>
    #   </proceedings_series_metadata>
    #   <conference_paper>...as a journal_article...</conference_paper>
    metadata_xml=conference_xml.find(['proceedings_series_metadata','proceedings_metadata'],recursive=False)
    if metadata_xml==None:
        LOG.debug('CrossRef conference record has no proceedings metadata')
        return None
    issue=parse_volume(metadata_xml,tostr(metadata_xml.find('proceedings_title',recursive=False)))
    add_event(issue,conference_xml.find('event_metadata',recursive=False))
    paper_xml=conference_xml.find('conference_paper',recursive=False)
    if paper_xml==None:
        if metadata_xml.find('doi_data',recursive=False)==None:
            LOG.debug('CrossRef conference record has neither a paper nor a volume DOI')
            return None
        article=parse_document(metadata_xml,issue)
        article.title=article.title or issue.title
        article.type=xlstore.PROCEEDINGS
        return article
    article=parse_document(paper_xml,issue)
    article.type=xlstore.PROCEEDINGS_ARTICLE
    return article

def add_event(issue,event_xml):
    """The conference's name, place and dates, from <event_metadata>"""
    if event_xml==None:
        return
    issue.conference=tostr(event_xml.find('conference_name',recursive=False))
    issue.conference_location=tostr(event_xml.find('conference_location',recursive=False))
    issue.conference_date=conference_date(event_xml.find('conference_date',recursive=False))

def conference_date(date_xml):
    """
    The dates as ISO 8601, '2006-08-28/2006-08-30', when the record gives
    them as attributes; otherwise its text, such as 'Wednesday 18 November 2009'.
    """
    if date_xml==None:
        return ''
    def iso(prefix):
        parts=[date_xml.attrs.get(prefix+'_'+p,'').strip() for p in ('year','month','day')]
        if not parts[0].isdigit():
            return ''
        text=parts[0]
        for part in parts[1:]:
            if not part.isdigit():
                break
            text+='-%02d'%int(part)
        return text
    start=iso('start')
    if not start:
        return tostr(date_xml)
    end=iso('end')
    return start if end in ('',start) else '%s/%s'%(start,end)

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
            orcid=xauthors.normalize_orcid(tostr(person_xml.find(['ORCID','orcid']),html=False))
            if orcid:
                person.orcid,person.orcid_source=orcid,'crossref'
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

