import json
import re
from importlib import resources
from unidecode import unidecode
from . import LOG
from . import xlibris_store as xlstore

# Non-ASCII characters to LaTeX, built by tex/unicode/make_translation_table.py
U_T_L=str.maketrans(json.loads(resources.files(__package__).joinpath("utl.json").read_text(encoding='utf-8')))
MONTHS=['jan','feb','mar','apr','may','jun','jul','aug','sep','oct','nov','dec']

BIBTEX_KEY='{article.authors[0].surname}{article.earliest_publication.year:04d}{iter}'

class BibKeyError(ValueError):
    """A key format that names something no article has: why, in words"""

def bibkey(article,bibtex_key=BIBTEX_KEY,iter=''):
    try:
        key=bibtex_key.format(article=article,iter=iter)
    except KeyError as e:
        raise BibKeyError('names %s, which is not a field: use {article.FIELD} or {iter}'%e)
    except ValueError as e:
        raise BibKeyError('is not a format xlibris can use (%s)'%e)
    except AttributeError as e:
        if "'NoneType'" not in str(e):
            raise BibKeyError('names something an article has not: %s'%e)
        # A detail this article lacks, such as a book's journal
        name=(article.authors[0].surname if article.authors else
              (re.findall(r'\w+',unidecode(article.title or '')) or ['anonymous'])[0])
        key='%s%s%s'%(name,article.get_earliest_publication().year,iter)
    except IndexError:
        # No authors: use the first editor, or the first word of the title
        if article.editors:
            name=article.editors[0].surname
        else:
            name=(re.findall(r'\w+',unidecode(article.title)) or ['anonymous'])[0]
        key='%s%s%s'%(name,article.get_earliest_publication().year,iter)
    return unidecode(key).lower().replace(' ','')

"""
@article{ribe1995,
  title={The dynamics of plume-ridge interaction, 1: Ridge-centered plumes},
  author={Ribe, NM and Christensen, UR and Theissing, J},
  journal={Earth and Planetary Science Letters},
  volume={134},
  number={1},
  pages={155--168},
  year={1995},
  publisher={Elsevier},
  doi={10.1016/0012-821X(95)00116-T}
}
"""
def people(persons):
    return " and ".join("{p.surname}, {p.given_name}".format(p=p) for p in persons)

def bibtex_fields(article):
    """(field, value) pairs for an article's BibTeX entry, in order"""
    issue=article.issue
    journal=issue.journal
    pub=article.get_earliest_publication()
    # A book outside a series stands as its own journal
    series=journal.title if journal.title!=(issue.title or '') else ''
    pages=''
    if article.first_page not in (None,''):
        pages=str(article.first_page)
        if article.last_page not in (None,''):
            pages='%s--%s'%(article.first_page,article.last_page)
    month=''
    if pub.month not in (None,''):
        month=pub.month
        try:
            month=MONTHS[int(month)-1]
        except (ValueError,IndexError):
            LOG.warning("Couldn't turn month '%s' into an int",pub.month)
    fields=[('title','{%s}'%article.title),
            ('author',people(article.authors)),
            ('editor',people(article.editors))]
    if article.type in (xlstore.BOOK_CHAPTER,xlstore.PROCEEDINGS_ARTICLE):
        fields+=[('booktitle',issue.title or journal.title),
                 ('series',series),
                 ('volume',issue.volume),
                 ('pages',pages),
                 ('publisher',issue.publisher)]
    elif article.type in (xlstore.BOOK,xlstore.PROCEEDINGS):
        fields+=[('series',series),
                 ('volume',issue.volume),
                 ('publisher',issue.publisher)]
    elif article.type==xlstore.PREPRINT:
        # Posted on a server such as arXiv, which stands as its journal
        fields+=[('howpublished',journal.title)]
    elif article.type in (xlstore.PHD_THESIS,xlstore.MASTERS_THESIS):
        fields+=[('school',journal.title),
                 ('address',issue.conference_location)]
    elif article.type==xlstore.REPORT:
        fields+=[('institution',journal.title),
                 ('number',identifier(article,'report')),
                 ('pages',pages),
                 ('publisher',issue.publisher)]
    elif article.type==xlstore.ABSTRACT:
        fields+=[('booktitle',journal.title),
                 ('number',identifier(article,'abstract')),
                 ('pages',pages)]
    elif article.type==xlstore.LECTURE_NOTES:
        fields+=[('howpublished','Lecture notes, %s'%journal.title
                  if journal.title!='Lecture notes' else journal.title),
                 ('publisher',issue.publisher)]
    elif article.type==xlstore.SUPPLEMENT:
        fields+=[('howpublished','Supplementary material')]
    elif article.type==xlstore.POSTER:
        fields+=[('howpublished','Poster, %s'%journal.title if journal.title else 'Poster'),
                 ('number',identifier(article,'abstract'))]
    elif article.type==xlstore.SLIDES:
        fields+=[('howpublished','Slides, %s'%journal.title if journal.title else 'Slides'),
                 ('publisher',issue.publisher)]
    elif article.type==xlstore.MANUAL:
        fields+=[('organization',journal.title if journal.title!='Manuals' else ''),
                 ('publisher',issue.publisher)]
    elif article.type==xlstore.OTHER:
        fields+=[('howpublished',journal.title if journal.title!='Other documents' else ''),
                 ('publisher',issue.publisher)]
    elif article.type==xlstore.MANUSCRIPT:
        fields+=[('howpublished',journal.title if not article.version_of
                  and journal.title!='Unpublished manuscripts' else '')]
    else:
        fields+=[('journal',journal.title),
                 ('volume',issue.volume),
                 ('number',issue.issue),
                 ('pages',pages)]
    if article.type in (xlstore.PROCEEDINGS_ARTICLE,xlstore.PROCEEDINGS):
        fields+=conference_fields(issue,article)
    if article.type in (xlstore.ABSTRACT,xlstore.POSTER,xlstore.SLIDES):
        fields+=[('address',issue.conference_location),
                 ('eventdate',issue.conference_date if ISO_DATES.match(issue.conference_date or '') else '')]
    fields+=[('month',month),
             ('year',pub.year)]
    if article.type in BOOK_LIKE:
        fields.append(('isbn',issue.isbn or identifier(article,'isbn')))
    elif identifier(article,'isbn'):
        fields.append(('isbn',identifier(article,'isbn')))
    fields+=[('url',article.url)]
    if article.doi:
        fields.append(('doi',article.doi))
    notes=[]
    if article.type==xlstore.MANUSCRIPT and article.version_of:
        notes.append('Author manuscript of doi:%s'%article.version_of)
    elif article.type==xlstore.MANUSCRIPT:
        notes.append('Manuscript')
    elif article.type==xlstore.SUPPLEMENT:
        notes.append('Supplementary material to doi:%s'%article.version_of)
    elif article.type==xlstore.ABSTRACT:
        notes.append('Abstract')
    elif article.type==xlstore.PREPRINT and article.version_of:
        notes.append('Preprint; published as doi:%s'%article.version_of)
    for scheme,prefix in (('handle','hdl:'),('urn','')):
        if identifier(article,scheme):
            notes.append(prefix+identifier(article,scheme))
    if article.pdf_title:
        notes.append('Titled {%s} on this copy'%article.pdf_title)
    if notes:
        fields.append(('note','; '.join(notes)))
    # Journal entries always carry journal and doi, as they did before
    keep=('journal','doi')
    return [(k,v) for k,v in fields if k in keep or v not in (None,'')]

