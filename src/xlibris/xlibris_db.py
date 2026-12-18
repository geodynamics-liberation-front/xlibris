# vim: set fileencoding=utf-8 :
import os
import re
import shutil
import sqlite3
import time
from .database import Database
from . import LOG

"""
Database Diagram : http://yuml.me/edit/f64b6ce7

[article|⚷ id : INTEGER;doi : TEXT UNIQUE;title : TEXT;url : TEXT;filename : TEXT;first_page : INTEGER;last_page : INTEGER;issue_id : INTEGER]
[article_publication|⚷ id : INTEGER;article_ID : INTEGER;year : INTEGER;month : INTEGER;day : INTEGER;media_type : TEXT] 
[author_article|author_id : INTEGER;article_id : INTEGER] 
[author|⚷ id : INTEGER;given_name : TEXT;surname : TEXT;alias_to : INTEGER] 
[article_tag|article_id : INTEGER;tag_id : INTEGER] 
[tag|⚷ id : INTEGER;name : TEXT UNIQUE] 
[issue|⚷ id : INTEGER ;journal_id : INTEGER;volume : TEXT; issue : TEXT]
[issue_publication|⚷ id : INTEGER;issue_ID : INTEGER;year : INTEGER;month : INTEGER;day : INTEGER;media_type : TEXT] 
[journal|⚷ id : INTEGER;title : TEXT UNIQUE;abbreviation : TEXT]
[issn|⚷ id : INTEGER;journal_id : INTEGER;number : TEXT UNIQUE; media_type : TEXT]
[journal]1 id-∞ journal_id[issn]
[journal]1 id-∞ journal_id[issue]
[issue]1 id-∞ issue_id[issue_publication]
[issue]1 id-∞ issue_id[article]
[article]1 id-∞ article_id[article_publication]
[article]1 id-∞ article_id[article_tag]
[article]1 id-∞ article_id[author_article]
[author]1 id-∞ author_id[author_article]
[tag]1 id-∞ tag_id[article_tag]

"""

# The version of the tables below, kept in the database file (SQLite's
# user_version).  Raise it whenever a table changes, so that an older
# xlibris refuses the database instead of rebuilding its tables to the old
# layout and dropping what it doesn't know.
# 1: as in xlibris 0.1.0.  2: article.version_of.  3: article.pdf_title.
# 4: the identifier table, and entries without a DOI (see downgrade)
# 5: the check_setting table
# 6: author.orcid, author_article.placed_by, the author_distinct table, and
#    authors who share a name (see downgrade)
# 7: the doi_not_expected table
# 8: the wanted_url and wanted_note tables
# 9: the not_wanted table
SCHEMA_VERSION=9
# The kinds of entry that only schema 4 has: documents without a DOI
SCHEMA_4_TYPES=('phd-thesis','masters-thesis','abstract','report','lecture-notes','supplement',
                'poster','slides','manual','other')


class NewerDatabaseError(Exception):
    pass


def schema_version(db):
    """The schema version recorded in the database file; 0 if none"""
    if not os.path.exists(db):
        return 0
    conn=sqlite3.connect(db)
    try:
        return conn.execute('PRAGMA user_version').fetchone()[0]
    finally:
        conn.close()


class DowngradeError(Exception):
    pass


# The author tables as schema 5 had them
_AUTHOR_5=('CREATE TABLE author ( id INTEGER PRIMARY KEY, given_name TEXT, surname TEXT, '
           'alias_to INTEGER, UNIQUE (given_name,surname) )')
_AUTHOR_ARTICLE_5=("CREATE TABLE author_article ( article_id INTEGER, author_id INTEGER, "
                   "author_position INTEGER, role TEXT NOT NULL DEFAULT 'author' )")


def _check_5(conn):
    """Refuses a downgrade to 5 while two rows share a name, which schema 5 can't hold"""
    shared=conn.execute('SELECT surname, given_name, count(*) FROM author GROUP BY given_name, surname '
                        'HAVING count(*)>1').fetchall()
    if shared:
        raise DowngradeError('%d names are shared by more than one person, which schema 5 cannot hold: %s.  '
                             'Assign the papers of one to the other first (xlibris assign).'
                             %(len(shared),', '.join('%s, %s'%(r[0],r[1]) for r in shared)))


