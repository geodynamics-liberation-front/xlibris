from . import LOG
from . import abbrev as xabbrev
from . import client
from . import registry
from . import openalex
from . import doi
from . import search as xsearch
from . import nodoi as xnodoi
from . import duplicates as xduplicates
from . import placeholder as xplaceholder
from . import edit as xedit
from . import pii as xpii
from . import lookup
from . import check as xcheck
from .lookup import dois_for_pii
import os
import shutil
import tempfile
from . import settings
import stat
import traceback
import urllib.parse
from . import scratch
from . import unpaywall
from . import www
import xlibris.tex as xtex
from . import pdf as xpdf
from . import authors as xauthors
from . import xlibris_store as xlstore
from io import StringIO
from collections import defaultdict
from .interaction import PROXY


_interaction = None

# Tags given to every article imported, from 'xlibris import --tag'
import_tags = ()
# The stored filename of each article imported, in order
imported = []

def get_all_articles(dois,metadata):
    LOG.debug("Fetching metadata")
    LOG.debug("doi: %s" % dois)
    if not dois:
        return []
    progress=_interaction.event("Extracting metadata from CrossRef")
    progress.start()
    # Get a unique set of DOIs maintaining the order
    articles=[]
    tot=float(len(dois))
    for n,d in enumerate(dois):
        progress.progress(float(n)/tot)
        try:
            a=registry.get_article_from_doi(d)
            if a==None:
                continue
            if (a.title==None or a.title=='') and metadata['title']:
                LOG.debug('Missing title, applying metadata')
                a.title=metadata['title'][0]
            articles.append(a)
        except Exception:
            LOG.debug("Exception getting metadata for %s\n%s",d,traceback.format_exc())
    progress.progress(1)
    progress.end()

    return articles

def get_titled_articles(title):
    """
    The works found for a title from a PDF's metadata whose titles are
    close to it: CrossRef's, or failing those OpenAlex's or DataCite's
    """
    return lookup.articles_for_title(title,lambda dois: get_all_articles(dois,defaultdict(lambda: [])))

# The most candidates looked up in CrossRef from each source in a PDF
MAX_CANDIDATES=3

def get_article(pdf):
    """
    The article a PDF holds, found from the most trusted source that gives
    one, in this order: a DOI in its metadata, an arXiv identifier on its
    first pages, a DOI there, a PII, and the title in its metadata.  The
    arXiv identifier comes before DOIs on the page: an arXiv preprint may
    print the DOI of the paper it became.  A candidate whose title is on the
    PDF's first pages is taken over any whose title isn't; those are only
    offered, with a warning, when nothing better is found.
    """
    article=None
    try:
        metadata=xpdf.get_metadata_from_pdf(pdf)
        LOG.debug("PDF metadata: %s",metadata)
        first_pages=xpdf.first_pages_text(pdf)
        sources=[
            ('metadata DOI',lambda: list(metadata['doi'])),
            ('arXiv identifier',lambda: [d for d in [registry.arxiv_doi(first_pages)] if d]),
            ('first-page DOI',lambda: xpdf.get_doi_from_pdf(pdf)),
            ('PII',lambda: _pii_dois(list(metadata['pii'])+xpdf.get_pii_from_pdf(pdf))),
        ]
        verified=[]
        unverified=[]
        seen=set()
        for name,candidates in sources:
            dois=[d for d in candidates() if d not in seen][:MAX_CANDIDATES]
            seen.update(dois)
            LOG.debug("%s candidates: %s",name,dois)
            for a in get_all_articles(dois,defaultdict(lambda: [])):
                match,needed=xcheck.title_score(a.title,[(1,first_pages)])
                (verified if match.score>=needed else unverified).append(a)
            if verified:
                break
        if not verified and not unverified and metadata['title']:
            # The search already keeps only titles close to the metadata's
            verified=get_titled_articles(metadata['title'])
        articles=verified or unverified
        LOG.debug("Articles: %s"%articles)

        if not verified and unverified:
            _interaction.write("The title of %s was not found on the first pages of %s; check it.\n"
                               %(' or '.join('doi:%s'%a.doi for a in unverified),pdf))
        if len(articles)==0:
            from . import ocr as xocr
            note=xocr.scan_note(pdf)
            if note:
                _interaction.error(note.strip()+'\n')
            article=_interaction.no_doi(pdf)
        elif len(articles)==1:
            article=_interaction.verify_doi(articles[0])
        else:
            article=_interaction.select_doi(articles,pdf)
        if article==None:
            return None
        LOG.debug("Using DOI: %s"%article.doi)
        _interaction.write("Importing %s as '%s' (doi:%s)\n" %
            (pdf,article.title,article.doi) )
    except Exception:
        # Not Ctrl-C at a prompt, which stops the command
        LOG.exception("Exception processing %s",pdf)
    return article

