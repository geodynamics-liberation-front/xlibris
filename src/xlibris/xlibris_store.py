# vim: set fileencoding=utf-8 :
import sqlite3
import time
from .lazy_collections import LazyMap,LazyList
from . import LOG

"""
Class Diagram : http://yuml.me/edit/173cefd2


[Article|doi;title;url;filename]
[Issue|volume;issue]
[Publication|media_type;year;month;day]
[Issue_Publication]
[Article_Publication]
[Journal|title;abbreviation]
[ISSN|media_type;number]
[Tag|name]
[Issue_publication]->[Publication]
[Article_publication]->[Publication]
[Author|given_name;surname]
[Article]issues-issue[Issue]
[Article]tags-articles[Tag]
[Article]authors-articles[Author]
[Article]publications-[Article_publication]
[Issue]journal-issues[Journal]
[Issue]publications-[Issue_publication]
[Journal]issn-[ISSN]
"""

# Article types
JOURNAL_ARTICLE='journal-article'
BOOK_CHAPTER='book-chapter'
BOOK='book'
PROCEEDINGS_ARTICLE='proceedings-article'
PROCEEDINGS='proceedings'
# Versions of a published paper: a preprint has a DOI of its own, from a
# preprint server; an author's manuscript has none.  Both record the
# published paper's DOI in version_of.
PREPRINT='preprint'
MANUSCRIPT='manuscript'
# Documents without a DOI (see nodoi): these, and books, chapters, journal
# articles and manuscripts imported without one
PHD_THESIS='phd-thesis'
MASTERS_THESIS='masters-thesis'
ABSTRACT='abstract'
REPORT='report'
LECTURE_NOTES='lecture-notes'
SUPPLEMENT='supplement'
# What stands for the DOI in the stored name of an entry without one
NO_DOI='nodoi'

# Roles a person has in an article
AUTHOR='author'
EDITOR='editor'

class ISSNDict(dict):
    def __init__(self, *args, **kw):
        d=dict(*args, **kw)
        for k,v in d.items():
            self[k]=v

    def __setitem__(self,key,value):
            try:
                value=value.replace('-','')
            except: 
                pass
            dict.__setitem__(self,key,value)

class Journal(object):
    def __init__(self,title,abbreviation,id=None,store=None):
        self.id=id
        self._store=store
        self.title=title
        self.abbreviation=abbreviation
        self._issn=None
        self._issues=None

    def __getattr__(self,name):
        if name=='issn':
            if not self._issn:
                if self._store:
                    self._issn=self._store.get_issn_from_journal(self)
                else:
                    self._issn=ISSNDict()
            return self._issn
        elif name=='issues':
            if not self._issues:
                if self._store:
                    self._issues=self._store.get_issue_from_journal(self)
                else:
                    self._issues=[]
            return self._issues
        raise AttributeError(name)

    def __setattr__(self,name,value):
        if name=='issues':
            self._issues=value
        else: 
            object.__setattr__(self,name,value)

    def __str__(self):
        return "XLibrisJournal(%s)" % self.title

class Issue(object):
    """
    An issue of a journal, or a book.  For a book, title is the book's
    title and the journal is its series, or the book itself when it is not
    in one.
    """
    def __init__(self,volume,issue,id=None,store=None,title='',publisher='',isbn='',
                 conference='',conference_location='',conference_date=''):
        self.id=id
        self._store=store
        self.volume=volume
        self.issue=issue
        self.title=title
        self.publisher=publisher
        self.isbn=isbn
        # For a proceedings volume: the conference's name, place and dates
        self.conference=conference
        self.conference_location=conference_location
        self.conference_date=conference_date
        self._journal=None
        self._articles=None
        self._publications=None

    def add_publication(self,pub):
        if not self._publications:
            self._load_publications()
        self._publications[pub.media_type]=pub

    def _load_publications(self):
        if not self._publications:
            if self._store:
                self._publications=self._store.get_issues_publication_from_issue(self)
            else:
                self._publications={}

    def __getattr__(self,name):
        if name=='publications':
            if not self._publications:
                self._load_publications()
            return self._publications
        elif name=='journal':
            if not self._journal:
                self._journal=self._store.get_journal_from_issue(self)
            return self._journal
        elif name=='articles':
            if not self._articles:
                self._articles=self._store.get_article_from_issue(self)
            return self._articles
        raise AttributeError(name)

    def __setattr__(self,name,value):
        if name=='journal':
            self._journal=value
        else: 
            object.__setattr__(self,name,value)

    def __str__(self):
        return "XLibrisIssue(vol %s, issue %s)" % (self.volume, self.issue)

