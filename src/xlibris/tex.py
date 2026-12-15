import re
from importlib import resources
import pickle as pickle
from unidecode import unidecode
from . import LOG
from . import xlibris_store as xlstore

U_T_L=pickle.loads(resources.files(__package__).joinpath("utl.p").read_bytes())
MONTHS=['jan','feb','mar','apr','may','jun','jul','aug','sep','oct','nov','dec']

BIBTEX_KEY='{article.authors[0].surname}{article.earliest_publication.year:04d}{iter}'
def bibkey(article,bibtex_key=BIBTEX_KEY,iter=''):
    try:
        key=bibtex_key.format(article=article,iter=iter)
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
    elif article.type==xlstore.BOOK:
        fields+=[('series',series),
                 ('volume',issue.volume),
                 ('publisher',issue.publisher)]
    else:
        fields+=[('journal',journal.title),
                 ('volume',issue.volume),
                 ('number',issue.issue),
                 ('pages',pages)]
    fields+=[('month',month),
             ('year',pub.year)]
    if article.type in (xlstore.BOOK,xlstore.BOOK_CHAPTER,xlstore.PROCEEDINGS_ARTICLE):
        fields.append(('isbn',issue.isbn))
    fields+=[('url',article.url),
             ('doi',article.doi)]
    # Journal entries always carry journal and doi, as they did before
    keep=('journal','doi')
    return [(k,v) for k,v in fields if k in keep or v not in (None,'')]

ENTRY_TYPES={xlstore.BOOK:'book',xlstore.BOOK_CHAPTER:'incollection',
             xlstore.PROCEEDINGS_ARTICLE:'inproceedings'}

def article_to_bibtex(articles,bibtex_key=BIBTEX_KEY):
    try:
        iterator = iter(articles)
    except TypeError:
        iterator = iter([articles])
    references={}
    for article in iterator:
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