def _pii_dois(piis):
    """The DOIs of the first few PIIs, without repeats"""
    dois=[]
    for p in list(dict.fromkeys(piis))[:MAX_CANDIDATES]:
        dois.extend(d for d in dois_for_pii(p) if d not in dois)
    return dois

def article_for_doi(doi_number):
    """The article for a DOI given by the user, such as doi:10.1000/x, or None"""
    found=doi.doi_from_string(doi_number)
    if not found:
        _interaction.error("'%s' is not a DOI.\n"%doi_number)
        return None
    article=registry.get_article_from_doi(found[0])
    if article==None:
        _interaction.error("No record of DOI %s was found at CrossRef, DataCite or doi.org.\n"%found[0])
    return article

def import_doi(doi_number):
    LOG.debug("Importing DOI '%s'", doi_number)
    url="https://doi.org/%s" % urllib.parse.quote(doi_number,safe='/')
    import_url(url,doi_number)

def find_doi_in_url(url):
    """
    The DOI in a URL, or of the arXiv identifier or PII in it, if a
    registration agency knows it.  No page is fetched.
    """
    arxiv=registry.arxiv_doi_from_url(url)
    if arxiv:
        return arxiv
    for candidate in doi.doi_candidates_from_url(url):
        if registry.get_article_from_doi(candidate)!=None:
            LOG.debug('Found DOI %s in %s',candidate,url)
            return candidate
    for pii in xpii.pii_from_url(url):
        dois=dois_for_pii(pii)
        if dois:
            LOG.debug('Found DOI %s for PII %s in %s',dois[0],pii,url)
            return dois[0]
    return None

def import_pii(pii):
    """Imports the article with a PII, such as S0031920101002187"""
    LOG.debug("Importing PII '%s'", pii)
    dois=dois_for_pii(pii)
    if len(dois)==0:
        _interaction.error("No DOI found for PII %s, skipping.\n"%pii)
        return
    import_doi(dois[0])

def import_url(url,doi_number=None):
    """
    Imports from a URL: a DOI link, a publisher's page, any page that names
    a DOI, or a PDF.  The DOI is taken from the URL when it contains one, so
    the page itself is only read when it does not.
    """
    LOG.debug("Importing URL '%s'"%url)
    metadata=defaultdict(lambda: [])
    if doi_number==None:
        doi_number=find_doi_in_url(url)
    if doi_number!=None:
        dois=[doi_number]
    else:
        progress=_interaction.event('Reading %s'%url)
        progress.start()
        try:
            kind,value=www.open_url(url,progress)
        except www.PageUnavailable as e:
            progress.end()
            _interaction.error("Unable to read %s, %s.\n"
                "Import it by its DOI, or save the PDF from your browser and import the file.\n"%(e.url,e.reason))
            return
        progress.end()
        if kind=='pdf':
            # A link straight to a PDF: import it as a local file
            try:
                import_file(value)
            finally:
                if os.path.exists(value):
                    os.unlink(value)
            return
        metadata=www.get_metadata(value)
        LOG.debug("Webpage metadata %s'"%metadata)
        dois=metadata['doi']
    LOG.debug("DOIs: %s"%dois)
    articles=get_all_articles(dois,metadata)
    LOG.debug("Articles: %s"%articles)

    if len(articles)==0:
        article=_interaction.no_doi(url)
    elif len(articles)==1:
        article=_interaction.verify_doi(articles[0])
    else:   
        article=_interaction.select_doi(articles,url)
    if article==None:
        _interaction.error("Unable to get article metadata, skipping.\n\n\n")
        return
    import_with_pdf_from_web(article,url)

def import_title(title):
    """Imports an article found by its title, chosen from the best matches"""
    LOG.debug("Importing title '%s'", title)
    articles=lookup.articles_for_title(title,lambda dois: get_all_articles(dois,defaultdict(lambda: [])),
                                       keep_all=True)
    if len(articles)==0:
        _interaction.error("No article found titled '%s', skipping.\n"%title)
        return
    article=_interaction.select_doi(articles,"'%s'"%title)
    if article==None:
        _interaction.error("Unable to get article metadata, skipping.\n\n\n")
        return
    import_with_pdf_from_web(article)

