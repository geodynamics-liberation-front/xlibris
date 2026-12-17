"""
Importing PDFs into a library, with CrossRef answered from captured XML.
Checks that authors, issues and journals shared between articles are stored once.
"""
import os
import shutil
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


class LibraryTest(unittest.TestCase):
    """A fresh library, with CrossRef answered from the captured XML"""
    def setUp(self):
        crossref = fixtures.offline_crossref()
        crossref.start()
        self.addCleanup(crossref.stop)
        # Publishers' pages: none unless a test adds them
        web_patch, self.web = fixtures.fake_web()
        web_patch.start()
        self.addCleanup(web_patch.stop)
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

    def import_dois(self, dois):
        """Imports captured DOIs that have no test PDF: any PDF stands in"""
        filenames = {}
        for doi in dois:
            pdf = os.path.join(self.settings.download_dir, 'download.pdf')
            shutil.copy(os.path.join(fixtures.PDF_DIR, 'book.pdf'), pdf)
            # A file of its own: the same file is never stored twice
            with open(pdf, 'ab') as f:
                f.write(('%% stands in for %s\n' % doi).encode())
            article = fixtures.parse_fixture(doi)
            cmd.import_article(article, pdf)
            filenames[doi] = article.filename
        return filenames

    def store(self, doi, journal, volume, issue):
        article = xlstore.Article(doi, 'Title of ' + doi, 'http://example.org', doi + '.pdf', 1, 2)
        article.issue = xlstore.Issue(volume, issue)
        article.issue.journal = journal
        article.add_publication(xlstore.Publication('print', '2000', '1', '1'))
        self.settings.store.store_article(article)


class ImportTests(LibraryTest):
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
        self.assertEqual(cmd.bibtex([filename], tex.BIBTEX_KEY),
                         '@incollection{engineering2008,\n'
                         '  title={{Engineering FRET Constructs Using CFP and YFP}},\n'
                         '  booktitle={Fluorescent Proteins},\n'
                         '  series={Methods in Cell Biology},\n'
                         '  volume={85},\n'
                         '  pages={381--393},\n'
                         '  publisher={Elsevier},\n'
                         '  year={2008},\n'
                         '  isbn={9780123725585},\n'
                         '  url={https://linkinghub.elsevier.com/retrieve/pii/S0091679X08850169},\n'
                         '  doi={10.1016/S0091-679X(08)85016-9}\n'
                         '}\n')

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