class Article(object):
    def __init__(self,doi,title,url,filename,first_page,last_page,id=None,store=None,type=JOURNAL_ARTICLE,
                 version_of=None,pdf_title=None):
        self.id=id
        self._store=store
        self.type=type
        self.version_of=version_of
        self.pdf_title=pdf_title
        self.doi=doi
        self.title=title
        self.url=url
        self.filename=filename
        self.first_page=first_page
        self.last_page=last_page
        self._tags=None
        self._authors=None
        self._editors=None
        self._issue=None
        self._publications=None

    def add_publication(self,pub):
        if not self._publications:
            self._load_publications()
        self._publications[pub.media_type]=pub

    def get_publication_year(self):
        if 'print' in self.publications:
            year=self.publications['print'].year
        elif 'print' in self.issue.publications:
            year=self.issue.publications['print'].year
        else:
            year=sorted([p.year for p in list(self.issue.publications.values())]+
                        [p.year for p in list(self.publications.values())])[0]
        return year

    def get_earliest_publication(self):
        if not self._publications:
            self._load_publications()
        sorted_pub=sorted(list(self._publications.values()),key=lambda p: p.time())
        return sorted_pub[0]

    def _load_publications(self):
        if not self._publications:
            if self._store:
                self._publications=self._store.get_article_publication_from_article(self)
            else:
                self._publications={}

    def __getattr__(self,name):
        if name=='publications':
            if not self._publications:
                self._load_publications()
            return self._publications
        elif name=='authors':
            # An empty list is an article without authors, not one to load
            if self._authors is None:
                if self._store:
                    self._authors=self._store.get_author_from_article(self,AUTHOR)
                else:
                    self._authors=[]
            return self._authors
        elif name=='editors':
            if self._editors is None:
                if self._store and self.id!=None:
                    self._editors=self._store.get_author_from_article(self,EDITOR)
                else:
                    self._editors=[]
            return self._editors
        elif name=='tags':
            if not self._tags:
                self._tags=self._store.get_tag_from_article(self)
            return self._tags
        elif name=='issue':
            if not self._issue and self._store:
#                if self._store:
                self._issue=self._store.get_issue_from_article(self)
#            else:
#                return None
            return self._issue
        elif name=='earliest_publication':
            return self.get_earliest_publication()
        raise AttributeError(name)

    def __setattr__(self,name,value):
        if name=='issue':
            self._issue=value
        else: 
            object.__setattr__(self,name,value)

    def __str__(self):
        if self.doi is None and self.version_of:
            return "XLibrisArticle('%s', %s of doi:%s)" % (self.title, self.type, self.version_of)
        return "XLibrisArticle('%s', doi:%s)" % (self.title, self.doi)


class FilenameView(object):
    """
    An article as format_filename sees it.  Settings files name PDFs after
    the DOI, so an article without one, an author's manuscript, is shown
    with 'manuscript-of-' and the published paper's DOI in its place.
    """
    def __init__(self,article):
        object.__setattr__(self,'_article',article)

    def __getattr__(self,name):
        if name=='doi':
            return filename_doi(self._article)
        if name=='issue' and getattr(self._article,'nodoi_key',None):
            return _KindIssue(self._article)
        return getattr(self._article,name)


class _KindIssue(object):
    """
    The issue of an entry without a DOI, as format_filename sees it: its
    journal's abbreviation is the kind of document, such as PhD or Report
    """
    def __init__(self,article):
        self._article_issue=article.issue
        self.journal=type('Kind',(),{'title':article.issue.journal.title,
                                     'abbreviation':KIND_LABELS.get(article.type,'Doc')})()

    def __getattr__(self,name):
        return getattr(self._article_issue,name)