_told_about_email=False

def open_access_pdf(article):
    """An open-access PDF of the article from Unpaywall, or None"""
    global _told_about_email
    if not client.user_email:
        if not _told_about_email:
            _interaction.write("Set user_email in your settings to look for open-access PDFs on Unpaywall.\n")
            _told_about_email=True
        return None
    progress=_interaction.event('Looking for an open-access PDF')
    progress.start()
    try:
        return unpaywall.get_pdf(article.doi,scratch.directory())
    finally:
        progress.end()

def import_with_pdf_from_web(article,url=None):
    """
    Imports an article with an open-access PDF from Unpaywall or, failing
    that, one linked from the DOI's landing page or url.  Without one the
    user is asked for a PDF, which they may download in their browser, or a
    proxy is used.
    """
    doi_url=www.DX_URL % urllib.parse.quote(article.doi,safe='/')
    pdf=open_access_pdf(article)
    if pdf:
        pdfs=[pdf]
    else:
        download_progress=_interaction.event('Looking for the PDF')
        download_progress.start()
        pdfs=www.get_pdf(doi_url,download_progress)
        if len(pdfs) == 0 and url!=None and doi.doi_candidates_from_url(url)[:1]!=[article.doi]:
            pdfs=www.get_pdf(url,download_progress)
        download_progress.end()

    if len(pdfs) == 0:
        pdf = _interaction.no_pdf(url or doi_url, page=url or doi_url)
    elif len(pdfs) == 1:
        pdf = _interaction.verify_pdf(pdfs[0])
    else:
        pdf=_interaction.select_pdf(pdfs,url or doi_url)

    if pdf == PROXY:
        pdf=xplaceholder.make(article)
        pdfs.append(pdf)

    if pdf!=None:
        import_article(article,pdf)
    # Clean up the temporary files, but never a file supplied by the user
    for p in pdfs:
        if os.path.exists(p):
            os.unlink(p)

# A retitled preprint is accepted only with at least this many authors, all
# on its first pages: one surname could be on any paper
RETITLED_MIN_AUTHORS=2

def retitled_preprint(article,result):
    """
    Whether a PDF that doesn't show its record's title may still be the
    record's preprint: a preprint server keeps one DOI for every version,
    and its record takes the newest title.  It may when the DOI is a
    preprint's and all of its authors, at least two, reach their
    thresholds on the PDF's first pages.  result is the check's
    check.Result, or the text of those pages.
    """
    if article.type!=xlstore.PREPRINT or len(article.authors)<RETITLED_MIN_AUTHORS:
        return False
    if isinstance(result,str):
        pages=[(1,result)]
        return all(xcheck.surname_score(a.surname,pages).score>=xcheck.surname_threshold(a.surname)
                   for a in article.authors)
    return all(m.score>=t for s,m,t in result.authors)

def _scan_note(f):
    from . import ocr as xocr
    return xocr.scan_note(f)

def doi_on_first_page(f,doi_number):
    """Whether the first page of a PDF prints exactly this DOI"""
    return doi_number.lower() in [d.lower() for d in doi.doi_from_string(xpdf.first_pages_text(f,pages=1))]