def _to_5(conn):
    """
    Takes the author tables from schema 6 to 5: drops ORCIDs, how each paper
    was placed with its author, and the affirmations that two people are
    different
    """
    _check_5(conn)
    conn.executescript('BEGIN;'
                       'ALTER TABLE author RENAME TO author_old;'+_AUTHOR_5+';'
                       'INSERT INTO author (id,given_name,surname,alias_to) '
                       'SELECT id,given_name,surname,alias_to FROM author_old;'
                       'DROP TABLE author_old;'
                       'ALTER TABLE author_article RENAME TO author_article_old;'+_AUTHOR_ARTICLE_5+';'
                       'INSERT INTO author_article (article_id,author_id,author_position,role) '
                       'SELECT article_id,author_id,author_position,role FROM author_article_old;'
                       'DROP TABLE author_article_old;'
                       'DROP TABLE IF EXISTS author_distinct;'
                       'PRAGMA user_version=5; COMMIT;')


def downgrade(db,to_version=3):
    """
    Takes a database back to an older schema version, for an older xlibris:
    to 8, from before papers could be taken off the list of those to
    download: they go back on it; to 7, from before the links and notes of
    wanted papers: they are
    dropped; to 6, from before entries were marked as expected to have no DOI: the
    marks are dropped; to 5, from before ORCIDs and people who share a name (see _to_5); to 4,
    from before check settings were recorded: drops the check_setting table
    too; or to 3, from before entries without a DOI: drops the identifier
    table too.  Refused while the library has what only the newer schema
    knows; remove it first.  The database is copied first, to
    <db>.<time>.bak.  Returns the backup, or None when it is at that
    version already.
    """
    if to_version not in (3,4,5,6,7,8):
        raise DowngradeError('Only a downgrade to schema version 3, 4, 5, 6, 7 or 8 is possible')
    found=schema_version(db)
    if found<=to_version:
        return None
    if found not in (4,5,6,7,8,9):
        raise DowngradeError('%s is at schema version %d, not 4, 5, 6, 7, 8 or 9'%(db,found))
    conn=sqlite3.connect(db)
    try:
        if found>=6 and to_version<=5:
            _check_5(conn)
        if found>=5 and to_version<5:
            recorded=conn.execute('SELECT a.filename FROM check_setting c LEFT JOIN article a '
                                  'ON a.id=c.article_id').fetchall()
            if recorded:
                raise DowngradeError('%d entries were imported with check settings other than the '
                                     'defaults, which schema 4 cannot record: %s.  Remove them first.'
                                     %(len(recorded),', '.join(str(r[0]) for r in recorded)))
        if to_version==3:
            marks=','.join('?'*len(SCHEMA_4_TYPES))
            rows=conn.execute('SELECT filename FROM article WHERE type IN (%s) '
                              'OR (doi IS NULL AND version_of IS NULL) '
                              'OR id IN (SELECT article_id FROM identifier)'%marks,SCHEMA_4_TYPES).fetchall()
            if not rows and conn.execute('SELECT count(*) FROM identifier').fetchone()[0]:
                rows=[('identifiers',)]
            if rows:
                raise DowngradeError('%d entries need schema 4: %s.  Remove them first.'
                                     %(len(rows),', '.join(r[0] for r in rows)))
        backup='%s.%s.bak'%(db,time.strftime('%Y%m%d%H%M%S'))
        shutil.copy2(db,backup)
        if found==9:
            conn.executescript('BEGIN; DROP TABLE IF EXISTS not_wanted; PRAGMA user_version=8; COMMIT;')
        if found>=8 and to_version<=7:
            conn.executescript('BEGIN; DROP TABLE IF EXISTS wanted_url; DROP TABLE IF EXISTS wanted_note; '
                               'PRAGMA user_version=7; COMMIT;')
        if found>=7 and to_version<=6:
            conn.executescript('BEGIN; DROP TABLE IF EXISTS doi_not_expected; PRAGMA user_version=6; COMMIT;')
        if found>=6 and to_version<=5:
            _to_5(conn)
        if to_version<=4:
            conn.executescript('BEGIN; DROP TABLE IF EXISTS check_setting; PRAGMA user_version=4; COMMIT;')
        if to_version==3:
            conn.executescript('BEGIN; DROP TABLE IF EXISTS identifier; PRAGMA user_version=3; COMMIT;')
        return backup
    finally:
        conn.close()


