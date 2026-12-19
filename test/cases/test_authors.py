"""
Authors as people: ORCIDs from the records, people who share a name, and
the operator's decisions (alias, different, assign), each of which can be
undone.  The names here are made up.
"""
import argparse
import io
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from . import fixtures
from .test_agent_import import AgentTest, load_script
import xlibris.authors as xauthors
import xlibris.command as cmd
import xlibris.lint as xlint
import xlibris.datacite as datacite
import xlibris.openalex as openalex
import xlibris.xlibris_db as xldb
import xlibris.xlibris_fs as xlfs
import xlibris.xlibris_store as xlstore

ORCID_A = '0000-0002-1825-0097'
ORCID_B = '0000-0001-5109-3700'


def person(given, surname, orcid=None, source='crossref'):
    p = xlstore.Author(given, surname)
    if orcid:
        p.orcid, p.orcid_source = orcid, source
    return p


class NameTests(unittest.TestCase):
    def test_orcids_are_normalized_and_checked(self):
        self.assertEqual(xauthors.normalize_orcid('https://orcid.org/' + ORCID_A), ORCID_A)
        self.assertEqual(xauthors.normalize_orcid('0000000218250097'), ORCID_A)
        self.assertEqual(xauthors.normalize_orcid('0000-0002-1694-233x'), '0000-0002-1694-233X')
        # A wrong check digit
        self.assertIsNone(xauthors.normalize_orcid('0000-0002-1825-0098'))
        self.assertIsNone(xauthors.normalize_orcid(None))

    def test_given_names_agree(self):
        agree = [('Dana Q.', 'D. Q.'), ('Dana Q.', 'D.'), ('DQ', 'Dana Q.'), ('Dana Q', 'Dana Q.'),
                 ('Léa', 'Lea')]
        agree += [('Jörg', 'Joerg'), ('Jörg', 'Jorg')]
        differ = [('Dana', 'Dora'), ('D. Q.', 'D. R.'), ('', 'D.'), ('Joerg', 'Jorg')]
        for a, b in agree:
            self.assertTrue(xauthors.given_names_agree(a, b), (a, b))
        for a, b in differ:
            self.assertFalse(xauthors.given_names_agree(a, b), (a, b))


class ConfirmTests(unittest.TestCase):
    def confirm(self, answers, terminal=True):
        asked = []
        i = __import__('xlibris.interaction', fromlist=['TerminalInteraction']).TerminalInteraction(io.StringIO())

        def read(q):
            asked.append(q)
            answer = answers.pop(0)
            if isinstance(answer, type) and issubclass(answer, BaseException):
                raise answer
            return answer
        i.read = read
        with mock.patch('sys.stdin') as stdin:
            stdin.isatty.return_value = terminal
            return i.confirm('Same? '), len(asked)

    def test_yes_no_and_asked_again(self):
        self.assertEqual(self.confirm(['y']), (True, 1))
        self.assertEqual(self.confirm([' YES ']), (True, 1))
        self.assertEqual(self.confirm(['n']), (False, 1))
        self.assertEqual(self.confirm(['', 'maybe', 'no']), (False, 3))

    def test_nobody_to_ask(self):
        self.assertEqual(self.confirm(['y'], terminal=False), (None, 0))
        self.assertEqual(self.confirm([EOFError]), (None, 1))


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.store = xlstore.XLibrisStore(xldb.XLibrisDB(os.path.join(self.dir, 'xlibris.sql3')))
        self.n = 0

    def paper(self, *people):
        """Stores a paper by people, Authors; returns it"""
        self.n += 1
        article = xlstore.Article('10.9999/paper.%d' % self.n, 'Paper %d' % self.n, None,
                                  'paper-%d.pdf' % self.n, 1, 2)
        article.issue = xlstore.Issue('1', '2')
        article.issue.journal = xlstore.Journal('A Journal', 'AJ')
        article.add_publication(xlstore.Publication('print', 2001, '', ''))
        for p in people:
            article.authors.append(p)
        self.store.store_article(article)
        return article

    def links(self, article):
        """[(person id, placed_by)] of the paper's authors, in order"""
        return [(self.store.person_id(l['author_id']), l['placed_by'])
                for l in sorted(self.store.db.get_article_links(article.id), key=lambda l: l['author_position'])]

    def people(self, given, surname):
        return xauthors.people_named(self.store, '%s, %s' % (surname, given))