def _checked_article(f,doi_number,pdf_title=None,doi_printed=False):
    """
    The article for a DOI given for a PDF, if the PDF shows its title: its
    score reaches the threshold (see the check module).  A preprint
    retitled after this PDF was posted is accepted with pdf_title, the
    title the PDF prints, when retitled_preprint allows it; that title is
    kept as the article's pdf_title.  The article keeps the check's result
    as check_result.
    """
    article=article_for_doi(doi_number)
    if article==None:
        return None
    result=xcheck.check_pdf(f,article.title,[a.surname for a in article.authors],need_authors=None)
    article.check_result=result
    _interaction.write("Checked %s against doi:%s: %s.\n"%(f,article.doi,result.scores()))
    if result.title_passed:
        return article
    text=result.pages.title_text
    retitled=retitled_preprint(article,result)
    if retitled and pdf_title and lookup.title_printed(pdf_title,text):
        article.pdf_title=pdf_title
        _interaction.write("Accepted a title that differs from the record's.  doi:%s has the title\n"
                           "    '%s'\n"
                           "but %s prints\n"
                           "    '%s'\n"
                           "It is imported as that preprint, retitled after this PDF was posted: the DOI is\n"
                           "a preprint's, and all its authors (%s) are on the PDF's first pages.\n"
                           %(article.doi,article.title,f,pdf_title,', '.join(a.surname for a in article.authors)))
        return article
    printed=doi_on_first_page(f,article.doi)
    if doi_printed and printed:
        _interaction.write("Accepted a PDF that doesn't show the record's title.  doi:%s has the title\n"
                           "    '%s'\n"
                           "which is not on the first pages of %s, but its first page prints\n"
                           "this DOI, and --doi-printed says it is the PDF's own.\n"
                           %(article.doi,article.title,f))
        return article
    _interaction.error("%s does not show the title CrossRef has for doi:%s,\n"
                       "    '%s'\n"
                       "so it was not imported: its best title score is %.2f%s, below the threshold %.2f.\n"
                       "Check the DOI.  (Of its pages, %s.)%s\n"
                       %(f,article.doi,article.title,result.title.score,
                         ' on page %d'%result.title.page if result.title.page else '',
                         result.title_threshold,result.pages.describe(),result.exact_title_note()+_scan_note(f)))
    if doi_printed:
        _interaction.error("--doi-printed was given, but its first page does not print doi:%s.\n"%article.doi)
    elif printed:
        _interaction.error("Its first page prints this DOI, though.  If it is printed as the PDF's own DOI,\n"
                           "with the journal or book (in a header, footer or on a cover page), and not\n"
                           "as a work the PDF cites, import it again with --doi-printed.\n")
    if retitled and pdf_title:
        _interaction.error("The title given with --pdf-title, '%s', is not on its first pages either.\n"
                           "Give it exactly as printed, of at least three words.\n"%pdf_title)
    elif retitled:
        _interaction.error("The DOI is a preprint's and all its authors are on the PDF's first pages, so the\n"
                           "preprint may have been retitled after this PDF was posted.  If the PDF prints a\n"
                           "different title for this same preprint, give that title with --pdf-title.\n")
    elif pdf_title:
        _interaction.error("--pdf-title is only for a preprint whose authors, at least %d, are all on the\n"
                           "PDF's first pages; this one is not.\n"%RETITLED_MIN_AUTHORS)
    return None

def record_check(article):
    """
    Records the scores and settings an article was imported with, when the
    thresholds or pages read were not the defaults
    """
    result=getattr(article,'check_result',None)
    if result is None or result.options.is_default():
        return
    import datetime
    import json
    settings.settings.store.db.add_check_setting(
        article.id,datetime.datetime.now().isoformat(timespec='seconds'),result.options.describe(),
        json.dumps(result.as_dict()))

def import_manuscript(f,published_doi):
    """
    Imports a PDF of an author's manuscript of a published paper: an entry
    of its own, with no DOI, that records the published paper's DOI
    """
    LOG.debug("Importing '%s' as a manuscript of %s",f,published_doi)
    article=_checked_article(f,published_doi)
    if article==None:
        return
    if article.type in (xlstore.PREPRINT,xlstore.MANUSCRIPT):
        _interaction.error("doi:%s is itself a %s, not a published paper, so %s was not imported.\n"
                           %(article.doi,article.type,f))
        return
    article.version_of=article.doi
    article.doi=None
    article.type=xlstore.MANUSCRIPT
    import_article(article,f)

def import_file(f,doi_number=None,pdf_title=None,doi_printed=False):
    """
    Imports a PDF, finding its DOI in the PDF or, given doi_number, using
    that instead.  pdf_title is the title the PDF prints, for a preprint
    retitled since: see _checked_article.
    """
    LOG.debug("Importing file '%s'",f)
    if doi_number!=None:
        article=_checked_article(f,doi_number,pdf_title,doi_printed)
        if article==None:
            return
    else:
        article=get_article(f)
    if article==None:
        _interaction.error("Unable to get article metadata, skipping.\n\n\n")
        return
    import_article(article,f)