# How the kind of a document without a DOI shows in its stored name
KIND_LABELS={PHD_THESIS:'PhD',MASTERS_THESIS:'MSc',ABSTRACT:'Abstract',REPORT:'Report',
             BOOK_CHAPTER:'Chapter',LECTURE_NOTES:'Notes',JOURNAL_ARTICLE:'Article',
             MANUSCRIPT:'Manuscript',SUPPLEMENT:'Supplement',BOOK:'Book'}


def filename_doi(article):
    """What stands for an article's DOI in its filename"""
    if article.doi:
        return article.doi
    if getattr(article,'nodoi_key',None):
        return '%s-%s'%(NO_DOI,article.nodoi_key)
    if article.version_of:
        return '%s-of-%s'%(article.type,article.version_of)
    raise ValueError('%s has neither a DOI nor a published version'%article)

class Author(object):
    def __init__(self,given_name,surname,id=None,store=None):
        self.id=id
        self._store=store
        self.given_name=given_name
        self.surname=surname
        self._articles=None

    def __getattr__(self,name):
        if name=='articles':
            if not self._articles:
                self._articles=self._store.get_article_from_author(self)
            return self._articles
        raise AttributeError(name)

    def __hash__(self):
        return self.surname.__hash__() + self.given_name.__hash__()
    
    def __eq__(self,other):
        return self.__hash__()==other.__hash__()

    def __ne__(self,other):
        return self.__hash__()!=other.__hash__()

    def __lt__(self,other):
        return self.__hash__()<other.__hash__()

    def __str__(self):
        return "XLibrisAuthor(%s, %s)" % (self.surname, self.given_name)

class Publication(object):
    def __init__(self,media_type,year,month,day,id=None):
        self.id=id
        self.media_type=media_type
        self.year=year
        self.month=month
        self.day=day

    def time(self):
        day=1 if self.day==None or self.day=='' else self.day
        month=1 if self.month==None or self.month=='' else self.month
        year=1 if self.year==None or self.year=='' else self.year
        return time.mktime(time.strptime("%s %s %s"%(day,month,year),"%d %m %Y"))

    def __str__(self):
        return "XLibrisPublication(%s: %s-%s-%s)" % (self.media_type, self.year, self.month, self.day)

class Tag(object):
    def __init__(self,name,id=None,store=None):
        self.id=id
        self._store=store
        self.name=name
        self._articles=None

    def __getattr__(self,name):
        if name=='articles':
            if not self._articles:
                self._articles=self._store.get_article_from_tag(self)
            return self._articles
        raise AttributeError(name)

    def __str__(self):
        return "XLibrisTag(%s)" % self.name

    
class XLibrisStore(object):
    def __init__(self,xlibris_db):
        self.db=xlibris_db

    def __str__(self):
        return "XLibrisStore(%s)" % self.db