class PlacementTests(StoreTest):
    def test_one_name_is_one_person(self):
        first = self.paper(person('Dana Q.', 'Quill'), person('Ezra', 'Ashdown'))
        second = self.paper(person('Dana Q.', 'Quill'))
        [dana] = self.people('Dana Q.', 'Quill')
        self.assertEqual(self.links(first)[0], (dana, 'new'))
        self.assertEqual(self.links(second), [(dana, 'name')])

    def test_two_orcids_are_two_people(self):
        self.paper(person('Dana', 'Quill', ORCID_A))
        later = self.paper(person('Dana', 'Quill', ORCID_B))
        self.assertEqual(len(self.people('Dana', 'Quill')), 2)
        self.assertEqual(self.links(later)[0][1], 'orcid')
        self.assertEqual(self.store.db.get_author_by_orcid(ORCID_B)['id'], self.links(later)[0][0])

    def test_an_orcid_joins_another_spelling(self):
        first = self.paper(person('Dana Q.', 'Quill', ORCID_A))
        later = self.paper(person('D. Q.', 'Quill', ORCID_A))
        self.assertEqual(self.links(later), [(self.links(first)[0][0], 'orcid')])
        [spelling] = self.store.db.get_spellings(self.links(first)[0][0])
        self.assertEqual((spelling['given_name'], spelling['orcid']), ('D. Q.', None))

    def test_an_orcid_comes_later(self):
        first = self.paper(person('Dana', 'Quill'))
        self.paper(person('Dana', 'Quill', ORCID_A))
        dana = self.links(first)[0][0]
        self.assertEqual(self.store.db.get_author(dana)['orcid'], ORCID_A)

    def test_openalex_never_replaces_a_publishers_orcid(self):
        first = self.paper(person('Dana', 'Quill', ORCID_A, 'crossref'))
        dana = self.links(first)[0][0]
        self.assertFalse(self.store.give_orcid(dana, ORCID_B, 'openalex'))
        self.assertEqual(self.store.db.get_author(dana)['orcid'], ORCID_A)
        # And a publisher's replaces OpenAlex's
        other = self.paper(person('Ezra', 'Ashdown', ORCID_B, 'openalex'))
        ezra = self.links(other)[0][0]
        self.assertTrue(self.store.give_orcid(ezra, '0000-0002-9079-593X', 'crossref'))
        self.assertEqual(self.store.db.get_author(ezra)['orcid_source'], 'crossref')

    def test_the_same_orcid_from_a_more_trusted_source_is_recorded_as_its(self):
        first = self.paper(person('Dana', 'Quill', ORCID_A, 'openalex'))
        dana = self.links(first)[0][0]
        self.paper(person('Dana', 'Quill', ORCID_A, 'crossref'))
        self.assertEqual(self.store.db.get_author(dana)['orcid_source'], 'crossref')
        # And not the other way
        self.paper(person('Dana', 'Quill', ORCID_A, 'openalex'))
        self.assertEqual(self.store.db.get_author(dana)['orcid_source'], 'crossref')

    def test_two_authors_of_one_paper_are_different_people(self):
        paper = self.paper(person('Dana', 'Quill'), person('Dana', 'Quill'))
        ids = [i for i, _ in self.links(paper)]
        self.assertEqual(len(set(ids)), 2)
        self.assertEqual(len(self.people('Dana', 'Quill')), 2)

    def two_danas(self):
        """Two people named Dana Quill: one with Ashdown, one with Birch, and more papers"""
        self.paper(person('Dana', 'Quill', ORCID_A), person('Ezra', 'Ashdown'))
        self.paper(person('Dana', 'Quill', ORCID_B), person('Fern', 'Birch'))
        self.paper(person('Dana', 'Quill', ORCID_B), person('Gil', 'Cole'))
        a = self.store.db.get_author_by_orcid(ORCID_A)['id']
        b = self.store.db.get_author_by_orcid(ORCID_B)['id']
        return a, b

    def test_coauthors_decide(self):
        a, b = self.two_danas()
        paper = self.paper(person('Dana', 'Quill'), person('Ezra', 'Ashdown'))
        self.assertEqual(self.links(paper)[0], (a, 'coauthors'))

    def test_otherwise_a_guess_the_one_with_most_papers(self):
        a, b = self.two_danas()
        paper = self.paper(person('Dana', 'Quill'), person('Hal', 'Dunmore'))
        self.assertEqual(self.links(paper)[0], (b, 'guess'))
        self.assertEqual([(p.filename, who) for p, who in xauthors.guesses(self.store)],
                         [(paper.filename, b)])

    def proposed(self, *people):
        """[(given, surname, person id, why)] proposed for a new paper by people"""
        self.n += 1
        article = xlstore.Article('10.9999/paper.%d' % self.n, 'Paper %d' % self.n, None,
                                  'paper-%d.pdf' % self.n, 1, 2)
        article.authors.extend(people)
        return [(p.given_name, p.surname, pid, why) for p, pid, why in self.store.proposed_people(article)]

    def test_a_name_nobody_has_exactly_is_a_new_person_unless_the_operator_says(self):
        first = self.paper(person('Suzan', 'van der Lee'))
        later = self.paper(person('Suzan', 'Van Der Lee'))
        self.assertNotEqual(self.links(later)[0][0], self.links(first)[0][0])
        self.assertEqual(self.links(later)[0][1], 'new')

    def test_a_name_written_differently_is_proposed(self):
        self.paper(person('Suzan', 'van der Lee'))
        [suzan] = self.people('Suzan', 'van der Lee')
        for given, surname in (('Suzan', 'Van Der Lee'), ('Suzan', 'van der Lée'), ('Suzan', 'van-der-Lee')):
            self.assertEqual(self.proposed(person(given, surname)), [(given, surname, suzan, 'written')])
        schmid = self.links(self.paper(person('D. W.', 'Schmid')))[0][0]
        self.assertEqual(self.proposed(person('D.W.', 'Schmid')), [('D.W.', 'Schmid', schmid, 'written')])
        # Nothing for a name someone has exactly, or an ORCID someone has
        self.assertEqual(self.proposed(person('Suzan', 'van der Lee')), [])
        self.paper(person('Ezra', 'Ashdown', ORCID_A))
        self.assertEqual(self.proposed(person('Ezra', 'ASHDOWN', ORCID_A)), [])

    def test_a_name_written_differently_with_another_orcid_is_not_proposed(self):
        self.paper(person('Suzan', 'van der Lee', ORCID_A))
        self.assertEqual(self.proposed(person('Suzan', 'Van Der Lee', ORCID_B)), [])

    def test_a_name_written_differently_by_two_people_needs_coauthors(self):
        a, b = self.two_danas()
        self.assertEqual(self.proposed(person('Dana', 'QUILL'), person('Fern', 'Birch')),
                         [('Dana', 'QUILL', b, 'written')])
        self.assertEqual(self.proposed(person('Dana', 'QUILL'), person('Hal', 'Dunmore')), [])

    def test_a_similar_name_with_coauthors_in_common_is_proposed(self):
        jed, laetitia = [i for i, _ in self.links(self.paper(person('Jed', 'Brown'),
                                                             person('Laetitia', 'Le Pourhiet')))]
        # Each has published with the other
        self.assertEqual(self.proposed(person('J.', 'Brown'), person('L.', 'Le Pourhiet')),
                         [('J.', 'Brown', jed, 'similar'), ('L.', 'Le Pourhiet', laetitia, 'similar')])
        # Without co-authors in common, or with a name that can't be theirs, nothing
        self.assertEqual(self.proposed(person('J.', 'Brown'), person('Hal', 'Dunmore')), [])
        self.assertEqual([x for x in self.proposed(person('Kim', 'Brown'), person('L.', 'Le Pourhiet'))
                          if x[1] == 'Brown'], [])

    def test_a_similar_name_is_not_proposed_with_another_orcid(self):
        self.paper(person('Jed', 'Brown', ORCID_B), person('Laetitia', 'Le Pourhiet'))
        self.assertEqual(self.proposed(person('J.', 'Brown', ORCID_A), person('Laetitia', 'Le Pourhiet')), [])

    def test_a_similar_name_of_two_people_both_with_coauthors_is_not_proposed(self):
        self.paper(person('Jed', 'Brown'), person('Laetitia', 'Le Pourhiet'))
        self.paper(person('Jan', 'Brown'), person('Laetitia', 'Le Pourhiet'))
        self.assertEqual(self.proposed(person('J.', 'Brown'), person('Laetitia', 'Le Pourhiet')), [])

    def test_nobody_already_on_the_paper_is_proposed(self):
        self.paper(person('Suzan', 'van der Lee'))
        # Suzan is on the paper by her exact name, so the other spelling is someone else
        self.assertEqual(self.proposed(person('Suzan', 'van der Lee'), person('Suzan', 'VAN DER LEE')), [])

    def test_nothing_is_proposed_for_an_entry_saved_again(self):
        paper = self.paper(person('Suzan', 'van der Lee'))
        self.paper(person('Dana', 'Quill'))
        again = xlstore.Article(paper.doi, paper.title, None, paper.filename, 1, 2)
        again.authors.append(person('Dana', 'QUILL'))
        self.assertEqual(self.store.proposed_people(again), [])

    def test_the_operators_assignment_is_kept_when_saved_again(self):
        a, b = self.two_danas()
        paper = self.paper(person('Dana', 'Quill'), person('Hal', 'Dunmore'))
        xauthors.assign(self.store, paper, '#%d' % b, '#%d' % a)
        self.assertEqual(self.links(paper)[0], (a, 'operator'))
        again = self.store.get_article(paper.id)
        again.authors   # read the authors, as an edit does
        self.store.store_article(again)
        self.assertEqual(self.links(paper)[0], (a, 'operator'))
        # Imported again from its record, the name unchanged
        fresh = xlstore.Article(paper.doi, paper.title, None, paper.filename, 1, 2)
        fresh.id = paper.id
        fresh.issue = paper.issue
        fresh.authors.extend([person('Dana', 'Quill'), person('Hal', 'Dunmore')])
        self.store.store_article(fresh)
        self.assertEqual(self.links(paper)[0], (a, 'operator'))