def import_article(article,f,check_duplicate=True,import_published=True):
    """
    Stores an article with its PDF, f, and tags it.  Returns the entry.
    When f is the same file as one already in the library: if that entry is
    this article, it is only tagged and returned; if it is another, nothing
    is imported or tagged, and None is returned.  import_published: also
    import the published version of a preprint or manuscript.
    """
    store=settings.settings.store
    if check_duplicate:
        existing=xnodoi.find_duplicate(f)
        if existing is not None:
            if xduplicates.same_entry(existing,article):
                xnodoi._tag_existing(existing,f)
                return existing
            hint=("xlibris set-doi gives that entry the DOI, if it is this paper"
                  if xnodoi.is_nodoi(existing) and article.doi else
                  "xlibris duplicates lists the files the library holds twice")
            _interaction.error("%s is the same file as %s, already in the library as %s, so it was not "
                               "imported as %s, and nothing was tagged.  %s.\n"
                               %(f,existing.filename,xduplicates.describe(existing),
                                 xduplicates.describe(article),hint))
            return None
    if article.doi:
        # DOIs are the same in any case: an entry keeps the form it has
        same=store.get_article_by_doi(article.doi)
        if same is not None and same.doi!=article.doi:
            LOG.debug('%s is in the library as %s',article.doi,same.doi)
            article.doi=same.doi
    if article.type==xlstore.PREPRINT and not article.version_of:
        # Many arXiv records don't name the paper; OpenAlex may know it
        article.version_of=openalex.published_doi(article)
    
    # Check for journal abbreviation
    LOG.debug("Looking for journal using ISSNs %s"%list(article.issue.journal.issn.values()))
    store_journal=store.get_journal_from_issn(list(article.issue.journal.issn.values()))
    if not store_journal:
        # Journals without an ISSN, such as books outside a series
        store_journal=store.get_journal_by_title(article.issue.journal.title)
    if store_journal: 
        LOG.debug('Found journal "%s"'%store_journal.title)
        article.issue.journal=store_journal
    journal=article.issue.journal
    if not journal.abbreviation:
        # A settings file may give its own rule
        own_rule=getattr(settings.settings,'abbreviate_journal',None)
        if own_rule:
            journal.abbreviation=own_rule(journal.title)
        else:
            # Unlike other journals', so filenames tell them apart
            taken=[j['abbreviation'] for j in store.db.get_all_journal()]
            journal.abbreviation=xabbrev.abbreviate(journal.title,taken)
        _interaction.write('Abbreviated "%s" as %s (xlibris edit FILE abbreviation=... changes it)\n'
                           %(journal.title,journal.abbreviation))
    
    if article.doi and getattr(settings.settings,'orcids_from_openalex',True) \
            and any(not getattr(a,'orcid',None) for a in article.authors):
        openalex.orcids_for(article)
    for person,pid,why in store.proposed_people(article):
        confirm_person(store,person,pid,why)
    ext=os.path.splitext(f)[1]
    filename=settings.settings.format_filename(xlstore.FilenameView(article))+ext
    LOG.debug("Formated filename: %s",filename)
    dest=os.path.abspath(os.path.join(settings.settings.doc_dir,filename))
    LOG.debug("Destination: %s",dest)
    article.filename=filename
    store_with_pdf(store,article,f,dest,settings.settings.move_file)
    xsearch.store_text(article)
    record_check(article)
    # The paper's placeholder, if it has one, now shows this version
    xplaceholder.refresh_for(article,_interaction)
    # A wanted paper, now held, is wanted no longer
    if (store.db.get_wanted_urls(article.id) or store.db.get_wanted_note(article.id)) \
            and not xplaceholder.is_placeholder(article):
        store.db.del_wanted(article.id)
    for name in import_tags:
        store.tag_article(article,xlstore.Tag(name))
    imported.append(filename)
    tagged=" tagged %s"%', '.join(import_tags) if import_tags else ''
    _interaction.write("Stored as %s%s\n"%(dest,tagged))
    if article.version_of and import_published:
        import_published_version(article)
    _interaction.write("Import complete.\n\n\n")
    return article