class BookImportTests(LibraryTest):
    """Whole books and chapters"""
    def test_book_and_its_chapter_share_the_book(self):
        self.import_dois(['10.7551/mitpress/6703.001.0001', '10.7551/mitpress/6703.003.0008'])
        self.assertEqual(self.count('journal'), 1)
        self.assertEqual(self.query('SELECT title, publisher, isbn FROM issue'),
                         [('Tectonic Faults: Agents of Change on a Dynamic Earth', 'The MIT Press',
                           '9780262274845')])
        self.assertEqual(sorted(self.query('SELECT doi, type FROM article')),
                         [('10.7551/mitpress/6703.001.0001', 'book'),
                          ('10.7551/mitpress/6703.003.0008', 'book-chapter')])

    def test_authors_and_editors_are_kept_apart(self):
        filenames = self.import_dois(['10.7551/mitpress/6703.003.0008'])
        chapter = self.settings.store.get_article_by_filename(filenames['10.7551/mitpress/6703.003.0008'])
        self.assertEqual([a.surname for a in chapter.authors], ['Handy', 'Hirth', 'Bürgmann'])
        self.assertEqual([e.surname for e in chapter.editors], ['Handy', 'Hirth', 'Hovius'])
        # Handy and Hirth are both, and are stored once
        self.assertEqual(self.count('author'), 4)

    def test_reimporting_a_chapter_keeps_its_editors(self):
        self.import_dois(['10.1515/9781501509476-010'] * 2)
        self.assertEqual(sorted(self.query('SELECT role, COUNT(*) FROM author_article GROUP BY role')),
                         [('author', 1), ('editor', 2)])

    def test_filenames(self):
        filenames = self.import_dois(['10.1007/978-94-017-3427-1', '10.1515/9781501509476-010'])
        self.assertEqual(filenames, {
            '10.1007/978-94-017-3427-1': 'Blokhintsev-J-1968-10.1007\\978-94-017-3427-1.pdf',
            '10.1515/9781501509476-010': 'Johnson-J-2006-10.1515\\9781501509476-010.pdf'})

    def test_edited_book_is_named_after_its_editors(self):
        article = fixtures.parse_fixture('10.7551/mitpress/6703.001.0001')
        del article.authors[:]
        article.issue.journal.abbreviation = 'TF'
        self.assertEqual(self.settings.format_filename(article),
                         'Handy,etal-TF-2007-10.7551\\mitpress\\6703.001.0001')
        self.assertEqual(tex.bibkey(article), 'handy2007')

    def test_bibtex_for_a_book(self):
        filenames = self.import_dois(['10.1007/978-94-017-3427-1'])
        self.assertEqual(cmd.bibtex(list(filenames.values()), tex.BIBTEX_KEY),
                         '@book{blokhintsev1968,\n'
                         '  title={{The Philosophy of Quantum Mechanics}},\n'
                         '  author={Blokhintsev, D. I.},\n'
                         '  publisher={Springer Netherlands},\n'
                         '  year={1968},\n'
                         '  isbn={978-90-481-8335-7},\n'
                         '  url={http://link.springer.com/10.1007/978-94-017-3427-1},\n'
                         '  doi={10.1007/978-94-017-3427-1}\n'
                         '}\n')

    def test_bibtex_for_a_chapter_of_an_edited_book(self):
        filenames = self.import_dois(['10.1515/9781501509476-010'])
        self.assertEqual(cmd.bibtex(list(filenames.values()), tex.BIBTEX_KEY),
                         '@incollection{johnson2006,\n'
                         '  title={{6. Water in Nominally Anhydrous Crustal Minerals: Speciation, '
                         'Concentration, and Geologic Significance}},\n'
                         '  author={Johnson, Elizabeth A.},\n'
                         '  editor={Keppler, Hans and Smyth, Joseph R.},\n'
                         '  booktitle={Water in Nominally Anhydrous Minerals},\n'
                         '  pages={117--154},\n'
                         '  publisher={De Gruyter},\n'
                         '  month={dec},\n'
                         '  year={2006},\n'
                         '  isbn={9781501509476},\n'
                         '  url={https://www.degruyterbrill.com/document/doi/10.1515/9781501509476-010/html},\n'
                         '  doi={10.1515/9781501509476-010}\n'
                         '}\n')

    def test_books_of_a_series_without_volumes_are_kept_apart(self):
        series = xlstore.Journal('A Series', 'AS')
        series.issn['print'] = '33333333'
        for n, title in enumerate(['First Book', 'Second Book']):
            article = xlstore.Article('10.1/book-%d' % n, title, 'http://example.org', 'b%d.pdf' % n, None, None,
                                      type=xlstore.BOOK)
            article.issue = xlstore.Issue('', '', title=title)
            article.issue.journal = series
            article.add_publication(xlstore.Publication('print', '2000', '1', '1'))
            self.settings.store.store_article(article)
        self.assertEqual(sorted(t for (t,) in self.query('SELECT title FROM issue')),
                         ['First Book', 'Second Book'])

    def test_journal_bibtex_is_unchanged(self):
        filenames = self.import_dois(['10.1038/nature09828'])
        self.assertEqual(cmd.bibtex(list(filenames.values()), tex.BIBTEX_KEY),
                         '@article{jellinek2011,\n'
                         '  title={{Seismic tremors and magma wagging during explosive volcanism}},\n'
                         '  author={Jellinek, A. Mark and Bercovici, David},\n'
                         '  journal={Nature},\n'
                         '  volume={470},\n'
                         '  number={7335},\n'
                         '  pages={522--525},\n'
                         '  month={feb},\n'
                         '  year={2011},\n'
                         '  url={https://www.nature.com/articles/nature09828},\n'
                         '  doi={10.1038/nature09828}\n'
                         '}\n')