class DecisionTests(StoreTest):
    def test_alias_and_undo_exactly(self):
        one = self.paper(person('Dana Q.', 'Quill'))
        two = self.paper(person('D.', 'Quill'))
        dana, d = self.links(one)[0][0], self.links(two)[0][0]
        xauthors.alias(self.store, ['Quill, D.'], 'Quill, Dana Q.')
        self.assertEqual(self.links(two)[0][0], dana)
        self.assertEqual(self.store.paper_count(dana), 2)
        lines = xauthors.alias_undo(self.store, ['Quill, D.'])
        self.assertIn('with 1 paper', lines[0])
        self.assertEqual(self.links(two)[0][0], d)
        self.assertEqual(self.store.paper_count(dana), 1)

    def test_an_alias_made_by_an_older_xlibris_says_its_papers_moved(self):
        self.paper(person('Dana Q.', 'Quill'))
        dana = self.people('Dana Q.', 'Quill')[0]
        old = self.store.db.add_author('D.', 'Quill', alias_to=dana)
        [line] = xauthors.alias_undo(self.store, ['#%d' % old])
        self.assertIn('an older xlibris moved its papers', line)

    def test_alias_is_refused_for_different_orcids(self):
        self.paper(person('Dana', 'Quill', ORCID_A))
        self.paper(person('D.', 'Quill', ORCID_B))
        with self.assertRaisesRegex(xauthors.AuthorError, 'different ORCIDs'):
            xauthors.alias(self.store, ['Quill, D.'], 'Quill, Dana')

    def test_alias_moves_the_orcid_to_the_person(self):
        self.paper(person('Dana', 'Quill'))
        self.paper(person('D.', 'Quill', ORCID_A))
        xauthors.alias(self.store, ['Quill, D.'], 'Quill, Dana')
        self.assertEqual(self.store.db.get_author_by_orcid(ORCID_A)['given_name'], 'Dana')

    def test_different_hides_a_pair_from_lint_until_undone(self):
        self.paper(person('Dana Q.', 'Quill'))
        self.paper(person('D.', 'Quill'))
        dana, d = self.people('Dana Q.', 'Quill')[0], self.people('D.', 'Quill')[0]
        self.assertEqual(xauthors.similar(self.store), [(dana, d, False)])
        xauthors.different(self.store, ['Quill, Dana Q.', 'Quill, D.'], '2026-12-17T10:00:00')
        self.assertEqual(xauthors.similar(self.store), [])
        self.assertEqual(xauthors.similar(self.store, ignore_affirmed=True), [(dana, d, True)])
        with self.assertRaisesRegex(xauthors.AuthorError, 'affirmed'):
            xauthors.alias(self.store, ['Quill, D.'], 'Quill, Dana Q.')
        xauthors.different_undo(self.store, ['#%d' % dana, '#%d' % d])
        self.assertEqual(xauthors.similar(self.store), [(dana, d, False)])

    def test_pairs_join_into_groups(self):
        self.assertEqual(xauthors.groups([(1, 5, False), (5, 9, False), (2, 3, False), (7, 9, True)]),
                         [[1, 5, 7, 9], [2, 3]])
        self.assertEqual(xauthors.groups([]), [])

    def test_an_affirmation_goes_with_a_person_who_leaves(self):
        self.paper(person('Dana Q.', 'Quill'))
        two = self.paper(person('D.', 'Quill'))
        xauthors.different(self.store, ['Quill, Dana Q.', 'Quill, D.'], '2026-12-17T10:00:00')
        self.store.remove_article(self.store.get_article(two.id))
        self.assertEqual(self.store.db.get_distinct(), [])

    def test_similar_leaves_out_who_cant_be_one(self):
        # Co-authors
        self.paper(person('Dana', 'Quill'), person('D.', 'Quill'))
        # Different ORCIDs
        self.paper(person('Ezra', 'Ashdown', ORCID_A))
        self.paper(person('E.', 'Ashdown', ORCID_B))
        # Given names that disagree
        self.paper(person('Fern', 'Birch'))
        self.paper(person('Fay', 'Birch'))
        self.assertEqual(xauthors.similar(self.store), [])

    def test_similar_person(self):
        self.paper(person('Dana Q.', 'Quill'))
        [dana] = self.people('Dana Q.', 'Quill')
        self.assertEqual(xauthors.similar_person(self.store, 'Dana', 'QUILL'), dana)
        self.assertEqual(xauthors.similar_person(self.store, 'D.', 'Quill'), dana)
        # Someone has exactly the name: placed as any name is
        self.assertIsNone(xauthors.similar_person(self.store, 'Dana Q.', 'Quill'))
        self.assertIsNone(xauthors.similar_person(self.store, 'Dora', 'Quill'))
        self.assertIsNone(xauthors.similar_person(self.store, '', 'Quill'))
        self.assertIsNone(xauthors.similar_person(self.store, 'Dana', 'Quill', used=[dana]))
        # Two it may be
        self.paper(person('Dana R.', 'Quill'))
        self.assertIsNone(xauthors.similar_person(self.store, 'Dana', 'Quill'))

    def test_the_alias_command_joins_under_the_fullest_name(self):
        self.paper(person('D.', 'Quill'))
        self.paper(person('Dana Q.', 'Quill'))
        self.paper(person('Dana', "O'Quill"))
        self.paper(person('D.', "O'Quill"))
        d, dana = self.people('D.', 'Quill')[0], self.people('Dana Q.', 'Quill')[0]
        command, why = xauthors.alias_command(self.store, [d, dana])
        self.assertIsNone(why)
        self.assertEqual(command, "xlibris alias 'Quill, D. #%d' 'Quill, Dana Q. #%d'" % (d, dana))
        # Quoted for the shell
        o = sorted(xauthors.people_with_surname(self.store, "O'Quill"))
        command, _ = xauthors.alias_command(self.store, o)
        import shlex
        self.assertIn(shlex.quote("O'Quill, Dana #%d" % self.people('Dana', "O'Quill")[0]), command)
        names = shlex.split(command)[2:]
        self.assertEqual(names[-1], "O'Quill, Dana #%d" % self.people('Dana', "O'Quill")[0])
        xauthors.alias(self.store, names[:-1], names[-1])
        self.assertEqual(len(xauthors.people_with_surname(self.store, "O'Quill")), 1)

    def test_the_alias_command_joins_under_the_orcid_holder(self):
        self.paper(person('Lars', 'Ruepke', ORCID_A))
        self.paper(person('Lars H.', 'Ruepke'))
        holder, other = self.people('Lars', 'Ruepke')[0], self.people('Lars H.', 'Ruepke')[0]
        command, _ = xauthors.alias_command(self.store, [holder, other])
        self.assertEqual(command, "xlibris alias 'Ruepke, Lars H. #%d' 'Ruepke, Lars #%d'" % (other, holder))
        # With two holders, they are two people; with none, the fullest name
        self.paper(person('L.', 'Ruepke'))
        d = self.people('L.', 'Ruepke')[0]
        command, _ = xauthors.alias_command(self.store, [other, d])
        self.assertTrue(command.endswith("'Ruepke, Lars H. #%d'" % other), command)

    def test_umlauts_written_out_or_not(self):
        self.paper(person('Lars H.', 'Rüpke'))
        self.paper(person('L.', 'Ruepke'))
        self.paper(person('Lars', 'Rupke'))
        self.paper(person('Jörg', 'Weiß'))
        self.paper(person('Joerg', 'Weiss'))
        ruepke = self.people('Lars H.', 'Rüpke') + self.people('L.', 'Ruepke') + self.people('Lars', 'Rupke')
        weiss = self.people('Jörg', 'Weiß') + self.people('Joerg', 'Weiss')
        self.assertEqual(xauthors.groups(xauthors.similar(self.store)), [sorted(ruepke), sorted(weiss)])
        # Ruepke and Rupke aren't one name, but each may be Rüpke
        self.assertFalse(xauthors.same_surname('Ruepke', 'Rupke'))
        self.assertTrue(xauthors.same_surname('Rüpke', 'Rupke') and xauthors.same_surname('Rüpke', 'Ruepke'))
        self.assertEqual(sorted(xauthors.people_with_surname(self.store, 'Ruepke')), sorted(ruepke[:2]))
        # Each pair once, though Köhl and Köhl share both forms
        self.paper(person('Dana', 'Köhl'))
        self.paper(person('D.', 'Köhl'))
        pairs = [(a, b) for a, b, _ in xauthors.similar(self.store)]
        # Rüpke with Ruepke and with Rupke, Weiß with Weiss, Köhl with Köhl
        self.assertEqual(len(pairs), 2 + 1 + 1)
        self.assertEqual(len(pairs), len(set(pairs)))

    def test_a_typed_name_with_an_umlaut_written_out(self):
        self.paper(person('Lars H.', 'Rüpke'))
        [lars] = self.people('Lars H.', 'Rüpke')
        self.assertEqual(xauthors.similar_person(self.store, 'Lars H.', 'Ruepke'), lars)
        self.assertEqual(xauthors.similar_person(self.store, 'Jörg', 'Rüpke'), None)

    def test_no_alias_command_for_people_who_cant_all_be_one(self):
        # D. may be either, but Dana Q. and Dana R. wrote a paper together
        self.paper(person('D.', 'Quill'))
        self.paper(person('Dana Q.', 'Quill'), person('Dana R.', 'Quill'))
        group = sorted(xauthors.people_with_surname(self.store, 'Quill'))
        self.assertEqual(xauthors.groups(xauthors.similar(self.store)), [group])
        command, why = xauthors.alias_command(self.store, group)
        self.assertIsNone(command)
        self.assertIn('authors of the same paper', why)

    def test_rename_keeps_each_papers_printed_name_and_is_undone(self):
        one = self.paper(person('D. Q.', 'Quill'), person('Ezra', 'Ashdown'))
        two = self.paper(person('Dana', 'Quill'))
        xauthors.alias(self.store, ['Quill, Dana'], 'Quill, D. Q.')
        pid = self.links(one)[0][0]
        printed = lambda a: [(p.surname, p.given_name) for p in self.store.get_printed_people(self.store.get_article(a.id))]
        before = {r['id']: (r['given_name'], r['surname'], r['alias_to']) for r in self.store.db.get_all_author()}
        [line] = xauthors.rename(self.store, 'Quill, D. Q.', 'Quill Birch, Dana')
        self.assertIn("is now #%d Quill Birch, Dana" % pid, line)
        self.assertIn("xlibris rename #%d 'Quill, D. Q.' names them back" % pid, line)
        self.assertEqual(self.links(one)[0][0], pid)
        self.assertEqual(self.store.get_author(pid).surname, 'Quill Birch')
        self.assertEqual(printed(one), [('Quill', 'D. Q.'), ('Ashdown', 'Ezra')])
        self.assertEqual(printed(two), [('Quill', 'Dana')])
        # Back: the same names, on the same rows for the person and the papers' spellings
        xauthors.rename(self.store, '#%d' % pid, 'Quill, D. Q.')
        after = {r['id']: (r['given_name'], r['surname'], r['alias_to']) for r in self.store.db.get_all_author()}
        self.assertEqual(after, before)
        self.assertEqual(printed(one), [('Quill', 'D. Q.'), ('Ashdown', 'Ezra')])

    def test_rename_to_a_spelling_makes_it_the_persons_own(self):
        self.paper(person('D. Q.', 'Quill'))
        two = self.paper(person('Dana', 'Quill'))
        xauthors.alias(self.store, ['Quill, Dana'], 'Quill, D. Q.')
        [pid] = self.people('D. Q.', 'Quill')
        xauthors.rename(self.store, '#%d' % pid, 'Quill, Dana')
        self.assertEqual(len(self.store.db.get_spellings(pid)), 1)
        self.assertEqual(self.store.db.get_article_links(two.id)[0]['author_id'], pid)
        self.assertEqual(self.people('Dana', 'Quill'), [pid])

    def test_rename_reuses_a_spelling_of_the_old_name(self):
        # Two people named Dana Quill, joined: the person has a spelling of their own name
        first = self.paper(person('Dana', 'Quill'), person('Ezra', 'Ashdown'))
        second = self.paper(person('Dana', 'Quill'), person('Fern', 'Birch'))
        dana = self.links(first)[0][0]
        xauthors.assign(self.store, second, 'Quill, Dana', 'new')
        other = self.links(second)[0][0]
        xauthors.alias(self.store, ['#%d' % other], '#%d' % dana)
        xauthors.rename(self.store, '#%d' % dana, 'Birch, Dana')
        [spelling] = self.store.db.get_spellings(dana)
        self.assertEqual((spelling['id'], spelling['surname']), (other, 'Quill'))
        self.assertEqual(self.store.db.get_article_links(first.id)[0]['author_id'], other)

    def test_rename_refusals(self):
        self.paper(person('Dana', 'Quill'))
        with self.assertRaisesRegex(xauthors.AuthorError, 'no surname'):
            xauthors.rename(self.store, 'Quill, Dana', ', Dana')
        self.assertIn('already named so', xauthors.rename(self.store, 'Quill, Dana', 'Quill, Dana')[0])

    def test_a_person_without_papers_of_their_own_is_renamed_in_place(self):
        first = self.paper(person('Dana', 'Quill'))
        [pid] = self.people('Dana', 'Quill')
        self.paper(person('D.', 'Quill'))
        xauthors.alias(self.store, ['Quill, D.'], 'Quill, Dana')
        self.store.remove_article(self.store.get_article(first.id))
        xauthors.rename(self.store, '#%d' % pid, 'Quill, Dana Q.')
        self.assertEqual([(r['given_name'], r['surname']) for r in self.store.db.get_spellings(pid)], [('D.', 'Quill')])

    def test_bibtex_cites_the_name_each_paper_printed(self):
        import xlibris.tex as xtex
        self.paper(person('Dana Q.', 'Quill'))
        two = self.paper(person('D.', 'Quill'), person('Ezra', 'Ashdown'))
        xauthors.alias(self.store, ['Quill, D.'], 'Quill, Dana Q.')
        xauthors.rename(self.store, 'Quill, Dana Q.', 'Birch, Dana')
        article = self.store.get_article(two.id)
        # The person is Birch now, but the paper printed Quill
        self.assertEqual(article.authors[0].surname, 'Birch')
        [(key, entry)] = xtex.article_to_bibtex([article]).items()
        self.assertTrue(key.startswith('quill'), key)
        self.assertIn('author={Quill, D. and Ashdown, Ezra}', entry)

    def test_a_shared_name_is_refused_with_the_candidates(self):
        self.paper(person('Dana', 'Quill'), person('Dana', 'Quill'))
        with self.assertRaisesRegex(xauthors.AuthorError, r'is 2 people: #\d+ Quill, Dana .*#\d+ Quill, Dana'):
            xauthors.one_person(self.store, 'Quill, Dana')
        # As the mount names their folders
        first = self.people('Dana', 'Quill')[0]
        self.assertEqual(xauthors.one_person(self.store, 'Quill, Dana #%d' % first), first)

    def test_assign_to_a_new_person_and_back(self):
        a = self.paper(person('Dana', 'Quill'), person('Ezra', 'Ashdown'))
        b = self.paper(person('Dana', 'Quill'), person('Fern', 'Birch'))
        dana = self.links(a)[0][0]
        xauthors.assign(self.store, b, 'Quill, Dana', 'new')
        other = self.links(b)[0][0]
        self.assertNotEqual(other, dana)
        self.assertEqual(self.links(b)[0][1], 'operator')
        self.assertEqual(len(self.people('Dana', 'Quill')), 2)
        # Back again: the new person, now without papers, goes
        xauthors.assign(self.store, b, '#%d' % other, '#%d' % dana)
        self.assertEqual(self.people('Dana', 'Quill'), [dana])

    def test_a_spelling_keeps_its_person_when_the_last_paper_goes(self):
        self.paper(person('Dana Q.', 'Quill'))
        two = self.paper(person('D.', 'Quill'))
        xauthors.alias(self.store, ['Quill, D.'], 'Quill, Dana Q.')
        self.store.remove_article(self.store.get_article(two.id))
        self.assertEqual(len(self.store.db.get_all_author()), 1)

    def test_the_person_stays_while_a_spelling_has_papers(self):
        one = self.paper(person('Dana Q.', 'Quill'))
        self.paper(person('D.', 'Quill'))
        xauthors.alias(self.store, ['Quill, D.'], 'Quill, Dana Q.')
        self.store.remove_article(self.store.get_article(one.id))
        self.assertEqual(len(self.store.db.get_all_author()), 2)
        self.assertEqual(xauthors.people_named(self.store, 'Quill, D.'),
                         xauthors.people_named(self.store, 'Quill, Dana Q.'))