class XLibrisDB(Database):
    def __init__(self,db):
        found=schema_version(db)
        if found>SCHEMA_VERSION:
            from . import __version__
            raise NewerDatabaseError(
                'The library database %s was written by a newer xlibris (schema version %d); '
                'this is xlibris %s, which knows schema version %d.  Install a newer xlibris; '
                'this one would lose what it does not know about.'
                %(db,found,__version__,SCHEMA_VERSION))
        tables={
        'journal': [('id','INTEGER PRIMARY KEY'),
                    ('title','TEXT UNIQUE'), 
                    ('abbreviation','TEXT')],
        'issn': [('id','INTEGER PRIMARY KEY'),
                 ('journal_id','INTEGER'),
                 ('number','TEXT UNIQUE'),
                 ('media_type','TEXT')],
        'issue': [('id','INTEGER PRIMARY KEY'),
                          ('journal_id','INTEGER'),
                          ('volume','TEXT'),
                          ('issue','TEXT'),
                          ('title',"TEXT NOT NULL DEFAULT ''"),
                          ('publisher','TEXT'),
                          ('isbn','TEXT'),
                          ('conference',"TEXT NOT NULL DEFAULT ''"),
                          ('conference_location',"TEXT NOT NULL DEFAULT ''"),
                          ('conference_date',"TEXT NOT NULL DEFAULT ''"),
                          ('UNIQUE','(journal_id,volume,issue,title)')],
        'issue_publication': [('id','INTEGER PRIMARY KEY'),
                                ('issue_id','INTEGER'),
                                ('year','INTEGER'),
                                ('month','INTEGER'),
                                ('day','INTEGER'),
                                ('media_type','TEXT'),
                                ('UNIQUE','(issue_id,media_type)')],
        # A row is a person, or a spelling of one: alias_to names the
        # person it is a spelling of.  Two people may share a name.  An
        # ORCID is the person's, kept on the person's row only; its source
        # is the record it came from (see authors.ORCID_SOURCES).
        'author': [('id','INTEGER PRIMARY KEY'),
                   ('given_name','TEXT'),
                   ('surname','TEXT'),
                   ('alias_to','INTEGER'),
                   ('orcid','TEXT UNIQUE'),
                   ('orcid_source','TEXT')],
        # placed_by: how the paper's author was found to be this person
        # (see authors.PLACED_BY); NULL from before it was recorded
        'author_article': [('article_id','INTEGER'),
                           ('author_id','INTEGER'),
                           ('author_position','INTEGER'),
                           ('role',"TEXT NOT NULL DEFAULT 'author'"),
                           ('placed_by','TEXT')],
        # Two people the operator affirmed are different: never listed as
        # possibly one.  first_id < second_id.
        'author_distinct': [('first_id','INTEGER NOT NULL'),
                            ('second_id','INTEGER NOT NULL'),
                            ('affirmed_at','TEXT NOT NULL'),
                            ('UNIQUE','(first_id,second_id)')],
        'article': [('id','INTEGER PRIMARY KEY'),
                    ('doi','TEXT UNIQUE'),
                    ('title','TEXT'),
                    ('url','TEXT'),
                    ('filename','TEXT'),
                    ('first_page','INTEGER'),
                    ('last_page','INTEGER'),
                    ('issue_id','INTEGER'),
                    ('type',"TEXT NOT NULL DEFAULT 'journal-article'"),
                    # For a preprint or an author's manuscript, the DOI of
                    # the published paper it is a version of
                    ('version_of','TEXT'),
                    # The title printed on the stored PDF, when it differs
                    # from the record's, as for a preprint retitled later
                    ('pdf_title','TEXT')],
        'article_publication': [('id','INTEGER PRIMARY KEY'),
                                ('article_id','INTEGER'),
                                ('year','INTEGER'),
                                ('month','INTEGER'),
                                ('day','INTEGER'),
                                ('media_type','TEXT'),
                                ('UNIQUE','(article_id,media_type)')],
        # Permanent identifiers other than DOIs, of entries without one: a
        # handle, URN, ISBN, report number or meeting abstract number.
        # normalized is the value as compared, so two entries can't share one
        'identifier': [('article_id','INTEGER'),
                       ('scheme','TEXT NOT NULL'),
                       ('value','TEXT NOT NULL'),
                       ('normalized','TEXT NOT NULL'),
                       ('UNIQUE','(scheme,normalized)')],
        # Entries imported with thresholds or pages read other than the
        # defaults, for the check of their details against the PDF: when,
        # the settings, and the scores (JSON, see check.Result.as_dict)
        'check_setting': [('article_id','INTEGER'),
                          ('checked_at','TEXT NOT NULL'),
                          ('settings','TEXT NOT NULL'),
                          ('scores','TEXT NOT NULL')],
        # Entries without a DOI that the operator expects never to have one,
        # such as lecture notes: xlibris nodoi --search leaves them out
        'doi_not_expected': [('article_id','INTEGER NOT NULL'),
                             ('marked_at','TEXT NOT NULL'),
                             ('UNIQUE','(article_id)')],
        # Where a paper held only as a placeholder may be downloaded, in the
        # order given, and a note on why it is wanted (xlibris want)
        'wanted_url': [('article_id','INTEGER NOT NULL'),
                       ('url','TEXT NOT NULL'),
                       ('UNIQUE','(article_id,url)')],
        'wanted_note': [('article_id','INTEGER NOT NULL'),
                        ('note','TEXT NOT NULL'),
                        ('UNIQUE','(article_id)')],
        # Papers held only as a placeholder that are taken off the list of
        # those to download (xlibris unwant): their entries are kept
        'not_wanted': [('article_id','INTEGER NOT NULL'),
                       ('marked_at','TEXT NOT NULL'),
                       ('UNIQUE','(article_id)')],
        'tag': [('id','INTEGER PRIMARY KEY'),
                ('name','TEXT UNIQUE')],
        'article_tag': [('article_id','INTEGER'),
                        ('tag_id','INTEGER'),
                        ('UNIQUE','(article_id,tag_id)')],
        }
        super(XLibrisDB,self).__init__(db,tables)
        self._migrate()
        if found!=SCHEMA_VERSION:
            conn=sqlite3.connect(db)
            try:
                conn.execute('PRAGMA user_version=%d'%SCHEMA_VERSION)
                conn.commit()
            finally:
                conn.close()

    def _migrate(self):
        """
        Brings tables made by earlier versions up to date: any table whose
        definition differs from the current one is rebuilt with it, keeping
        its rows.  New columns take their defaults.  The database is copied
        first, to <db>.<time>.bak.
        """
        normalize=lambda sql: re.sub(r'\s+',' ',re.sub(r'^CREATE TABLE (IF NOT EXISTS )?','',sql.strip())).strip()
        stale=[]
        for name in self._tables:
            rows=self._select("SELECT sql FROM sqlite_master WHERE type='table' AND name=?",['sql'],(name,))
            if rows and normalize(rows[0]['sql'])!=normalize(self._create_table_sql(name)):
                stale.append(name)
        if not stale:
            return
        backup='%s.%s.bak'%(self._db,time.strftime('%Y%m%d%H%M%S'))
        LOG.info('Updating tables %s of %s, backup at %s',stale,self._db,backup)
        shutil.copy2(self._db,backup)
        script=['BEGIN;']
        for name in stale:
            old_columns=[r['name'] for r in self._select('PRAGMA table_info(%s)'%name,['cid','name'],())]
            kept=','.join(c for c in self._get_columns(name) if c in old_columns)
            script.append('ALTER TABLE %s RENAME TO %s_old;'%(name,name))
            script.append(self._create_table_sql(name)+';')
            script.append('INSERT INTO %s (%s) SELECT %s FROM %s_old;'%(name,kept,kept,name))
            script.append('DROP TABLE %s_old;'%name)
        script.append('COMMIT;')
        conn=self._get_db()
        try:
            conn.executescript('\n'.join(script))
        finally:
            conn.close()