#
# Issue methods
#
    def get_issue(self,id):
        return self.issue_from_row(self.db.get_issue(id))
    def get_issue_from_journal(self,journal):
        return LazyList(self.get_issue,[r['id'] for r in self.db.get_issue_from_journal(journal.id)])
    def get_issue_from_issue_publication(self,publication):
        return self.issue_from_row(self.db.get_issue_from_issue_publication(publication.id))
    def get_issue_from_article(self,article):
        return self.issue_from_row(self.db.get_issue_from_article(article.id))
    def issue_from_row(self,row):
        if row==None: return None
        return Issue(row['volume'], row['issue'], id=row['id'], store=self,
                     title=row['title'] or '', publisher=row['publisher'] or '', isbn=row['isbn'] or '',
                     conference=row['conference'] or '', conference_location=row['conference_location'] or '',
                     conference_date=row['conference_date'] or '')
    def store_issue(self,issue):
        # Update the journal
        self.store_journal(issue.journal)
        # Update the issue
        if issue.id == None:
            LOG.debug('Looking for existing Issue with volume:%s issue:%s title:%s',issue.volume,issue.issue,issue.title)
            issue_row=self.db.get_issue_from_journal_by_issue_vol(issue.journal.id,issue.volume,issue.issue,issue.title)
            if issue_row:
                issue.id=issue_row['id']
                issue._store=self
                LOG.debug('Found Issue with id %s'%issue.id)
        if issue.id != None:
            self.db.update_issue(issue.id,issue.journal.id,issue.volume,issue.issue,issue.title,issue.publisher,issue.isbn,
                                 issue.conference,issue.conference_location,issue.conference_date)
        else:
            issue.id=self.db.add_issue(issue.journal.id,issue.volume,issue.issue,issue.title,issue.publisher,issue.isbn,
                                       issue.conference,issue.conference_location,issue.conference_date)
            issue._store=self
        # Update the publications
        if issue._publications:
            for media_type,pub in issue._publications.items():
                if pub.id == None:
                    LOG.debug('Looking for existing Publication (issue_id:%s,media_type:%s)',issue.id,media_type)
                    pub_row=self.db.get_issue_publication_from_issue_by_media_type(issue.id,media_type)
                    if pub_row:
                        pub.id=pub_row['id']
                if pub.id != None:
                    self.db.update_issue_publication(pub.id,pub.media_type,pub.year,pub.month,pub.day,issue.id)
                else:
                    pub.id=self.db.add_issue_publication(pub.media_type,pub.year,pub.month,pub.day,issue.id)
        return issue.id

#
# Issue Publication methods
#
    def get_issue_publication(self,id):
        return self.publication_from_row(self.db.get_issue_publication(id))
    def get_issues_publication_from_issue(self,issue):
        return LazyMap(self.get_issue_publication,{r['media_type']:r['id'] for r in self.db.get_issue_publication_from_issue(issue.id)})

# 
# Journal methods
#
    def get_journal(self,id):
        return self.journal_from_row(self.db.get_journal(id))
    def get_all_journal(self):
        return [self.journal_from_row(j) for j in self.db.get_all_journal()]
    def get_journal_by_title(self,title):
        return self.journal_from_row(self.db.get_journal_by_title(title))
    def get_journal_from_issue(self,issue):
        return self.journal_from_row(self.db.get_journal_from_issue(issue.id))
    def get_journal_from_issn(self,number_seq):
        if type(number_seq)==str:
            number_seq=[number_seq]
        return self.journal_from_row(self.db.get_journal_from_issn(number_seq))
    def journal_from_row(self,row):
        if row==None: return None
        return Journal( row['title'], row['abbreviation'], id=row['id'], store=self)
    def store_journal(self,journal):
        # Update the journal
        if journal.id == None:
            if journal._issn:
                journal_row=self.db.get_journal_from_issn(list(journal._issn.values()))
                if journal_row:
                    journal.id=journal_row['id']
                    journal._store=self
        if journal.id == None:
            # Journals without an ISSN, such as books outside a series
            journal_row=self.db.get_journal_by_title(journal.title)
            if journal_row:
                journal.id=journal_row['id']
                journal._store=self
        if journal.id != None:
            self.db.update_journal(journal.id,journal.title,journal.abbreviation)
        else:
            journal.id=self.db.add_journal(journal.title,journal.abbreviation)
            journal._store=self
        # Update the issn
        if journal._issn:
            self.db.del_issn_from_journal(journal.id)
            stored=set()
            for media_type,number in journal._issn.items():
                # Some journals give one ISSN as both print and electronic
                if number in stored:
                    continue
                self.db.add_issn(number,media_type,journal.id)
                stored.add(number)
        return journal.id

#
# ISSN methods
#
    def get_issn_from_journal(self,journal):
        return ISSNDict([(r['media_type'],r['number']) for r in self.db.get_issn_from_journal(journal.id)] )

