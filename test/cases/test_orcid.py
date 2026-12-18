"""
xlibris orcid --check: what orcid.org says of the library's ORCIDs, from
answers in the shape its public API gives, without asking it.  The ORCIDs
are ORCID's own examples, and the names made up.
"""
import argparse
import email.message
import io
import json
import unittest
import urllib.error
from unittest import mock

from .test_agent_import import AgentTest, load_script
from .test_authors import StoreTest, person, ORCID_A, ORCID_B
from . import test_client
import xlibris.client as client
import xlibris.orcid as xorcid

ORCID_C = '0000-0002-9079-593X'


def deprecated(old, new):
    """orcid.org's answer for a deprecated ORCID"""
    return json.dumps({
        'response-code': 301,
        'developer-message': '301 Moved Permanently: This account is deprecated. Please refer to account: '
                             'https://orcid.org/%s. ORCID https://orcid.org/%s' % (new, old),
        'user-message': 'This account is deprecated. Please refer to account: https://orcid.org/%s.' % new,
        'error-code': 9007,
        'more-info': 'https://members.orcid.org/api/resources/troubleshooting'})


def named(given, family):
    return json.dumps({'last-modified-date': None,
                       'name': {'given-names': {'value': given} if given else None,
                                'family-name': {'value': family} if family else None,
                                'credit-name': None, 'visibility': 'public'},
                       'other-names': {'other-name': []}, 'biography': None})


class AnswerTests(unittest.TestCase):
    def test_deprecated(self):
        self.assertEqual(xorcid.from_answer(ORCID_A, deprecated(ORCID_A, ORCID_B)), (xorcid.MOVED, ORCID_B))

    def test_redirected(self):
        self.assertEqual(xorcid.from_answer(ORCID_A, named('Dana', 'Quill'),
                                            'https://pub.orcid.org/v3.0/%s/person' % ORCID_B),
                         (xorcid.MOVED, ORCID_B))
        self.assertEqual(xorcid.from_answer(ORCID_A, named('Dana', 'Quill'),
                                            'https://pub.orcid.org/v3.0/%s/person' % ORCID_A),
                         (xorcid.OK, ('Dana', 'Quill')))

    def test_a_name_not_made_public(self):
        self.assertEqual(xorcid.from_answer(ORCID_A, json.dumps({'name': None})), (xorcid.OK, (None, None)))

    def test_missing_deactivated_and_errors(self):
        self.assertEqual(xorcid.from_answer(ORCID_A, json.dumps({'response-code': 404, 'user-message': 'Not found'})),
                         (xorcid.MISSING, None))
        self.assertEqual(xorcid.from_answer(ORCID_A, json.dumps({'response-code': 409, 'error-code': 9044,
                                                                 'user-message': 'This account is deactivated.'})),
                         (xorcid.DEACTIVATED, None))
        self.assertEqual(xorcid.from_answer(ORCID_A, '<html>')[0], xorcid.ERROR)


class RecordNameTests(unittest.TestCase):
    # Made-up names, written the ways the records of real people were
    def test_names_that_may_be_the_persons(self):
        import xlibris.authors as xa
        cases = [
            (('Dana', 'Quill Ashdown'), [('D. Quill', 'Ashdown')]),   # a compound surname split elsewhere
            (('Ezra', 'Birch'), [('E.', 'Birch Lowe')]),             # one surname part
            (('Fern', 'Koehl'), [('F.', 'Köhl')]),                   # an umlaut written out
            (('Fern', 'Weiss-Koehl'), [('F.', 'Weiß-Köhl')]),
            (('Gus', 'Hale'), [('Gus W.', 'Hale III')]),             # a suffix
            (('Hale', 'Gus'), [('G.', 'Hale')]),                     # fields swapped
            (('Ivy', 'Lowe'), [('I.', 'Marsh-Lowe')]),               # a changed name
            (('Ivy', 'Lowe'), [('I.', 'Marsh'), ('Ivy', 'Lowe')]),   # one of their spellings
        ]
        for (given, family), spellings in cases:
            self.assertTrue(xa.record_names_person(given, family, spellings), (given, family, spellings))
        self.assertFalse(xa.record_names_person('Ezra', 'Birch', [('Ezra', 'Ashdown')]))
        self.assertFalse(xa.record_names_person('Dana', 'Lowe', [('Dana', 'Lowell')]))

    def test_fields_the_wrong_way_round_are_read_the_right_way(self):
        import xlibris.authors as xa
        self.assertEqual(xa.record_name('HALE', 'Gus', [('G.', 'Hale')]), ('Gus', 'HALE'))
        self.assertEqual(xa.record_name('Gus', 'Hale', [('G.', 'Hale')]), ('Gus', 'Hale'))
        # Not when the family name is the person's too, though the given name is another of theirs
        self.assertEqual(xa.record_name('Lowe', 'Marsh', [('I.', 'Marsh'), ('I.', 'Lowe')]), ('Lowe', 'Marsh'))
        # A compound surname put in the given name's field
        self.assertEqual(xa.record_name('Quill Ashdown', 'Dana', [('D. Q.', 'Ashdown')]), ('Dana', 'Quill Ashdown'))