#
# Identifier Methods
#
    def add_identifier(self,article_id,scheme,value,normalized):
        return self._insert('identifier',[article_id,scheme,value,normalized])
    def get_identifiers(self,article_id):
        return self._get_rows('identifier',{},{'article_id':article_id})
    def get_identifier(self,scheme,normalized):
        return self._get_row('identifier',equal={'scheme':scheme,'normalized':normalized})
    def get_all_identifiers(self):
        return self._get_rows('identifier',{},{})
    def move_identifiers(self,from_article_id,to_article_id):
        return self._update('identifier',{'article_id':to_article_id},{'article_id':from_article_id})
    def del_identifiers(self,article_id):
        self._delete('identifier',{'article_id':article_id})

#
# Wanted Methods
#
    def add_wanted_url(self,article_id,url):
        if url not in self.get_wanted_urls(article_id):
            self._insert('wanted_url',[article_id,url])
    def get_wanted_urls(self,article_id):
        return [r['url'] for r in self._select('SELECT url FROM wanted_url WHERE article_id=? ORDER BY rowid',
                                               ['url'],(article_id,))]
    def set_wanted_note(self,article_id,note):
        self._delete('wanted_note',{'article_id':article_id})
        if note:
            self._insert('wanted_note',[article_id,note])
    def get_wanted_note(self,article_id):
        row=self._get_row('wanted_note',equal={'article_id':article_id})
        return row['note'] if row else None
    def del_wanted(self,article_id):
        self._delete('wanted_url',{'article_id':article_id})
        self._delete('wanted_note',{'article_id':article_id})
        self._delete('not_wanted',{'article_id':article_id})
    def set_not_wanted(self,article_id,marked_at):
        if not self.is_not_wanted(article_id):
            self._insert('not_wanted',[article_id,marked_at])
    def del_not_wanted(self,article_id):
        self._delete('not_wanted',{'article_id':article_id})
    def is_not_wanted(self,article_id):
        return self._get_row('not_wanted',equal={'article_id':article_id}) is not None
    def get_not_wanted_ids(self):
        return {r['article_id'] for r in self._select('SELECT article_id FROM not_wanted',['article_id'],())}

