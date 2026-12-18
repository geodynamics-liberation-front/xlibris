"""Editing an article's fields (issue #11)."""
import os
import unittest
from unittest import mock

from . import fixtures
from .test_import import LibraryTest
import xlibris.command as cmd
import xlibris.edit as xedit
import xlibris.tex as tex

# Two Nature articles in the same issue, and a third in another
JELLINEK = '10.1038/nature09828'
SHARED_ISSUE = '10.1038/nature09839'
OTHER_ISSUE = '10.1038/nature12037'
# A book and one of its chapters, which share the book
BOOK = '10.7551/mitpress/6703.001.0001'
CHAPTER = '10.7551/mitpress/6703.003.0008'


class FormTests(unittest.TestCase):
    def test_people(self):
        people = xedit.parse_people('Dvorkin, Jack; Ben-Avraham, Zvi ;Nur')
        self.assertEqual([(p.surname, p.given_name) for p in people],
                         [('Dvorkin', 'Jack'), ('Ben-Avraham', 'Zvi'), ('Nur', '')])
        self.assertEqual(xedit.format_people(people), 'Dvorkin, Jack; Ben-Avraham, Zvi; Nur')
        self.assertEqual(xedit.parse_people(''), [])
        with self.assertRaises(xedit.EditError):
            xedit.parse_people(', Jack')

    def test_pages(self):
        cases = {'9-24': (9, 24), '9--24': (9, 24), '9 – 24': (9, 24), '154': (154, None),
                 '75226L': ('75226L', None), '': (None, None)}
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(xedit.parse_pages(text), expected)

    def test_form_lines(self):
        values = xedit.parse_form('# a comment\n\ntitle: A: with a colon\n  Year : 2001\nbook title: X\n')
        self.assertEqual(values, {'title': 'A: with a colon', 'year': '2001', 'book_title': 'X'})
        for bad in ('colour: blue\n', 'just some words\n'):
            with self.subTest(text=bad), self.assertRaises(xedit.EditError):
                xedit.parse_form(bad)

    def test_assignments(self):
        self.assertEqual(xedit.parse_assignments(['title=a = b', 'pages=1-2']),
                         {'title': 'a = b', 'pages': '1-2'})
        with self.assertRaises(xedit.EditError):
            xedit.parse_assignments(['title'])