class LookupTests(unittest.TestCase):
    setUp = test_client.RequestTests.setUp
    urlopen = test_client.RequestTests.urlopen
    sleep = test_client.RequestTests.sleep

    def test_asked_for_json_at_the_public_api(self):
        self.answers = [named('Dana', 'Quill')]
        self.assertEqual(xorcid.lookup(ORCID_A), (xorcid.OK, ('Dana', 'Quill')))
        request = self.requests[-1]
        self.assertEqual(request.full_url, 'https://pub.orcid.org/v3.0/%s/person' % ORCID_A)
        self.assertEqual(request.get_header('Accept'), 'application/json')

    def test_a_refusal_with_a_body_is_read(self):
        headers = email.message.Message()
        self.answers = [urllib.error.HTTPError('https://pub.orcid.org/x', 409, 'Conflict', headers,
                                               io.BytesIO(deprecated(ORCID_A, ORCID_B).encode()))]
        self.assertEqual(xorcid.lookup(ORCID_A), (xorcid.MOVED, ORCID_B))

    def test_no_record(self):
        headers = email.message.Message()
        self.answers = [urllib.error.HTTPError('https://pub.orcid.org/x', 404, 'Not Found', headers, None)]
        self.assertEqual(xorcid.lookup(ORCID_A), (xorcid.MISSING, None))

    def test_paced(self):
        self.answers = [named('Dana', 'Quill'), named('Ezra', 'Ashdown')]
        xorcid.lookup(ORCID_A)
        xorcid.lookup(ORCID_B)
        self.assertEqual(self.sleeps, [client.HOST_INTERVALS['pub.orcid.org']])