#
# DOI Not Expected Methods
#
    def set_doi_not_expected(self,article_id,marked_at):
        if not self.is_doi_not_expected(article_id):
            self._insert('doi_not_expected',[article_id,marked_at])
    def del_doi_not_expected(self,article_id):
        self._delete('doi_not_expected',{'article_id':article_id})
    def is_doi_not_expected(self,article_id):
        return self._get_row('doi_not_expected',equal={'article_id':article_id}) is not None

#
# Check Setting Methods
#
    def add_check_setting(self,article_id,checked_at,settings,scores):
        return self._insert('check_setting',[article_id,checked_at,settings,scores])
    def get_check_settings(self,article_id=None):
        return self._get_rows('check_setting',{},{} if article_id is None else {'article_id':article_id})
    def move_check_settings(self,from_article_id,to_article_id):
        return self._update('check_setting',{'article_id':to_article_id},{'article_id':from_article_id})
    def del_check_settings(self,article_id):
        self._delete('check_setting',{'article_id':article_id})

# 
# Journal Methods
#
    def add_journal(self,title,abbreviation):
        return self._insert('journal',[title,abbreviation])
    def get_journal(self,id):
        return self._get_row('journal',equal={'id':id})
    def get_all_journal(self):
        return self._get_rows('journal',{},{})
    def get_journal_by_title(self,title):
        return self._get_row('journal',equal={'title':title})
    def get_journal_from_issue(self,issue_id):
        return self._one_from_many("journal","issue",issue_id)
    def get_journal_from_issn(self,numbers):
        journal_cols=self._get_columns('journal')
        select= ','.join(['journal.'+c for c in journal_cols])
        in_clause= '(' + ( ','.join(['?']*len(numbers)) ) + ')'
        sql="""SELECT DISTINCT %s 
               FROM journal 
               JOIN issn ON journal.id=issn.journal_id 
               WHERE issn.number IN %s"""%(select,in_clause) 
        rows=self._select(sql,journal_cols,tuple(numbers))
        return None if len(rows)==0 else rows[0]
    def search_journal_by_title(self,title):
        return self._get_rows('journal',like={'title':title},equal={})
    def update_journal(self,id,title,abbreviation):
        return self._update('journal',{'title':title,'abbreviation':abbreviation},{'id':id})
    def del_orphan_journal(self):
        # Delete the ISSN first
        sql="""DELETE FROM issn WHERE journal_id IN (
                SELECT journal.id FROM journal LEFT OUTER JOIN issue 
                    ON journal.id=issue.journal_id 
                    WHERE issue.id is null);"""
        conn = self._get_db()
        cur = conn.cursor()
        cur.execute(sql)
        conn.commit()
        rowcount = cur.rowcount
        cur.close()
        conn.close()
        # Delete the journal
        sql="""DELETE FROM journal WHERE id IN (
                SELECT journal.id FROM journal LEFT OUTER JOIN issue 
                    ON journal.id=issue.journal_id 
                    WHERE issue.id is null);"""
        conn = self._get_db()
        cur = conn.cursor()
        cur.execute(sql)
        conn.commit()
        rowcount = cur.rowcount
        cur.close()
        conn.close()
        return rowcount

# 
# ISSN Methods
#
    def add_issn(self,number,media_type,journal_id):
        return self._insert('issn',[journal_id,number,media_type])
    def get_issn(self,id):
        return self._get_row('issn',equal={'id':id})
    def get_issn_by_number(self,number):
        return self._get_row('issn',equal={'number':number})
    def get_issn_from_journal(self,journal_id):
        return self._get_rows('issn',like={},equal={'journal_id':journal_id})
    def del_issn_from_journal(self,journal_id):
        self._delete('issn',{'journal_id':journal_id})