def confirm_person(store,person,pid,why):
    """
    Asks whether an author whom nobody in the library has the exact name or
    ORCID of is the person pid, whose name it may be (XLibrisStore.
    proposed_people).  Yes places them with that person, as the operator's
    decision; no, or nobody at the terminal to say, makes a new person,
    whom lint lists beside the other.
    """
    name='%s, %s'%(person.surname,person.given_name)
    them=xauthors.handle(store,pid)
    count,some=xauthors.papers_of(store,pid)
    reason=('the same name written differently' if why=='written' else
            'a similar name, and they have published with its other authors')
    papers=('no papers' if not count else '%d paper%s: %s%s'%(count,'' if count==1 else 's',', '.join(some),
                                                            ', ...' if count>len(some) else ''))
    _interaction.write("%s on this paper may be %s, already in the library: %s.\n  %s has %s\n"
                       %(name,them,reason,them,papers))
    confirm=getattr(_interaction,'confirm',None)
    answer=confirm("  Is %s %s? [y/n] "%(name,them)) if confirm else None
    if answer:
        person.id,person._store,person._placed_by=pid,store,'operator'
        _interaction.write("  %s is taken as %s.\n"%(name,them))
    else:
        _interaction.write("  %s is a new person%s; xlibris lint lists them beside %s.\n"
                           %(name,'' if answer is False else ' (nobody at a terminal to ask)',them))

def import_published_version(version):
    """
    Imports the published paper a preprint or manuscript is a version of,
    with the same tags, unless it is in the library already, when it is
    only tagged.  Its PDF is looked for without asking: open access, then
    the publisher's page; failing both, a placeholder PDF stands in.
    """
    store=settings.settings.store
    published_doi=version.version_of
    existing=store.get_article_by_doi(published_doi)
    if existing!=None:
        for name in import_tags:
            store.tag_article(existing,xlstore.Tag(name))
        _interaction.write("The published version, doi:%s, is already in the library as %s\n"
                           %(published_doi,existing.filename))
        return
    published=registry.get_article_from_doi(published_doi)
    if published==None and version.type==xlstore.PREPRINT and version.doi:
        # The record names a DOI no agency knows; OpenAlex may know the paper
        other=openalex.published_doi(version)
        if other and other.lower()!=published_doi.lower():
            LOG.debug('OpenAlex gives %s for %s, whose record names %s',other,version.doi,published_doi)
            existing=store.get_article_by_doi(other)
            if existing==None:
                published_doi=other
                published=registry.get_article_from_doi(other)
    if published==None or published.type in (xlstore.PREPRINT,xlstore.MANUSCRIPT):
        _interaction.write("The published version, doi:%s, was not found, so only the %s was imported.\n"
                           %(published_doi,version.type))
        return
    _interaction.write("Also importing the published version, doi:%s\n"%published_doi)
    pdfs=published_pdfs(published)
    pdf=pdfs[0] if pdfs else None
    why=not_the_published_pdf(pdf,version) if pdf else None
    if pdf==None or why:
        pdf=xplaceholder.make(published)
        pdfs.append(pdf)
        if why:
            # Open-access sources often point at the repository's copy
            _interaction.write("The PDF found for it is not the published paper: %s, so a "
                               "placeholder PDF stands in.\n"%why)
        else:
            _interaction.write("No PDF of it could be downloaded, so a placeholder PDF stands in.\n")
    try:
        import_article(published,pdf)
    finally:
        for p in pdfs:
            if os.path.exists(p):
                os.unlink(p)

def not_the_published_pdf(pdf,version):
    """
    Why a PDF downloaded as the published paper of version, a preprint or
    manuscript in the library, is not it, or None: it is the same file as
    version's or another entry's, or it looks like a preprint.
    """
    existing=xnodoi.find_duplicate(pdf)
    if existing is not None:
        if existing.id==version.id:
            return 'it is the same file as the %s, %s'%(version.type,version.filename)
        return 'it is the same file as %s'%existing.filename
    marks=xpdf.preprint_marks(pdf,version.doi)
    if marks:
        return 'it has %s on its first page'%marks
    return None

def published_pdfs(article):
    """Temporary PDFs of an article found without asking: open access, then its DOI's page"""
    pdf=open_access_pdf(article)
    if pdf:
        return [pdf]
    progress=_interaction.event('Looking for the PDF')
    progress.start()
    try:
        return www.get_pdf(www.DX_URL%urllib.parse.quote(article.doi,safe='/'),progress)
    finally:
        progress.end()

def remove_unused_file(store,filename):
    """Removes a file from the library's documents when no entry names it"""
    if store.db.get_article_by_filename(filename) is not None:
        return
    path=os.path.join(settings.settings.doc_dir,filename)
    if os.path.isfile(path):
        os.remove(path)
        _interaction.write("Removed %s, the entry's file before it was renamed\n"%filename)