#
# Article methods
#
    def get_article(self,id):
        return self.article_from_row(self.db.get_article(id))
    def get_all_article(self):
        return [self.article_from_row(r) for r in self.db.get_all_article()]
    def get_article_from_tag(self,tag):
        return LazyList(self.get_article,[r['id'] for r in self.db.get_article_from_tag(tag.id)])
    def get_article_from_issue(self,issue):
        return LazyList(self.get_article,[r['id'] for r in self.db.get_article_from_issue(issue.id)])
    def get_article_from_author(self,author):
        return LazyList(self.get_article,[r['id'] for r in self.db.get_article_from_author(author.id)])
    def get_article_from_author_by_title(self, author, title):
        return self.article_from_row(self.db.get_article_from_author_by_title(author.id, title))
    def get_article_by_filename(self,filename):
        return self.article_from_row(self.db.get_article_by_filename(filename))
    def get_article_by_doi(self,doi):
        return self.article_from_row(self.db.get_article_by_doi(doi))
    def get_article_versions(self,article_or_doi,type=None):
        """The preprints and manuscripts of a published paper, given it or its DOI"""
        doi=getattr(article_or_doi,'doi',article_or_doi)
        if not doi:
            return []
        return [self.article_from_row(r) for r in self.db.get_article_versions(doi,type)]
    def get_published_version(self,article):
        """The published paper a preprint or manuscript is a version of, if it is in the library"""
        if not article.version_of:
            return None
        return self.get_article_by_doi(article.version_of)
    def article_from_row(self,row):
        if row==None: return None
        return Article( row['doi'], row['title'], row['url'], row['filename'], row['first_page'], row['last_page'], id=row['id'], store=self,
                        type=row['type'] or JOURNAL_ARTICLE, version_of=row['version_of'],
                        pdf_title=row['pdf_title'])
    def get_article_from_year(self,year):
        return [self.article_from_row(r) for r in self.db.get_article_from_year(year)]
    def remove_article(self,article):
        # Untag the article
        self.untag_article(article)
        self.db.del_identifiers(article.id)
        self.db.del_check_settings(article.id)
        # delete article publications
        self.db.del_article_publication_from_article(article.id)
        # Unlink the authors from the article
        self.db.del_author_article_from_article(article.id)
        self.db.del_orphan_author()
        # delete the article
        self.db.del_article(article.id)
        # delete the orphaned issues
        self.db.del_orphan_issue()
    def existing_row(self,article):
        """The row of the entry storing article would update, or None for a new entry"""
        if article.id is not None:
            return self.db.get_article(article.id)
        if article.doi:
            return self.db.get_article_by_doi(article.doi)
        if getattr(article,'nodoi_key',None):
            # A document without a DOI is always a new entry
            return None
        if article.version_of:
            # An author's manuscript is known by the paper it is of
            rows=self.db.get_article_versions(article.version_of,article.type)
            return rows[0] if rows else None
        raise ValueError('%s has neither a DOI nor a published version'%article)

    def store_article(self,article):
        # Update the issue
        self.store_issue(article.issue)
        # Update the article
        if article.id == None:
            article_row=self.existing_row(article)
            if article_row:
                article.id=article_row['id']
                article._store=self
        if article.id != None:
            self.db.update_article(article.id,article.doi,article.title,article.url,article.filename,article.first_page,article.last_page,article.type,article.issue.id,article.version_of,article.pdf_title)
        else:
            article.id=self.db.add_article(article.doi,article.title,article.url,article.filename,article.first_page,article.last_page,article.issue.id,article.type,article.version_of,article.pdf_title)
            article._store=self
        # Update the publications
        if article._publications:
            for media_type,pub in article._publications.items():
                if pub.id == None:
                    LOG.debug('Looking for existing Publication (article_id:%s,media_type:%s)',article.id,media_type)
                    pub_row=self.db.get_article_publication_from_article_by_media_type(article.id,media_type)
                    if pub_row:
                        pub.id=pub_row['id']
                if pub.id !=None:
                    self.db.update_article_publication(pub.id,pub.media_type,pub.year,pub.month,pub.day,article.id)
                else:
                    pub.id=self.db.add_article_publication(pub.media_type,pub.year,pub.month,pub.day,article.id)
                    pub._store=self
        # Update the authors
        if article._authors is not None or article._editors is not None:
            people={AUTHOR:list(article.authors),EDITOR:list(article.editors)}
            self.db.del_author_article_from_article(article.id)
            for role,persons in people.items():
                for position,person in enumerate(persons):
                    self.store_author(person)
                    self.db.add_author_article(article.id,person.id,position,role)
        # Update the tags
        if article._tags:
            for tag in article._tags:
                self.store_tag(tag)
                self.db.add_article_tag(article.id,tag.id)
        return article.id