class BackfillTests(StoreTest):
    def test_records_then_openalex_fill_in_and_disagreements_are_reported(self):
        one = self.paper(person('Dana', 'Quill'), person('Ezra', 'Ashdown'))
        two = self.paper(person('Fern', 'Birch'), person('Gil', 'Cole'))
        three = self.paper(person('Hal', 'Dunmore', ORCID_A))
        dana, ezra = [i for i, _ in self.links(one)]
        fern, gil = [i for i, _ in self.links(two)]
        hal = self.links(three)[0][0]
        records = {one.doi: [person('Dana', 'Quill', ORCID_B), person('Ezra', 'Someone else', ORCID_A)],
                   # Hal's ORCID given to Gil: reported, not changed
                   two.doi: [person('Fern', 'Birch'), person('Gil', 'Cole', ORCID_A)]}
        asked = []

        def record_for(doi):
            if doi not in records:
                return None
            article = xlstore.Article(doi, 'x', None, 'x.pdf', None, None)
            article.authors.extend(records[doi])
            return article

        def works_for(dois):
            asked.append(sorted(dois))
            return {two.doi.lower(): {'authorships': [
                {'author': {'orcid': 'https://orcid.org/0000-0002-9079-593X', 'display_name': 'Fern Birch'}}]}}

        out = io.StringIO()
        given, conflicts = xauthors.backfill(self.store, record_for, works_for, out)
        orcid = lambda pid: self.store.db.get_author(pid)['orcid']
        self.assertEqual((orcid(dana), orcid(ezra), orcid(fern), orcid(gil), orcid(hal)),
                         (ORCID_B, None, '0000-0002-9079-593X', None, ORCID_A))
        self.assertEqual(self.store.db.get_author(fern)['orcid_source'], 'openalex')
        self.assertEqual(given, 2)
        # OpenAlex is asked only about papers with someone still without one
        self.assertEqual(asked, [sorted([one.doi.lower(), two.doi.lower()])])
        self.assertEqual(len(conflicts), 1)
        self.assertRegex(conflicts[0], r'gives #%d Cole, Gil the ORCID %s, which is #%d Dunmore, Hal' % (gil, ORCID_A, hal))

    def test_openalex_batches(self):
        sent = []
        with mock.patch.object(openalex, 'fetch_works', lambda dois: sent.append(len(dois)) or json.dumps(
                {'results': [{'doi': 'https://doi.org/' + d.upper()} for d in dois]})):
            found = openalex.works_for(['10.9999/%d' % n for n in range(120)])
        self.assertEqual(sent, [50, 50, 20])
        self.assertEqual(len(found), 120)
        self.assertIn('10.9999/7', found)
        with mock.patch.object(openalex, 'fetch_works', lambda dois: None):
            self.assertEqual(openalex.works_for(['10.9999/1']), {})