def store_with_pdf(store,article,f,dest,move_file=False):
    """
    Saves the article and puts its PDF in the library, both or neither:
    an import that fails leaves no PDF, journal or author behind.  The
    original is only removed, for move_file, once both are done.
    """
    existed=os.path.exists(dest)
    # An entry imported again may be renamed: its old file goes once the new is in
    row=store.existing_row(article)
    old=row['filename'] if row is not None else None
    # Copied beside its final name first, so that a failed copy, or a
    # failure to save, never touches a PDF already there
    tmp=tempfile.NamedTemporaryFile(dir=os.path.dirname(dest),prefix='.importing-',
                                    suffix=os.path.splitext(dest)[1],delete=False)
    tmp.close()
    placed=False
    try:
        shutil.copyfile(f,tmp.name)
        os.chmod(tmp.name,stat.S_IRUSR|stat.S_IWUSR|stat.S_IRGRP|stat.S_IROTH)
        with store.db.transaction():
            store.store_article(article)
            LOG.debug("Placing %s at %s",f,dest)
            os.replace(tmp.name,dest)
            placed=True
    except BaseException:
        if os.path.exists(tmp.name):
            os.remove(tmp.name)
        # Saving failed after the PDF was put in place
        if placed and not existed and os.path.exists(dest):
            os.remove(dest)
        raise
    if old and old!=article.filename:
        remove_unused_file(store,old)
    if move_file and os.path.abspath(f)!=dest:
        LOG.debug("Removing the original %s",f)
        os.remove(f)

def bibtex(filenames,bibtex_key):
    LOG.debug("Generate BIBTex")
    b=StringIO()
    articles=[]
    for filename in filenames:
        article=settings.settings.store.get_article_by_filename(filename)
        if article!=None:
            articles.append(article)
        else:
            _interaction.error("Article not found : %s" % filename)
    references=xtex.article_to_bibtex(articles,bibtex_key=bibtex_key)
    keys=sorted(references.keys())
    for k in keys:
        try:
            b.write(references[k])
        except UnicodeEncodeError:
            LOG.exception("BibTeX Key : %s",k)
        b.write('\n')
    return b.getvalue()

def tag(filenames,tags):
    for filename in filenames:
        article=settings.settings.store.get_article_by_filename(filename)
        if article != None:
            for name in tags:
                t=xlstore.Tag(name)
                settings.settings.store.tag_article(article,t)
        else:
            _interaction.error('Unable to find article for file %s' 
                % os.path.basename(filename))

def untag(filenames,tags=[]):
    """Removes the tags from the articles, or all their tags if none are named"""
    store=settings.settings.store
    ts=[]
    for name in tags:
        tag=store.get_tag_by_name(name)
        if tag==None:
            # Not None: that would remove every tag
            _interaction.error('There is no tag %s' % name)
        else:
            ts.append(tag)
    if tags and not ts:
        return
    for filename in filenames:
        article=store.get_article_by_filename(filename)
        if article != None:
            with store.db.transaction():
                if tags:
                    for t in ts:
                        store.untag_article(article,t)
                else:
                    store.untag_article(article)
        else:
            _interaction.error('Unable to find article for file %s' 
                % os.path.basename(filename))

def remove(filenames):
    for filename in filenames:
        article=settings.settings.store.get_article_by_filename(filename)
        if article != None:
            filename=os.path.abspath(os.path.join(settings.settings.doc_dir,article.filename))
            # remove the article from the database
            with settings.settings.store.db.transaction():
                settings.settings.store.remove_article(article)
            xsearch.remove_text(article.id)
            # remove the article from the filesystem
            os.remove(filename)
            # The paper's placeholder, if it showed this version, no longer can
            xplaceholder.refresh_for(article,_interaction)
        else:
            _interaction.error('Unable to find article for file %s' 
                % os.path.basename(filename))

def edit(filename,assignments=None):
    """
    Edits an article's fields: from 'field=value' assignments, or in an
    editor when there are none.  See the edit module for what each changes.
    """
    store=settings.settings.store
    article=store.get_article_by_filename(filename)
    if article==None:
        _interaction.error('Unable to find article for file %s\n' % os.path.basename(filename))
        return False
    try:
        if assignments:
            values=xedit.parse_assignments(assignments)
        else:
            values=xedit.parse_form(_interaction.edit_text(xedit.form(article)))
        changed=xedit.changes(article,values)
    except xedit.EditError as e:
        _interaction.error('Not changed: %s.\n' % e)
        return False
    if not changed:
        _interaction.write('No changes.\n')
        return True
    for message in xedit.apply(store,settings.settings,article,changed):
        _interaction.write(message+'.\n')
    return True

