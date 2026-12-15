import re
from importlib import resources
import pickle as pickle
from unidecode import unidecode
from . import LOG

U_T_L=pickle.loads(resources.files(__package__).joinpath("utl.p").read_bytes())
MONTHS=['jan','feb','mar','apr','may','jun','jul','aug','sep','oct','nov','dec']

BIBTEX_KEY='{article.authors[0].surname}{article.earliest_publication.year:04d}{iter}'
def bibkey(article,bibtex_key=BIBTEX_KEY,iter=''):
    try:
        key=bibtex_key.format(article=article,iter=iter)
    except IndexError:
        # No authors: use the first word of the title and the year
        words=re.findall(r'\w+',unidecode(article.title)) or ['anonymous']
        key='%s%s%s'%(words[0],article.get_earliest_publication().year,iter)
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
def article_to_bibtex(articles,bibtex_key=BIBTEX_KEY):
    try:
        iterator = iter(articles)
    except TypeError:
        iterator = iter([articles])
    references={}
    for article in iterator:
        LOG.debug('Adding entry for article %s',article.title)
        pub=article.get_earliest_publication()
        bibtexKey=bibkey(article,bibtex_key)
        i=ord('a')-1    
        while bibtexKey in references:
            i+=1
            bibtexKey=bibkey(article,bibtex_key,chr(i))
        ref_items=[]
        ref_items.append("  title={{%s}}" % article.title)

        authors=" and ".join(
            ["{author.surname}, {author.given_name}".format(author=a) 
             for a in article.authors] )
        if authors:
            ref_items.append("  author={%s}" % authors)
        ref_items.append("  journal={%s}" % article.issue.journal.title)

        volume = article.issue.volume
        if volume != None and volume != '':
            ref_items.append("  volume={%s}" % volume)

        number = article.issue.issue
        if number != None and number != '':
            ref_items.append("  number={%s}" % number)

        first_page=article.first_page
        last_page=article.last_page
        if first_page != None and first_page != '':
            if last_page != None and last_page !='':
                ref_items.append("  pages={%s--%s}" % (first_page,last_page))
            else:
                ref_items.append("  pages={%s}" % first_page)

        if pub.month != None and pub.month != '':
            month=pub.month
            try:
               month=MONTHS[int(month)-1]
            except:
               LOG.warning("Couldn't turn month '%s' into an int",pub.month)
            ref_items.append("  month={%s}" % month)
        if pub.year != None and pub.year != '':
            ref_items.append("  year={%s}" % pub.year)

        if article.url != None and article.url != '':
            ref_items.append("  url={%s}" % article.url)

        ref_items.append("  doi={%s}" % article.doi)

        reference="@article{%s,\n%s\n}"%(bibtexKey,",\n".join(ref_items))

        references[bibtexKey] = reference.translate(U_T_L)
    return references                   