class MountTests(StoreTest):
    def test_people_who_share_a_name_have_their_own_folders(self):
        self.paper(person('Dana', 'Quill'), person('Dana', 'Quill'))
        self.paper(person('Ezra', 'Ashdown'))
        index = xlfs.Index(self.store, self.dir)
        names = sorted(index.dirs[xlfs.AUTHOR])
        self.assertEqual(len([n for n in names if n.startswith('Quill, Dana #')]), 2)
        self.assertIn('Ashdown, Ezra', names)


class RecordTests(unittest.TestCase):
    def test_crossref_gives_orcids(self):
        article = fixtures.parse_fixture('10.31223/X51K5G')
        found = [(a.surname, a.orcid, a.orcid_source) for a in article.authors if a.orcid]
        self.assertEqual(found, [('Padrón-Navarta', '0000-0003-1005-0012', 'crossref')])

    def test_datacite_gives_orcids(self):
        creator = {'name': 'Quill, Dana', 'givenName': 'Dana', 'familyName': 'Quill',
                   'nameIdentifiers': [{'nameIdentifier': 'https://orcid.org/' + ORCID_A,
                                        'nameIdentifierScheme': 'ORCID'}]}
        p = datacite.person(creator)
        self.assertEqual((p.surname, p.orcid, p.orcid_source), ('Quill', ORCID_A, 'datacite'))

    def test_openalex_fills_in_by_order_and_surname(self):
        path = os.path.join(fixtures.OPENALEX_WORKS_DIR, '10.48550%2FarXiv.2001.03852.json')
        with open(path, encoding='utf-8') as f:
            text = f.read()
        record = json.loads(text)
        names = [a['author']['display_name'].rsplit(' ', 1) for a in record['authorships']]
        article = xlstore.Article('10.48550/arXiv.2001.03852', 'x', None, 'x.pdf', None, None)
        article.authors.extend(xlstore.Author(g, s) for g, s in names)
        # One whose surname OpenAlex doesn't show is left out
        article.authors[1].surname = 'Someone'
        article.authors[2].orcid, article.authors[2].orcid_source = ORCID_A, 'crossref'
        self.assertEqual(openalex.orcids_for(article, text), 2)
        self.assertEqual([a.orcid_source for a in article.authors], ['openalex', None, 'crossref', 'openalex'])
        self.assertEqual(article.authors[0].orcid, '0000-0003-2889-1493')
        self.assertEqual(article.authors[2].orcid, ORCID_A)