MOUNT_RECORD=os.path.join('~','.xlibrismount')

def _mount_record():
    return os.path.expanduser(MOUNT_RECORD)

def agent_guidance():
    """
    Instructions for an agent using xlibris, followed by this library's
    details, including its tags so that the agent can reuse them
    """
    from importlib import resources
    import xlibris
    text=resources.files(__package__).joinpath('agent_guidance.md').read_text(encoding='utf-8')
    s=settings.settings
    lines=['','## This library','',
           '- xlibris %s'%xlibris.__version__,
           '- Library folder: %s'%s.xlibris_dir]
    where=mounted_at()
    if where and os.path.ismount(where):
        lines.append('- Mounted at %s'%where)
    else:
        from . import service as xlservice
        if xlservice.installed():
            lines.append('- Not mounted.  The xlibris service mounts it, so tell the operator '
                         'rather than mounting it yourself.')
        else:
            lines.append('- Not mounted.  Ask the operator to mount it.')
    db=s.store.db
    tags=sorted((t['name'],len(db.get_article_from_tag(t['id']))) for t in db.get_all_tag())
    lines+=['','Existing tags (papers):','']
    if tags:
        lines+=['- %s (%d)'%t for t in tags]
    else:
        lines.append('- none yet')
    return text+'\n'.join(lines)+'\n'

def mounted_at():
    """Where xlibris was last mounted, or None"""
    try:
        with open(_mount_record()) as f:
            return f.read().strip() or None
    except OSError:
        return None

def mount(mountpoint,foreground=False,debug=False,options=()):
    """Mounts the library; True on success or if it already was"""
    # Imported here so that only mounting needs FUSE installed
    try:
        from . import xlibris_fs as xlfs
    except (ImportError, OSError) as e:
        print("Mounting needs mfusepy and the FUSE library (fuse3): %s" % e)
        return False
    LOG.debug("Mount filesystem at %s", mountpoint)
    try:
        if not xlfs.mount(settings.settings.store, settings.settings, mountpoint,
                          foreground=foreground, debug=debug, options=options,
                          record=_mount_record()):
            print("xlibris is already mounted at %s" % mountpoint)
            # In the foreground, as under the service, this process was to
            # serve the library; another one is, so this is a failure
            if foreground or debug:
                return False
    except xlfs.MountError as e:
        print(e)
        return False
    return True

def unmount(mountpoint=None,lazy=False):
    """
    Unmounts the library; True on success or if it wasn't mounted.  lazy
    detaches it even while it is in use.
    """
    try:
        from . import xlibris_fs as xlfs
    except (ImportError, OSError) as e:
        print("Unmounting needs mfusepy and the FUSE library (fuse3): %s" % e)
        return False
    mountpoint=os.path.abspath(mountpoint or mounted_at() or settings.settings.mountpoint_dir)
    if xlfs.state(mountpoint) in ('mounted','stale'):
        try:
            xlfs.unmount(mountpoint,lazy=lazy)
        except xlfs.MountError as e:
            print(e)
            return False
    else:
        print("xlibris is not mounted at %s" % mountpoint)
    record=mounted_at()
    if record==mountpoint:
        open(_mount_record(),'w').close()
    return True

def setup(rc):
    settings.write_default(rc)
    # prompt to edit settings file
    _interaction.edit_file(rc)

    # Get create the directories
    settings.create_dirs(rc)
    # Check the newly created settings
    try:
        settings.check(rc)
        return 0
    except settings.SettingsException as e:
        print_setting_exception(e)
        return 2

def check(rc):
    try:
        defaulted=settings.check(rc)
        if defaulted:
            _interaction.write("Using the defaults for settings your file doesn't set: %s\n"
                               % ', '.join(defaulted))
        _interaction.write("All settings look ok.\n")
        return 0
    except settings.SettingsException as e:
        print_setting_exception(e)
        return 2

def print_setting_exception(e):
    _interaction.error("Encountered problems with setting file %s:\n"%e.value)
    for p in e.problems:
        _interaction.error('\t%s' % p)
    _interaction.error("Please correct the problems or run 'setup' to start with the default settings")