class CheckTests(StoreTest):
    def check(self, answers, fix=False):
        asked = []

        def lookup(orcid):
            asked.append(orcid)
            return answers[orcid]
        found, fixed = xorcid.check(self.store, io.StringIO(), lookup=lookup, fix=fix)
        return found, fixed, asked

    def test_a_deprecated_orcid_is_reported_then_replaced(self):
        first = self.paper(person('Dana', 'Quill', ORCID_A))
        dana = self.links(first)[0][0]
        answers = {ORCID_A: (xorcid.MOVED, ORCID_B)}
        found, fixed, asked = self.check(answers)
        self.assertEqual((fixed, asked), (0, [ORCID_A]))
        [line] = found
        self.assertIn('%s is deprecated in favour of %s (--fix gives them it)' % (ORCID_A, ORCID_B), line)
        self.assertEqual(self.store.db.get_author(dana)['orcid'], ORCID_A)
        found, fixed, _ = self.check(answers, fix=True)
        self.assertEqual(fixed, 1)
        row = self.store.db.get_author(dana)
        self.assertEqual((row['orcid'], row['orcid_source']), (ORCID_B, 'orcid.org'))
        # A publisher's record never replaces orcid.org's word
        self.assertFalse(self.store.give_orcid(dana, ORCID_C, 'crossref'))

    def test_not_replaced_when_another_person_has_it(self):
        self.paper(person('Dana', 'Quill', ORCID_A))
        self.paper(person('D.', 'Quill', ORCID_B))
        found, fixed, _ = self.check({ORCID_A: (xorcid.MOVED, ORCID_B), ORCID_B: (xorcid.OK, ('D.', 'Quill'))},
                                     fix=True)
        self.assertEqual(fixed, 0)
        [line] = found
        self.assertRegex(line, r"which is #\d+ Quill, D\.'s: one person \(xlibris alias\)\?")

    def test_another_name(self):
        self.paper(person('Dana', 'Quill', ORCID_A), person('Ezra', 'Ashdown', ORCID_B))
        self.paper(person('Fern', 'Birch', ORCID_C))
        found, _, _ = self.check({ORCID_A: (xorcid.OK, ('Dana', 'Quíll')),
                                  ORCID_B: (xorcid.OK, ('Ezra', 'Birch')),
                                  ORCID_C: (xorcid.OK, (None, None))})
        # Quíll is Quill's name as the record has it; Birch is nobody's
        self.assertEqual(len(found), 2)
        self.assertIn('Quill, Dana: their ORCID record names them Quíll, Dana (--fix names them so)', found[0])
        self.assertIn("Ashdown, Ezra: the record %s is Birch, Ezra: not this person's name" % ORCID_B, found[1])

    def test_the_same_name_is_not_reported(self):
        self.paper(person('Dana', 'Quill', ORCID_A))
        found, _, asked = self.check({ORCID_A: (xorcid.OK, ('Dana', 'Quill'))})
        self.assertEqual((found, asked), ([], [ORCID_A]))

    def test_a_spelling_of_the_person_is_their_name(self):
        import xlibris.authors as xauthors
        self.paper(person('Dana', 'Quill', ORCID_A))
        self.paper(person('Dana', 'Quill-Ashdown'))
        xauthors.alias(self.store, ['Quill-Ashdown, Dana'], 'Quill, Dana')
        found, _, _ = self.check({ORCID_A: (xorcid.OK, ('Dana', 'Quill-Ashdown'))})
        [line] = found
        self.assertIn('names them Quill-Ashdown, Dana', line)

    def test_fix_gives_the_record_name_and_papers_keep_theirs(self):
        first = self.paper(person('D. Q.', 'Ashdown', ORCID_A))
        found, fixed, _ = self.check({ORCID_A: (xorcid.OK, ('Dana', 'Quill Ashdown'))}, fix=True)
        self.assertEqual(fixed, 1)
        self.assertIn('is now Quill Ashdown, Dana, as their ORCID record names them', found[0])
        pid = self.links(first)[0][0]
        row = self.store.db.get_author(pid)
        self.assertEqual((row['surname'], row['given_name'], row['orcid']), ('Quill Ashdown', 'Dana', ORCID_A))
        [printed] = self.store.get_printed_people(self.store.get_article(first.id))
        self.assertEqual((printed.surname, printed.given_name), ('Ashdown', 'D. Q.'))
        # Nothing more to say
        found, fixed, _ = self.check({ORCID_A: (xorcid.OK, ('Dana', 'Quill Ashdown'))}, fix=True)
        self.assertEqual((found, fixed), ([], 0))

    def test_fields_put_the_wrong_way_round(self):
        self.paper(person('D.', 'Quill', ORCID_A))
        found, _, _ = self.check({ORCID_A: (xorcid.OK, ('QUILL', 'Dana'))})
        [line] = found
        # Read the other way, and the capitals left as the owner wrote them
        self.assertIn('names them QUILL, Dana', line)

    def test_missing_deactivated_and_not_checked(self):
        self.paper(person('Dana', 'Quill', ORCID_A), person('Ezra', 'Ashdown', ORCID_B),
                   person('Fern', 'Birch', ORCID_C))
        found, _, _ = self.check({ORCID_A: (xorcid.MISSING, None), ORCID_B: (xorcid.DEACTIVATED, None),
                                  ORCID_C: (xorcid.ERROR, 'pub.orcid.org answered 500 error')})
        self.assertEqual(len(found), 3)
        self.assertIn('orcid.org has no record %s' % ORCID_A, found[0])
        self.assertIn('is deactivated', found[1])
        self.assertIn('not checked: pub.orcid.org answered 500', found[2])


class ScriptTests(AgentTest):
    def run_orcid(self, **kw):
        args = dict(backfill=False, check=False, fix=False)
        args.update(kw)
        out = io.StringIO()
        code = 0
        try:
            with mock.patch('sys.stdout', out), mock.patch('sys.stderr', out):
                load_script().orcid(argparse.Namespace(**args))
        except SystemExit as e:
            code = e.code
        return code, out.getvalue()

    def test_check_and_fix(self):
        store = self.settings.store
        pid = store.db.add_author('Dana', 'Quill', orcid=ORCID_A, orcid_source='crossref')
        answers = {ORCID_A: (xorcid.MOVED, ORCID_B)}
        with mock.patch.object(xorcid, 'lookup', answers.get):
            code, out = self.run_orcid(check=True)
            self.assertEqual(code, 1)
            self.assertIn('deprecated in favour of %s' % ORCID_B, out)
            code, out = self.run_orcid(check=True, fix=True)
            self.assertEqual(code, 0)
            self.assertIn('1 ORCID replaced', out)
        self.assertEqual(store.db.get_author(pid)['orcid'], ORCID_B)
        with mock.patch.object(xorcid, 'lookup', lambda o: (xorcid.OK, ('Dana', 'Quill'))):
            self.assertEqual(self.run_orcid(check=True)[0], 0)

    def test_options(self):
        self.assertEqual(self.run_orcid()[0], 2)
        self.assertEqual(self.run_orcid(fix=True)[0], 2)
        self.assertEqual(self.run_orcid(check=True, backfill=True)[0], 2)


if __name__ == '__main__':
    unittest.main()