class ProceedingsImportTests(LibraryTest):
    """Conference papers (issue #3)"""
    def test_papers_are_stored_with_their_proceedings(self):
        self.import_dois(['10.1109/FPL.2006.311191', '10.1117/12.849647'])
        self.assertEqual(sorted(self.query('SELECT doi, type FROM article')),
                         [('10.1109/FPL.2006.311191', 'proceedings-article'),
                          ('10.1117/12.849647', 'proceedings-article')])
        self.assertEqual(sorted(self.query('SELECT j.title, i.volume, i.title FROM issue i '
                                           'JOIN journal j ON i.journal_id=j.id')),
                         [('2006 International Conference on Field Programmable Logic and Applications', '',
                           '2006 International Conference on Field Programmable Logic and Applications'),
                          ('SPIE Proceedings', '7522',
                           'Fourth International Conference on Experimental Mechanics')])

    def test_article_number_survives_the_database(self):
        filenames = self.import_dois(['10.1117/12.849647'])
        paper = self.settings.store.get_article_by_filename(filenames['10.1117/12.849647'])
        self.assertEqual((paper.first_page, paper.last_page), ('75226L', None))

    def test_bibtex_for_a_paper_in_a_series(self):
        filenames = self.import_dois(['10.1117/12.849647'])
        self.assertEqual(cmd.bibtex(list(filenames.values()), tex.BIBTEX_KEY),
                         '@inproceedings{su2009,\n'
                         '  title={{Thin film thickness measurement of whole field based on spatial '
                         'carrier frequency interferometry}},\n'
                         '  author={Su, Junhong and Yang, Lihong and Ge, Jinman},\n'
                         '  editor={Quan, Chenggen and Qian, Kemao and Asundi, Anand K. and Chau, Fook S.},\n'
                         '  booktitle={Fourth International Conference on Experimental Mechanics},\n'
                         '  series={SPIE Proceedings},\n'
                         '  volume={7522},\n'
                         '  pages={75226L},\n'
                         '  publisher={SPIE},\n'
                         '  address={Singapore, Singapore},\n'
                         '  month={dec},\n'
                         '  year={2009},\n'
                         '  url={http://proceedings.spiedigitallibrary.org/proceeding.aspx?doi=10.1117/12.849647},\n'
                         '  doi={10.1117/12.849647}\n'
                         '}\n')

    def test_bibtex_for_the_issue_example(self):
        filenames = self.import_dois(['10.1109/FPL.2006.311191'])
        self.assertEqual(cmd.bibtex(list(filenames.values()), tex.BIBTEX_KEY),
                         '@inproceedings{callanan2006,\n'
                         '  title={{High Performance Scientific Computing Using FPGAs with IEEE Floating '
                         'Point and Logarithmic Arithmetic for Lattice QCD}},\n'
                         '  author={Callanan, Owen and Gregg, David and Nisbet, Andy and Peardon, Mike},\n'
                         '  booktitle={2006 International Conference on Field Programmable Logic and Applications},\n'
                         '  pages={1--6},\n'
                         '  publisher={IEEE},\n'
                         '  address={Madrid, Spain},\n'
                         '  eventdate={2006-08-28/2006-08-30},\n'
                         '  year={2006},\n'
                         '  isbn={1-4244-0312-X},\n'
                         '  url={http://ieeexplore.ieee.org/document/4100953/},\n'
                         '  doi={10.1109/FPL.2006.311191}\n'
                         '}\n')

    def test_conference_survives_the_database(self):
        filenames = self.import_dois(['10.22323/1.336.0154'])
        issue = self.settings.store.get_article_by_filename(filenames['10.22323/1.336.0154']).issue
        self.assertEqual((issue.conference, issue.conference_location, issue.conference_date),
                         ('XIII Quark Confinement and the Hadron Spectrum',
                          'Maynooth University , Ireland', '2018-07-31'))

    def test_bibtex_names_a_conference_unlike_its_proceedings(self):
        filenames = self.import_dois(['10.22323/1.336.0154'])
        entry = cmd.bibtex(list(filenames.values()), tex.BIBTEX_KEY)
        self.assertIn('  eventtitle={XIII Quark Confinement and the Hadron Spectrum},\n', entry)
        self.assertIn('  eventdate={2018-07-31},\n', entry)

    def test_whole_volume_is_stored_and_exported_as_proceedings(self):
        from .test_crossref import parse, proceedings_volume, VOLUME_DOI
        article = parse(proceedings_volume())
        pdf = os.path.join(fixtures.PDF_DIR, 'duplicate_issue.pdf')
        cmd.import_article(article, pdf)
        store = self.settings.store
        stored = store.get_article(store.db.get_article_by_doi(VOLUME_DOI)["id"])
        self.assertEqual(stored.type, 'proceedings')
        entry = cmd.bibtex([stored.filename], tex.BIBTEX_KEY)
        self.assertTrue(entry.startswith('@proceedings{example2006,\n'), entry)
        self.assertIn('  title={{2006 International Conference on Field Programmable Logic and '
                      'Applications}},\n', entry)
        self.assertIn('  editor={Example, Ana},\n', entry)
        self.assertIn('  address={Madrid, Spain},\n', entry)
        self.assertNotIn('booktitle', entry)
        self.assertNotIn('eventtitle', entry)

    def test_first_author_names_the_file(self):
        filenames = self.import_dois(['10.22323/1.336.0154'])
        self.assertEqual(filenames['10.22323/1.336.0154'], 'Nikolaev,etal-J-2019-10.22323\\1.336.0154.pdf')