class ScriptTests(AgentTest):
    def run_script(self, name, **kw):
        out, err = io.StringIO(), io.StringIO()
        code = 0
        try:
            with mock.patch('sys.stdout', out), mock.patch('sys.stderr', err):
                getattr(load_script(), name)(argparse.Namespace(**kw))
        except SystemExit as e:
            code = e.code
        return code, out.getvalue() + err.getvalue()

    def test_lint_counts_people_who_may_be_one_but_not_those_affirmed(self):
        found = {k: [] for k in ('copies', 'versions', 'not_imported', 'missing', 'placeholders',
                                 'guessed_authors')}
        found['similar_authors'] = []
        self.assertEqual(xlint.report(found, io.StringIO()), 0)
        store = self.settings.store
        a, b = store.db.add_author('Dana', 'Quill'), store.db.add_author('D.', 'Quill')
        found['similar_authors'] = [(a, b, True)]
        self.assertEqual(xlint.report(found, io.StringIO()), 0)
        found['similar_authors'] = [(a, b, False)]
        self.assertEqual(xlint.report(found, io.StringIO()), 1)

    def test_an_import_asks_openalex_for_missing_orcids(self):
        from .test_agent_import import PROXY_DOI
        from .test_duplicates import DuplicateTest
        asked = []
        with mock.patch.object(openalex, 'orcids_for', lambda article: asked.append(article.doi)):
            cmd.import_file(DuplicateTest.copy(self), PROXY_DOI)
        self.assertEqual(asked, [PROXY_DOI])
        self.settings.orcids_from_openalex = False
        asked.clear()
        with mock.patch.object(openalex, 'orcids_for', lambda article: asked.append(article.doi)):
            cmd.import_file(DuplicateTest.copy(self, mark='again'), PROXY_DOI)
        self.assertEqual(asked, [])

    def import_with_a_name_written_differently(self, answer):
        """Imports PROXY_DOI, whose first author is in the library already under another case"""
        from .test_agent_import import PROXY_DOI
        from .test_duplicates import DuplicateTest
        store = self.settings.store
        made = []

        def differently(article):
            first = article.authors[0]
            made.append(store.db.add_author(first.given_name, first.surname))
            first.surname = first.surname.upper()
        cmd._interaction.asked = []
        cmd._interaction.confirm = lambda q: cmd._interaction.asked.append(q) or answer
        with mock.patch.object(openalex, 'orcids_for', differently):
            cmd.import_file(DuplicateTest.copy(self), PROXY_DOI)
        entry = store.get_article_by_doi(PROXY_DOI)
        link = [l for l in store.db.get_article_links(entry.id) if l['author_position'] == 0][0]
        return made[0], store.person_id(link['author_id']), link['placed_by'], cmd._interaction.out.getvalue()

    def test_an_import_asks_and_yes_joins_the_person(self):
        existing, placed, by, said = self.import_with_a_name_written_differently(True)
        self.assertEqual((placed, by), (existing, 'operator'))
        self.assertEqual(len(cmd._interaction.asked), 1)
        self.assertIn('the same name written differently', said)
        self.assertIn('is taken as #%d' % existing, said)

    def test_an_import_asks_and_no_makes_a_new_person(self):
        existing, placed, by, said = self.import_with_a_name_written_differently(False)
        self.assertNotEqual(placed, existing)
        self.assertEqual(by, 'new')
        self.assertIn('is a new person; xlibris lint lists them beside', said)

    def test_an_import_with_nobody_to_ask_makes_a_new_person(self):
        existing, placed, by, said = self.import_with_a_name_written_differently(None)
        self.assertNotEqual(placed, existing)
        self.assertIn('(nobody at a terminal to ask)', said)

    def test_alias_different_and_lint(self):
        store = self.settings.store
        for n, given in enumerate(('Dana Q.', 'D.')):
            article = xlstore.Article('10.9999/p.%d' % n, 'P', None, 'p-%d.pdf' % n, 1, 2)
            article.issue = xlstore.Issue('1', '2')
            article.issue.journal = xlstore.Journal('A Journal', 'AJ')
            article.authors.append(person(given, 'Quill'))
            store.store_article(article)
        code, out = self.run_script('lint', fix=False)
        self.assertEqual(code, 1)
        self.assertRegex(out, r'may be one person.*\n  #\d+ Quill, Dana Q\. \(1\);  #\d+ Quill, D\. \(1\)\n'
                              r"    xlibris alias 'Quill, D\. #\d+' 'Quill, Dana Q\. #\d+'\n")
        code, out = self.run_script('different', names=['Quill, Dana Q.', 'Quill, D.'], undo=False)
        self.assertEqual(code, 0, out)
        code, out = self.run_script('lint', fix=False)
        self.assertNotIn('Quill', out)
        code, out = self.run_script('lint', fix=False, ignore_affirmed=True)
        self.assertRegex(out, r'\[affirmed different: #\d+ and #\d+\]')
        # No command to join people affirmed different, nor why there is none
        self.assertNotIn('xlibris alias', out)
        self.assertNotIn('no one command', out)
        code, out = self.run_script('alias', names=['Quill, D.', 'Quill, Dana Q.'], undo=False)
        self.assertEqual(code, 1)
        self.assertIn('Not changed', out)
        code, out = self.run_script('authors', query='Quill')
        self.assertRegex(out, r'different from #\d+ Quill, D\. \(affirmed 20')
        code, out = self.run_script('rename', person='Quill, Dana Q.', new_name='Birch, Dana')
        self.assertEqual(code, 0, out)
        self.assertRegex(out, r'is now #\d+ Birch, Dana')
        code, out = self.run_script('rename', person='Quill, Nobody', new_name='Birch, Dana')
        self.assertEqual(code, 1)
        self.assertIn('Not changed: no author Quill, Nobody', out)


if __name__ == '__main__':
    unittest.main()