#
# Issue Methods
#
#[issue|⚷ id : INTEGER ;journal_id : INTEGER;volume : TEXT; issue : TEXT]
    def add_issue(self,journal_id,volume,issue,title='',publisher='',isbn='',
                  conference='',conference_location='',conference_date=''):
        return self._insert('issue',[journal_id,volume,issue,title,publisher,isbn,
                                     conference,conference_location,conference_date])
    def get_issue(self,id):
        return self._get_row('issue',equal={'id':id})
    def get_issue_from_journal(self,journal_id):
        return self._get_rows('issue',like={},equal={'journal_id':journal_id})
    def get_issue_from_article(self,article_id):
        return self._one_from_many('issue','article',article_id)
    def get_issue_from_issue_publication(self,pub_id):
        return self._one_from_many("issue","issue_publication",pub_id)
    def get_issue_from_journal_by_issue_vol(self,journal_id,volume,issue,title=''):
        return self._get_row('issue',equal={'journal_id':journal_id,'volume':volume,'issue':issue,'title':title})
    def update_issue(self,id,journal_id,volume,issue,title='',publisher='',isbn='',
                     conference='',conference_location='',conference_date=''):
        return self._update('issue',{'journal_id':journal_id,'issue':issue,'volume':volume,
                                     'title':title,'publisher':publisher,'isbn':isbn,
                                     'conference':conference,'conference_location':conference_location,
                                     'conference_date':conference_date},{'id':id})
    def del_orphan_issue(self):
        # Delete the issue publications first
        sql="""DELETE FROM issue_publication WHERE issue_id IN (
                SELECT issue.id FROM issue LEFT OUTER JOIN article 
                    ON issue.id=article.issue_id 
                    WHERE article.id is null);"""
        conn = self._get_db()
        cur = conn.cursor()
        cur.execute(sql)
        conn.commit()
        rowcount = cur.rowcount
        cur.close()
        conn.close()
        # Delete the issues
        sql="""DELETE FROM issue WHERE id IN (
                SELECT issue.id FROM issue LEFT OUTER JOIN article 
                    ON issue.id=article.issue_id 
                    WHERE article.id is null);"""
        conn = self._get_db()
        cur = conn.cursor()
        cur.execute(sql)
        conn.commit()
        rowcount = cur.rowcount
        cur.close()
        conn.close()
        self.del_orphan_journal()
        return rowcount

#
# Issue Publication Methods
#
    def add_issue_publication(self,media_type,year,month,day,issue_id):
        return self._insert('issue_publication',[issue_id,year,month,day,media_type])
    def get_issue_publication(self,id):
        return self._get_row('issue_publication',equal={'id':id})
    def get_issue_publication_from_issue(self,issue_id):
        return self._get_rows('issue_publication',like={},equal={'issue_id':issue_id})
    def get_issue_publication_from_issue_by_media_type(self,issue_id,media_type):
        return self._get_row('issue_publication',equal={'issue_id':issue_id,'media_type':media_type})
    def update_issue_publication(self,id,media_type,year,month,day,issue_id):
        return self._update('issue_publication',{'issue_id':issue_id,
                                                  'media_type':media_type,
                                                  'year':year,
                                                  'month':month,
                                                  'day':day},{'id':id})