ENTRY_TYPES={xlstore.BOOK:'book',xlstore.BOOK_CHAPTER:'incollection',
             xlstore.PROCEEDINGS_ARTICLE:'inproceedings',xlstore.PROCEEDINGS:'proceedings',
             xlstore.PREPRINT:'misc',xlstore.MANUSCRIPT:'unpublished',
             xlstore.PHD_THESIS:'phdthesis',xlstore.MASTERS_THESIS:'mastersthesis',
             xlstore.REPORT:'techreport',xlstore.ABSTRACT:'inproceedings',
             xlstore.LECTURE_NOTES:'misc',xlstore.SUPPLEMENT:'misc',xlstore.POSTER:'misc',
             xlstore.SLIDES:'misc',xlstore.MANUAL:'manual',xlstore.OTHER:'misc'}

def identifier(article,scheme):
    """The value of an entry's identifier in a scheme, such as its report number, or ''"""
    if article.doi or article.id is None or article._store is None:
        return ''
    for row in article._store.db.get_identifiers(article.id):
        if row['scheme']==scheme:
            return row['value']
    return ''
BOOK_LIKE=(xlstore.BOOK,xlstore.BOOK_CHAPTER,xlstore.PROCEEDINGS_ARTICLE,xlstore.PROCEEDINGS)
ISO_DATES=re.compile(r'^\d{4}(-\d{2}){0,2}(/\d{4}(-\d{2}){0,2})?$')

def conference_fields(issue,article):
    """
    The conference, for a paper or volume: address is its place, which
    BibTeX styles print for proceedings, and eventtitle and eventdate are
    biblatex's, which BibTeX ignores.  eventdate must be ISO 8601, so a
    date kept as text is left out.
    """
    booktitle=issue.title if article.type==xlstore.PROCEEDINGS_ARTICLE else article.title
    return [('eventtitle',issue.conference if issue.conference!=booktitle else ''),
            ('address',issue.conference_location),
            ('eventdate',issue.conference_date if ISO_DATES.match(issue.conference_date or '') else '')]

class AsPrinted(object):
    """
    An article whose authors and editors are named as it printed them, so
    that a citation, and its key, don't change when a person is renamed
    or joined to another spelling.  Everything else is the article's.
    """
    def __init__(self,article):
        self._article=article
        store=getattr(article,'_store',None)
        if store is not None and getattr(article,'id',None) is not None:
            self.authors=store.get_printed_people(article,xlstore.AUTHOR)
            self.editors=store.get_printed_people(article,xlstore.EDITOR)
        else:
            self.authors,self.editors=article.authors,article.editors
    def __getattr__(self,name):
        return getattr(self._article,name)

def article_to_bibtex(articles,bibtex_key=BIBTEX_KEY):
    try:
        iterator = iter(articles)
    except TypeError:
        iterator = iter([articles])
    references={}
    for article in iterator:
        article=AsPrinted(article)
        LOG.debug('Adding entry for article %s',article.title)
        bibtexKey=bibkey(article,bibtex_key)
        i=ord('a')-1    
        while bibtexKey in references:
            i+=1
            bibtexKey=bibkey(article,bibtex_key,chr(i))
        ref_items=["  %s={%s}"%(k,v) for k,v in bibtex_fields(article)]
        reference="@%s{%s,\n%s\n}"%(ENTRY_TYPES.get(article.type,'article'),bibtexKey,",\n".join(ref_items))
        references[bibtexKey] = reference.translate(U_T_L)
    return references
