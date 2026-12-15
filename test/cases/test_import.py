"""
Importing PDFs into a library, with CrossRef answered from captured XML.
Checks that authors, issues and journals shared between articles are stored once.
"""
import os
import sqlite3
import unittest

from . import fixtures
import xlibris.command as cmd
import xlibris.tex as tex
import xlibris.xlibris_store as xlstore

ARTICLE_PDFS = ['article_10.prefix.pdf',
                'article_doi_prefix.pdf',
                'article_dx.doi.org_prefix.pdf',
                'duplicate_author.pdf',     # Bercovici, also in article_doi_prefix
                'duplicate_issue.pdf',      # Nature 470(7335), as article_doi_prefix
                'duplicate_journal.pdf',    # Nature, Shimozono and Miyawaki again
                'book.pdf']                 # A chapter in a book series, no authors

AUTHORS = {
    ('Bürgmann', 'Roland'), ('Dresen', 'Georg'),
    ('Jellinek', 'A. Mark'), ('Bercovici', 'David'),
    ('Fukano', 'Takashi'), ('Shimozono', 'Satoshi'), ('Miyawaki', 'Atsushi'),
    # CrossRef names him differently here, so he is a separate author until aliased
    ('Bercovici', 'Dave'), ('Schubert', 'Gerald'), ('Glatzmaier', 'Gary A.'),
    ('Fawcett', 'Peter J.'), ('Werne', 'Josef P.'), ('Anderson', 'R. Scott'),
    ('Heikoop', 'Jeffrey M.'), ('Brown', 'Erik T.'), ('Berke', 'Melissa A.'),
    ('Smith', 'Susan J.'), ('Goff', 'Fraser'), ('Donohoo-Hurley', 'Linda'),
    ('Cisneros-Dozal', 'Luz M.'), ('Schouten', 'Stefan'), ('Sinninghe Damsté', 'Jaap S.'),
    ('Huang', 'Yongsong'), ('Toney', 'Jaime'), ('Fessenden', 'Julianna'),
    ('WoldeGabriel', 'Giday'), ('Atudorei', 'Viorel'), ('Geissman', 'John W.'),
    ('Allen', 'Craig D.'),
    ('Iimura', 'Tadahiro'), ('Kitaguchi', 'Tetsuya'), ('Higashijima', 'Shin-ichi'),
}

JOURNALS = {'Annual Review of Earth and Planetary Sciences', 'Nature',
            'Brain Cell Biology', 'Science', 'Methods in Cell Biology'}

ISSUES = {('Annual Review of Earth and Planetary Sciences', '36', '1'),
          ('Nature', '470', '7335'),
          ('Nature', '496', '7445'),
          ('Brain Cell Biology', '36', '1-4'),
          ('Science', '244', '4907'),
          ('Methods in Cell Biology', '85', '')}