#
# Author Methods
#
    def add_author(self,given_name,surname,alias_to=None,orcid=None,orcid_source=None):
        return self._insert('author',[given_name,surname,alias_to,orcid,orcid_source])
    def get_author(self,id):
        return self._get_row('author',equal={'id':id})
    def get_all_author(self):
        return self._get_rows('author',{},{})
    def get_author_from_article(self,article_id,role='author'):
        select_tables=['author']
        join_tables=['author_article']
        joins= [('author.id','author_article.author_id')]
        equal={'author_article.article_id':article_id,'author_article.role':role}
        orderby=['author_article.author_position']
        return self._join_rows(select_tables,join_tables,joins,equal=equal,orderby=orderby)
    def get_author_by_name(self,given_name=None,surname=None):
        equal={}
        if given_name!=None: equal['given_name']=given_name
        if surname!=None: equal['surname']=surname
        return self._get_row('author',equal=equal)
    def get_authors_by_name(self,given_name,surname):
        """Every row of that exact name: people who share it, or spellings"""
        return self._get_rows('author',{},{'given_name':given_name,'surname':surname})
    def get_author_by_orcid(self,orcid):
        return self._get_row('author',equal={'orcid':orcid})
    def set_author_orcid(self,id,orcid,source):
        self._update('author',{'orcid':orcid,'orcid_source':source},{'id':id})
    def alias_author(self, src_author_id, dest_author_id):
        """Makes a row a spelling of another person.  Its papers stay linked to it, so it can be undone."""
        self._update('author',{'alias_to':dest_author_id},{'id':src_author_id})
        # Spellings of the row are spellings of the person now
        self._update('author',{'alias_to':dest_author_id},{'alias_to':src_author_id})
    def set_author_name(self,id,given_name,surname):
        self._update('author',{'given_name':given_name,'surname':surname},{'id':id})
    def move_author_links(self,from_id,to_id):
        """Links the papers of one author row to another"""
        self._update('author_article',{'author_id':to_id},{'author_id':from_id})
    def unalias_author(self,id):
        self._update('author',{'alias_to':None},{'id':id})
    def get_spellings(self,id):
        return self._get_rows('author',{},{'alias_to':id})
    def count_author_articles(self,author_id):
        return self._select('SELECT count(*) AS n FROM author_article WHERE author_id=?',['n'],(author_id,))[0]['n']
    def get_author_links(self,author_id=None,placed_by=None):
        """author_article rows, of one author row, or placed one way"""
        equal={}
        if author_id is not None: equal['author_id']=author_id
        if placed_by is not None: equal['placed_by']=placed_by
        return self._get_rows('author_article',{},equal)
    def get_article_links(self,article_id):
        return self._select('SELECT article_id,author_id,author_position,role,placed_by FROM author_article '
                            'WHERE article_id=? ORDER BY role,author_position',
                            ['article_id','author_id','author_position','role','placed_by'],(article_id,))
    def set_link_author(self,article_id,role,position,author_id,placed_by):
        self._update('author_article',{'author_id':author_id,'placed_by':placed_by},
                     {'article_id':article_id,'role':role,'author_position':position})
    def add_distinct(self,a,b,affirmed_at):
        first,second=sorted((a,b))
        if not self.is_distinct(first,second):
            self._insert('author_distinct',[first,second,affirmed_at])
    def del_distinct(self,a,b):
        first,second=sorted((a,b))
        self._delete('author_distinct',{'first_id':first,'second_id':second})
    def is_distinct(self,a,b):
        first,second=sorted((a,b))
        return self._get_row('author_distinct',{'first_id':first,'second_id':second}) is not None
    def get_distinct(self):
        return self._get_rows('author_distinct',{},{})
    def del_author(self,id):
        self._delete('author',{'id':id})
    def search_author(self,given_name=None,surname=None):
        like={}
        if given_name!=None: like['given_name']=given_name
        if surname!=None: like['surname']=surname
        return self._get_rows('author',like=like,equal={})
    def update_author(self,id,given_name,surname):
        return self._update('author',{'given_name':given_name,'surname':surname},{'id':id})
    def del_orphan_author(self):
        """Removes rows with no papers and no spellings, and what was affirmed of them"""
        conn = self._get_db()
        cur = conn.cursor()
        cur.execute("""DELETE FROM author WHERE id NOT IN (SELECT author_id FROM author_article
                                                            WHERE author_id IS NOT NULL)
                           AND id NOT IN (SELECT alias_to FROM author WHERE alias_to IS NOT NULL)""")
        rowcount = cur.rowcount
        cur.execute("""DELETE FROM author_distinct WHERE first_id NOT IN (SELECT id FROM author)
                           OR second_id NOT IN (SELECT id FROM author)""")
        conn.commit()
        cur.close()
        conn.close()
        return rowcount
    def get_coauthor_surnames(self,row_ids):
        """The surnames of everyone who shares a paper with any of these rows"""
        marks=','.join('?'*len(row_ids))
        return [r['surname'] for r in self._select(
            'SELECT DISTINCT a.surname AS surname FROM author_article l1 '
            'JOIN author_article l2 ON l1.article_id=l2.article_id '
            'JOIN author a ON a.id=l2.author_id '
            'WHERE l1.author_id IN (%s) AND l2.author_id NOT IN (%s)'%(marks,marks),
            ['surname'],tuple(row_ids)+tuple(row_ids))]

#
# Author Article Methods
#
    def add_author_article(self,article_id,author_id,position,role='author',placed_by=None):
        return self._insert('author_article',[article_id,author_id,position,role,placed_by])
    def get_author_article(self,id):
        return self._get_row('author_article',equal={'id':id})
    def get_article_from_year(self,year):
        return self._simple_join('article','article_publication',year,t2id='year')
    def del_author_article_from_author(self,author_id):
        self._delete('author_article',{'author_id':author_id})
    def del_author_article_from_article(self,article_id):
        self._delete('author_article',{'article_id':article_id})


#
# Tag Methods
#
    def add_tag(self,tag):
        return self._insert('tag',[tag])
    def del_tag(self,id):
        return self._delete('tag',{'id':id})
    def get_tag(self,id):
        return self._get_row('tag',equal={'id':id})
    def get_all_tag(self):
        return self._get_rows('tag',{},{})
    def get_tag_by_name(self,name):
        return self._get_row('tag',equal={'name':name})
    def get_tag_from_article(self,article_id):
        return self._simple_join("tag","article_tag",article_id,"article_id")
    def search_tag(self,tag):
        return self._get_rows('tag',like={'tag':tag},equal={})
    def update_tag(self,id,name):
        return self._update('tag',{'name':name},{'id':id})
    def del_orphan_tag(self,tag_ids):
        """Deletes those of the tags that no article has"""
        tag_ids=list(tag_ids)
        if not tag_ids:
            return 0
        sql="""DELETE FROM tag WHERE id IN (%s) AND id NOT IN (
                SELECT tag_id FROM article_tag);"""%','.join('?'*len(tag_ids))
        conn = self._get_db()
        cur = conn.cursor()
        cur.execute(sql,tag_ids)
        conn.commit()
        rowcount = cur.rowcount
        cur.close()
        conn.close()
        return rowcount

