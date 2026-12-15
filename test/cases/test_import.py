# vim: set fileencoding=utf-8 :
import os
import unittest
import xlibris.command as cmd
import xlibris.interaction as interaction
import xlibris.pdf as xpdf
import xlibris.settings as xlsettings
import xlibris.xlibris_db as xldb
import xlibris.xlibris_store as xlstore
import sqlite3
from . import settings


pdfs=['article_10.prefix.pdf',
      'article_doi_prefix.pdf',
      'article_dx.doi.org_prefix.pdf',
      'book.pdf',
      'duplicate_author.pdf',
      'duplicate_issue.pdf',
      'duplicate_journal.pdf']

AUTHORS=[ ('Allen', 'Craig D.'),
    ('Anderson', 'R. Scott'),
    ('Atudorei', 'Viorel'),
    ('Bercovici', 'D.'),
    ('Bercovici', 'David'),
    ('Berke', 'Melissa A.'),
    ('Brown', 'Erik T.'),
    ('Bürgmann', 'Roland'),
    ('Cisneros-Dozal', 'Luz M.'),
    ('Donohoo-Hurley', 'Linda'),
    ('Dresen', 'Georg'),
    ('Fawcett', 'Peter J.'),
    ('Fessenden', 'Julianna'),
    ('Fukano', 'Takashi'),
    ('Geissman', 'John W.'),
    ('Glatzmaier', 'G. A.'),
    ('Goff', 'Fraser'),
    ('Heikoop', 'Jeffrey M.'),
    ('Higashijima', 'Shin-ichi'),
    ('Huang', 'Yongsong'),
    ('Iimura', 'Tadahiro'),
    ('Jellinek', 'A. Mark'),
    ('Kitaguchi', 'Tetsuya'),
    ('Miyawaki', 'Atsushi'),
    ('Schouten', 'Stefan'),
    ('Schubert', 'G.'),
    ('Shimozono', 'Satoshi'),
    ('Sinninghe Damsté', 'Jaap S.'),
    ('Smith', 'Susan J.'),
    ('Toney', 'Jaime'),
    ('Werne', 'Josef P.'),
    ('WoldeGabriel', 'Giday')]
class TestInteraction(interaction.TerminalInteraction):
    """Answers every prompt without asking: skips DOI prompts and abbreviates journals as 'J'"""
    def read(self,s=''):
        return '' if s.startswith('DOI') else 'J'

class Tests(unittest.TestCase):

        def test_import_file(self):
            xlsettings.create_dirs(settings.__dict__)
            xpdf.set_pdf_to_text(settings.pdf_to_text)
            settings.prompt_pdf=False
            settings.doc_dir=os.path.abspath(settings.doc_dir)

            settings.db=xldb.XLibrisDB(settings.db_file)
            settings.store=xlstore.XLibrisStore(settings.db)
            cmd._interaction=TestInteraction()

            for pdf in pdfs:
                cmd.import_file(os.path.join('pdf',pdf))
            # Check the Authors table
            conn=sqlite3.connect(settings.db_file)
            cur=conn.cursor()
            for surname, given_name in AUTHORS:
                cur.execute("SELECT COUNT(*) FROM author WHERE surname=? AND given_name=?", (surname,given_name) )
                count=cur.fetchone()[0]
                self.assertEqual(count,1,"Expected 1 author for %s, %s found %d" % (surname,given_name,count))


def get_suite():
    return unittest.TestLoader().loadTestsFromTestCase(Tests)