class ImportTests(unittest.TestCase):
    def setUp(self):
        crossref = fixtures.offline_crossref()
        crossref.start()
        self.addCleanup(crossref.stop)
        library = fixtures.temporary_library()
        self.settings = library.__enter__()
        self.addCleanup(library.__exit__, None, None, None)

    def import_pdfs(self, pdfs):
        for pdf in pdfs:
            cmd.import_file(os.path.join(fixtures.PDF_DIR, pdf))

    def query(self, sql):
        with sqlite3.connect(self.settings.db_file) as conn:
            return conn.execute(sql).fetchall()

    def count(self, table):
        return self.query('SELECT COUNT(*) FROM %s' % table)[0][0]

    def test_shared_records_are_stored_once(self):
        self.import_pdfs(ARTICLE_PDFS)
        self.assertEqual(self.count('article'), len(ARTICLE_PDFS))
        authors = self.query('SELECT surname, given_name FROM author')
        self.assertEqual(len(authors), len(set(authors)), 'an author is stored twice')
        self.assertEqual(set(authors), AUTHORS)
        self.assertEqual({t for (t,) in self.query('SELECT title FROM journal')}, JOURNALS)
        self.assertEqual(self.count('journal'), len(JOURNALS))
        self.assertEqual(set(self.query('SELECT journal.title, volume, issue FROM issue '
                                        'JOIN journal ON journal.id = issue.journal_id')),
                         ISSUES)
        self.assertEqual(self.count('issue'), len(ISSUES))
        # Every journal has a print and an electronic ISSN; the book series only print
        self.assertEqual(self.count('issn'), 2 * len(JOURNALS) - 1)

    def test_articles_link_to_shared_records(self):
        self.import_pdfs(ARTICLE_PDFS)
        store = self.settings.store
        nature_470 = self.query("SELECT article.doi FROM article JOIN issue ON issue.id = article.issue_id "
                                "WHERE issue.volume = '470' AND issue.issue = '7335'")
        self.assertEqual(sorted(d for (d,) in nature_470), ['10.1038/nature09828', '10.1038/nature09839'])
        miyawaki = store.get_author_by_name('Atsushi', 'Miyawaki')
        self.assertEqual(sorted(a.doi for a in miyawaki.articles),
                         ['10.1007/s11068-008-9033-8', '10.1038/nature12037'])

    def test_files_are_copied_into_the_library(self):
        self.import_pdfs(ARTICLE_PDFS)
        stored = sorted(f for (f,) in self.query('SELECT filename FROM article'))
        self.assertEqual(sorted(os.listdir(self.settings.doc_dir)), stored)
        for pdf in ARTICLE_PDFS:
            self.assertTrue(os.path.exists(os.path.join(fixtures.PDF_DIR, pdf)), 'original was removed')

    def test_reimporting_adds_nothing(self):
        self.import_pdfs(ARTICLE_PDFS)
        before = {t: self.count(t) for t in ('article', 'author', 'issue', 'journal', 'issn')}
        self.import_pdfs(ARTICLE_PDFS)
        self.assertEqual({t: self.count(t) for t in before}, before)

    def test_book_chapter_without_authors(self):
        self.import_pdfs(['book.pdf'])
        (filename,) = self.query('SELECT filename FROM article')[0]
        self.assertEqual(filename, 'Anonymous-J-2008-10.1016\\S0091-679X(08)85016-9.pdf')
        self.assertTrue(os.path.exists(os.path.join(self.settings.doc_dir, filename)))
        bibtex = cmd.bibtex([filename], tex.BIBTEX_KEY)
        self.assertTrue(bibtex.startswith('@article{engineering2008,'), bibtex)
        self.assertIn('journal={Methods in Cell Biology}', bibtex)
        self.assertNotIn('author=', bibtex)

    def store(self, doi, journal, volume, issue):
        article = xlstore.Article(doi, 'Title of ' + doi, 'http://example.org', doi + '.pdf', 1, 2)
        article.issue = xlstore.Issue(volume, issue)
        article.issue.journal = journal
        article.add_publication(xlstore.Publication('print', '2000', '1', '1'))
        self.settings.store.store_article(article)

    def test_journals_may_share_volume_and_issue_numbers(self):
        first = xlstore.Journal('First Journal', 'FJ')
        first.issn['print'] = '11111111'
        second = xlstore.Journal('Second Journal', 'SJ')
        second.issn['print'] = '22222222'
        self.store('10.1/a', first, '36', '1')
        self.store('10.1/b', second, '36', '1')
        self.assertEqual(self.count('issue'), 2)

    def test_book_without_issn_is_stored_once(self):
        self.store('10.1/chapter-1', xlstore.Journal('A Book', ''), '', '')
        self.store('10.1/chapter-2', xlstore.Journal('A Book', ''), '', '')
        self.assertEqual(self.count('journal'), 1)
        self.assertEqual(self.count('issue'), 1)
        self.assertEqual(self.count('article'), 2)