class EditTests(LibraryTest):
    def setUp(self):
        LibraryTest.setUp(self)
        self.filenames = self.import_dois([JELLINEK, SHARED_ISSUE, OTHER_ISSUE])

    def article(self, doi):
        (filename,) = self.query("SELECT filename FROM article WHERE doi='%s'" % doi)[0]
        return self.settings.store.get_article_by_filename(filename)

    def edit(self, doi, *assignments):
        return cmd.edit(self.article(doi).filename, list(assignments))

    def output(self):
        return cmd._interaction.out.getvalue()

    def stored_files(self):
        return sorted(os.listdir(self.settings.doc_dir))

    def test_unedited_form_changes_nothing(self):
        for doi in (JELLINEK, SHARED_ISSUE, OTHER_ISSUE):
            with self.subTest(doi=doi):
                article = self.article(doi)
                self.assertEqual(xedit.changes(article, xedit.parse_form(xedit.form(article))), {})

    def test_title(self):
        self.assertTrue(self.edit(JELLINEK, 'title=Seismic Tremors and Magma Wagging'))
        self.assertEqual(self.article(JELLINEK).title, 'Seismic Tremors and Magma Wagging')
        self.assertIn('title={{Seismic Tremors and Magma Wagging}}',
                      cmd.bibtex([self.article(JELLINEK).filename], tex.BIBTEX_KEY))
        # The name doesn't use the title
        self.assertEqual(self.article(JELLINEK).filename, self.filenames[JELLINEK])

    def test_authors_rename_the_file(self):
        self.edit(JELLINEK, 'authors=Jellinek, A. M.')
        article = self.article(JELLINEK)
        self.assertEqual([(a.surname, a.given_name) for a in article.authors], [('Jellinek', 'A. M.')])
        self.assertEqual(article.filename, 'Jellinek-J-2011-10.1038\\nature09828.pdf')
        self.assertIn(article.filename, self.stored_files())
        self.assertNotIn(self.filenames[JELLINEK], self.stored_files())
        # 'Jellinek, A. Mark' and Bercovici are no longer anyone's authors
        self.assertEqual(self.query("SELECT surname FROM author WHERE id NOT IN "
                                    "(SELECT author_id FROM author_article)"), [])
        self.assertEqual(self.query("SELECT COUNT(*) FROM author WHERE surname='Bercovici'"), [(0,)])

    def test_removing_every_author(self):
        self.edit(JELLINEK, 'authors=')
        article = self.article(JELLINEK)
        self.assertEqual(list(article.authors), [])
        self.assertEqual(article.filename, 'Anonymous-J-2011-10.1038\\nature09828.pdf')

    def test_year(self):
        self.edit(JELLINEK, 'year=2010')
        article = self.article(JELLINEK)
        self.assertEqual(article.get_publication_year(), 2010)
        self.assertIn('year={2010}', cmd.bibtex([article.filename], tex.BIBTEX_KEY))
        self.assertEqual(article.filename, 'Jellinek,Bercovici-J-2010-10.1038\\nature09828.pdf')

    def test_pages(self):
        self.edit(JELLINEK, 'pages=522-526')
        self.assertEqual((self.article(JELLINEK).first_page, self.article(JELLINEK).last_page), (522, 526))
        self.edit(JELLINEK, 'pages=e78')
        self.assertEqual((self.article(JELLINEK).first_page, self.article(JELLINEK).last_page), ('e78', None))

    def test_the_venue_and_its_old_name(self):
        self.assertEqual(xedit.parse_assignments(['venue=AGU Fall Meeting 2015', 'Journal=X']), {'venue': 'X'})
        self.assertEqual(xedit.parse_form('venue: A\n'), {'venue': 'A'})
        self.assertEqual(xedit.parse_form('journal: B\n'), {'venue': 'B'})
        self.assertIn('venue: ', xedit.form(self.article(JELLINEK)))
        self.assertNotIn('journal: ', xedit.form(self.article(JELLINEK)))

    def test_a_venue_change_is_said(self):
        self.edit(JELLINEK, 'venue=Nature Geoscience')
        self.assertIn("Changed the venue 'Nature Geoscience' for all its entries", cmd._interaction.out.getvalue())
        self.assertEqual(self.article(JELLINEK).issue.journal.title, 'Nature Geoscience')
        with self.assertRaises(xedit.EditError) as e:
            xedit.changes(self.article(JELLINEK), {'venue': ''})
        self.assertIn('the venue cannot be empty', str(e.exception))

    def test_abbreviation_renames_every_article_in_the_journal(self):
        self.edit(JELLINEK, 'abbreviation=Nat')
        self.assertEqual(self.stored_files(), sorted(
            f.replace('-J-', '-Nat-') for f in self.filenames.values()))
        for doi in (JELLINEK, SHARED_ISSUE, OTHER_ISSUE):
            self.assertEqual(self.article(doi).issue.journal.abbreviation, 'Nat')

    def test_volume_moves_only_this_article(self):
        before = self.article(SHARED_ISSUE).issue.id
        self.edit(JELLINEK, 'volume=471')
        self.assertEqual(self.article(JELLINEK).issue.volume, '471')
        # Its issue partner stays where it was, and the dates moved with it
        self.assertEqual(self.article(SHARED_ISSUE).issue.id, before)
        self.assertEqual(self.article(SHARED_ISSUE).issue.volume, '470')
        self.assertEqual(self.article(JELLINEK).get_publication_year(), 2011)
        self.assertEqual(self.count('issue'), 3)

        def dates(doi):
            return sorted((p.media_type, p.year, p.month, p.day)
                          for p in self.article(doi).issue.publications.values())
        self.assertNotEqual(dates(SHARED_ISSUE), [])
        self.assertEqual(dates(JELLINEK), dates(SHARED_ISSUE))

    def test_emptied_issue_is_removed(self):
        self.edit(OTHER_ISSUE, 'issue=9999')
        self.assertEqual(self.count('issue'), 2)
        self.assertEqual(self.article(OTHER_ISSUE).issue.issue, '9999')

    def test_moving_into_an_existing_issue(self):
        shared = self.article(JELLINEK).issue
        other = self.article(OTHER_ISSUE).issue
        self.edit(OTHER_ISSUE, 'volume=%s' % shared.volume, 'issue=%s' % shared.issue)
        self.assertEqual(self.article(OTHER_ISSUE).issue.id, shared.id)
        self.assertEqual(self.query('SELECT COUNT(*) FROM issue WHERE id=%d' % other.id), [(0,)])

    def test_publisher_changes_the_book_for_its_chapters(self):
        self.import_dois([BOOK, CHAPTER])
        self.edit(CHAPTER, 'publisher=MIT Press')
        self.assertEqual(self.article(BOOK).issue.publisher, 'MIT Press')
        self.assertIn('every article in the same book', self.output())

    def test_conference_changes_the_volume_for_its_papers(self):
        self.edit(JELLINEK, 'type=proceedings-article', 'conference=AGU Fall Meeting',
                  'conference_location=San Francisco', 'conference_date=2010-12-13/2010-12-17')
        for doi in (JELLINEK, SHARED_ISSUE):
            issue = self.article(doi).issue
            self.assertEqual((issue.conference, issue.conference_location, issue.conference_date),
                             ('AGU Fall Meeting', 'San Francisco', '2010-12-13/2010-12-17'))
        self.assertIn('Changed conference, conference_location, conference_date for every article',
                      self.output())
        entry = cmd.bibtex([self.article(JELLINEK).filename], tex.BIBTEX_KEY)
        self.assertIn('  eventtitle={AGU Fall Meeting},\n', entry)
        self.assertIn('  address={San Francisco},\n', entry)
        self.assertIn('  eventdate={2010-12-13/2010-12-17},\n', entry)

    def test_conference_date_as_text_is_kept_but_not_exported(self):
        self.edit(JELLINEK, 'type=proceedings-article', 'conference_date=mid December 2010')
        self.assertEqual(self.article(JELLINEK).issue.conference_date, 'mid December 2010')
        self.assertNotIn('eventdate', cmd.bibtex([self.article(JELLINEK).filename], tex.BIBTEX_KEY))

    def test_conference_moves_with_the_article(self):
        self.edit(JELLINEK, 'conference=AGU Fall Meeting')
        self.edit(JELLINEK, 'volume=471')
        self.assertEqual(self.article(JELLINEK).issue.conference, 'AGU Fall Meeting')

    def test_book_title_moves_the_chapter(self):
        self.import_dois([BOOK, CHAPTER])
        self.edit(CHAPTER, 'book_title=Tectonic Faults')
        self.assertEqual(self.article(CHAPTER).issue.title, 'Tectonic Faults')
        self.assertEqual(self.article(BOOK).issue.title,
                         'Tectonic Faults: Agents of Change on a Dynamic Earth')

    def test_editors_and_type(self):
        self.edit(JELLINEK, 'editors=Smith, Jane', 'type=book-chapter')
        article = self.article(JELLINEK)
        self.assertEqual([e.surname for e in article.editors], ['Smith'])
        self.assertEqual([a.surname for a in article.authors], ['Jellinek', 'Bercovici'])
        self.assertTrue(cmd.bibtex([article.filename], tex.BIBTEX_KEY).startswith('@incollection'))

    def test_a_thesis(self):
        self.edit(JELLINEK, 'type=phd-thesis', 'journal=ETH Zurich')
        article = self.article(JELLINEK)
        self.assertEqual(article.type, 'phd-thesis')
        # An entry with a DOI is named by its journal, here the university, not its kind
        self.assertNotIn('-PhD-', article.filename)
        self.assertTrue(os.path.exists(os.path.join(self.settings.doc_dir, article.filename)))
        entry = cmd.bibtex([article.filename], tex.BIBTEX_KEY)
        self.assertTrue(entry.startswith('@phdthesis'), entry)
        self.assertIn('  school={ETH Zurich},\n', entry)

    def test_the_new_kinds(self):
        for kind, start in (('poster', '@misc'), ('slides', '@misc'), ('manual', '@manual'), ('other', '@misc')):
            with self.subTest(kind=kind):
                self.edit(JELLINEK, 'type=%s' % kind)
                article = self.article(JELLINEK)
                self.assertEqual(article.type, kind)
                self.assertTrue(cmd.bibtex([article.filename], tex.BIBTEX_KEY).startswith(start))

    def test_bad_values_change_nothing(self):
        for assignments in (['year=2O11'], ['type=letter'], ['title='], ['colour=blue'],
                            ['title=Fine', 'year=11'], ['authors=, Jack'], ['journal=']):
            with self.subTest(assignments=assignments):
                self.assertFalse(self.edit(JELLINEK, *assignments))
                self.assertEqual(self.article(JELLINEK).title,
                                 'Seismic tremors and magma wagging during explosive volcanism')
                self.assertEqual(self.article(JELLINEK).get_publication_year(), 2011)
        self.assertIn('Not changed', self.output())

    def test_no_changes(self):
        self.assertTrue(self.edit(JELLINEK, 'year=2011'))
        self.assertIn('No changes.', self.output())

    def test_unknown_file(self):
        self.assertFalse(cmd.edit('no-such-file.pdf', ['title=x']))
        self.assertIn('Unable to find article for file no-such-file.pdf', self.output())

    def test_rename_onto_an_existing_file_is_refused(self):
        taken = 'Jellinek-J-2011-10.1038\\nature09828.pdf'
        open(os.path.join(self.settings.doc_dir, taken), 'w').close()
        self.edit(JELLINEK, 'authors=Jellinek, A. M.')
        self.assertEqual(self.article(JELLINEK).filename, self.filenames[JELLINEK])
        self.assertIn('already exists', self.output())

    def test_in_an_editor(self):
        def edit(text):
            # As a person would: fix the title, leave the rest
            return text.replace('title: Seismic tremors and magma wagging during explosive volcanism',
                                'title: Seismic Tremors and Magma Wagging During Explosive Volcanism')
        with mock.patch.object(cmd._interaction, 'edit_text', side_effect=edit):
            self.assertTrue(cmd.edit(self.article(JELLINEK).filename))
        self.assertEqual(self.article(JELLINEK).title,
                         'Seismic Tremors and Magma Wagging During Explosive Volcanism')
        self.assertIn('Changed title.', self.output())

    def test_editor_form_mistake_changes_nothing(self):
        with mock.patch.object(cmd._interaction, 'edit_text', return_value='title: New\nyear 2010\n'):
            self.assertFalse(cmd.edit(self.article(JELLINEK).filename))
        self.assertEqual(self.article(JELLINEK).title,
                         'Seismic tremors and magma wagging during explosive volcanism')