# 
# Article Tag Methods
# 
    def add_article_tag(self,article_id,tag_id):
        return self._insert('article_tag',[article_id,tag_id])
    def del_article_tag(self,article_id=None,tag_id=None):
        where={}
        if article_id!=None:
            where['article_id']=article_id
        if tag_id!=None:
            where['tag_id']=tag_id
        return self._delete('article_tag',where)
    def get_article_tag(self,id):
        return self._get_row('article_tag',equal={'id':id})

#
# Article Methods
#
    def add_article(self,doi,title,url,filename,first_page,last_page,issue_id,type='journal-article',version_of=None,
                    pdf_title=None):
        return self._insert('article',[doi,title,url,filename,first_page,last_page,issue_id,type,version_of,pdf_title])
    def del_article(self,id):
        # Delete the article
        return self._delete_row('article',id)
    def get_article(self,id):
        return self._get_row('article',equal={'id':id})
    def get_all_article(self):
        return self._get_rows('article',{},{})
    def get_article_by_doi(self,doi):
        # DOIs are the same in any case: DataCite gives arXiv's in lower case
        columns=self._get_columns('article')
        rows=self._select('SELECT %s FROM article WHERE doi=? COLLATE NOCASE'%','.join(columns),
                          columns,(doi,))
        return rows[0] if rows else None
    def get_article_by_filename(self,filename):
        return self._get_row('article',equal={'filename':filename})
    def get_article_versions(self,doi,type=None):
        """The preprints and manuscripts that are versions of the paper with this DOI"""
        columns=self._get_columns('article')
        sql='SELECT %s FROM article WHERE version_of=? COLLATE NOCASE'%','.join(columns)
        values=[doi]
        if type!=None:
            sql+=' AND type=?'
            values.append(type)
        return self._select(sql,columns,values)
    def relink_versions(self,from_doi,to_doi):
        """Makes the versions of the paper from_doi versions of to_doi"""
        conn=self._get_db()
        cur=conn.cursor()
        with self._released_on_error(conn):
            cur.execute('UPDATE article SET version_of=? WHERE version_of=? COLLATE NOCASE',(to_doi,from_doi))
        rowcount=cur.rowcount
        conn.commit()
        conn.close()
        return rowcount
    def get_article_from_tag(self,tag_id):
        return self._simple_join("article","article_tag",tag_id,"tag_id")
    def get_article_from_author(self,author_id):
        return self._simple_join("article","author_article",author_id,"author_id")
    def get_article_from_author_by_title(self,author_id,title):
        select_tables=['article']
        join_tables=['author_article']
        joins=[('article.id','author_article.article_id')]
        equal={'author_article.author_id':author_id,'article.title':title}
        rows=self._join_rows(select_tables,join_tables,joins,equal=equal)
        return  None if len(rows)==0 else rows[0]
    def get_article_from_issue(self,issue_id):
        return self._get_rows("article",{},{"issue_id":issue_id})
    def update_article(self,id,doi,title,url,filename,first_page,last_page,type='journal-article',issue_id=None,
                       version_of=None,pdf_title=None):
        values={'doi':doi,
                'version_of':version_of,
                'pdf_title':pdf_title,
                'title':title,
                'url':url,
                'filename':filename,
                'first_page':first_page,
                'last_page':last_page,
                'type':type}
        if issue_id!=None:
            values['issue_id']=issue_id
        return self._update('article',
                           values,
                           {'id':id})

#
# Article Publication Methods
#
    def add_article_publication(self,media_type,year,month,day,article_id):
        return self._insert('article_publication',[article_id,year,month,day,media_type])
    def del_article_publication(self,id):
        return self._delete_row('article_publication',id)
    def del_article_publication_from_article(self,article_id):
        return self._delete('article_publication',{'article_id':article_id})


    def get_article_publication(self,id):
        return self._get_row('article_publication',equal={'id':id})
    def get_article_publication_from_article(self,article_id):
        return self._get_rows('article_publication',like={},equal={'article_id':article_id})
    def get_article_publication_from_article_by_media_type(self,issue_id,media_type):
        return self._get_row('article_publication',equal={'article_id':issue_id,'media_type':media_type})
    def update_article_publication(self,id,media_type,year,month,day,article_id):
        return self._update('article_publication',{'article_id':article_id,
                                                  'media_type':media_type,
                                                  'year':year,
                                                  'month':month,
                                                  'day':day},{'id':id})