#
# Article Publication methods
#
    def get_article_publication(self,id):
        return self.publication_from_row(self.db.get_article_publication(id))
    def get_article_publication_from_article(self,article):
        return LazyMap(self.get_article_publication,{r['media_type']:r['id'] for r in self.db.get_article_publication_from_article(article.id)})
    

#
# Publication methods
#
    def get_publication_years(self):
        return [r['year'] for r in self.db._select("SELECT DISTINCT year FROM article_publication",['year'],())]
    def publication_from_row(self,row):
        if row==None: return None
        return Publication(row['media_type'], row['year'], row['month'], row['day'], id=row['id'])

#
# Author methods
#
    def get_author(self,id):
        return self.author_from_row(self.db.get_author(id))
    def get_all_author(self):
        return set([self.author_from_row(r) for r in self.db.get_all_author()])
    def search_author(self,given_name=None,surname=None):
        return set([self.author_from_row(r) for r in self.db.search_author(given_name,surname)])
    def get_author_from_article(self,article,role=AUTHOR):
        return LazyList(self.get_author,[r['id'] for r in self.db.get_author_from_article(article.id,role)])
    def get_author_by_name(self,given_name,surname):
        return self.author_from_row(self.db.get_author_by_name(given_name,surname))
    def alias_author(self,source,dest):
        self.db.alias_author(source.id, dest.id)
    def author_from_row(self,row):
        if row==None: return None
        # Resolve alaias
        if row['alias_to']!=None and row['alias_to']!='':
            row=self.db.get_author(row['alias_to'])
        return Author(row['given_name'],row['surname'],id=row['id'],store=self)
    def store_author(self,author):
        # Update the journal
        if author.id == None:
            author_row=self.db.get_author_by_name(author.given_name,author.surname)
            if author_row != None:
                author.id=author_row['id']
                author._store=self
        if author.id != None:
            self.db.update_author(author.id,author.given_name,author.surname)
        else:
            author.id=self.db.add_author(author.given_name,author.surname)
            author._store=self
        return author.id

#
# Tag methods
#
    def get_tag(self,id):
        return self.tag_from_row(self.db.get_tag(id))
    def get_tag_by_name(self,name):
        return self.tag_from_row(self.db.get_tag_by_name(name))
    def get_all_tag(self):
        return [self.tag_from_row(r) for r in self.db.get_all_tag()]
    def get_tag_from_article(self,article):
        return LazyList(self.get_tag,[r['id'] for r in self.db.get_tag_from_article(article.id)])
    def tag_from_row(self,row):
        if row==None: return None
        return Tag(row['name'],id=row['id'],store=self)
    def store_tag(self,tag):
        # Update the tag
        if tag.id == None:
            tag_row=self.db.get_tag_by_name(tag.name)
            if tag_row:
                tag.id=tag_row['id']
                tag._store=self
        if tag.id != None:
            self.db.update_tag(tag.id,tag.name)
        else:
            tag.id=self.db.add_tag(tag.name)
            tag._store=self
        return tag.id
    def tag_article(self,article,tag):
        self.store_tag(tag)
        try:
            self.db.add_article_tag(article.id,tag.id)
        except sqlite3.IntegrityError:
            pass
    def untag_article(self,article,tag=None):
        """
        Removes a tag from the article, or all its tags for None.  A tag
        no article has any more is deleted; other unused tags, such as
        ones just made, are left alone.
        """
        if tag==None:
            tag_ids=[r['id'] for r in self.db.get_tag_from_article(article.id)]
            self.db.del_article_tag(article.id)
        else:
            tag_ids=[tag.id]
            self.db.del_article_tag(article.id,tag.id)
        self.db.del_orphan_tag(tag_ids)
