"""
Checks CrossRef's live responses against the captured XML.  Skipped unless
XLIBRIS_LIVE_TESTS=1, since it needs the network.

Values may change upstream (a name spelled out, a corrected page), so they
are not compared.  What must not change is the format: every field xlibris
reads from a captured response it must still read from the live one.  When
this fails, refresh the captures with test/update_fixtures.py and look at
`git diff test/fixtures` to see what moved.
"""
import os
import unittest

from . import fixtures
import xlibris.crossref as crossref

LIVE = os.environ.get('XLIBRIS_LIVE_TESTS') == '1'


def fields(text):
    """Which fields xlibris reads from unixref text: name -> True if read."""
    try:
        a = crossref.parse_doi_xml(crossref.parse_unixref(text))
    except Exception as e:
        return {'parses': False, 'error': '%s: %s' % (type(e).__name__, e)}
    checks = {
        'doi': lambda: a.doi,
        'title': lambda: a.title,
        'url': lambda: a.url,
        'authors': lambda: [au for au in a.authors if au.surname],
        'first_page': lambda: a.first_page,
        'last_page': lambda: a.last_page,
        'publication_dates': lambda: a.publications,
        'journal': lambda: a.issue.journal.title,
        'issn': lambda: a.issue.journal.issn,
        'volume': lambda: a.issue.volume,
        'issue': lambda: a.issue.issue,
        'issue_dates': lambda: a.issue.publications,
        'editors': lambda: a.editors,
        'book_title': lambda: a.issue.title,
        'publisher': lambda: a.issue.publisher,
        'isbn': lambda: a.issue.isbn,
    }
    found = {'parses': True}
    for name, get in checks.items():
        try:
            found[name] = bool(get())
        except Exception:
            found[name] = False
    return found


@unittest.skipUnless(LIVE, 'set XLIBRIS_LIVE_TESTS=1 to check against live CrossRef')
class LiveFormatTests(unittest.TestCase):
    def test_live_responses_keep_the_captured_format(self):
        for doi in fixtures.captured_dois():
            with self.subTest(doi=doi):
                live = crossref.fetch_unixref(doi)
                self.assertIsNotNone(live, 'CrossRef no longer knows this DOI')
                captured = fields(fixtures.read_fixture(doi))
                current = fields(live)
                missing = [name for name, read in current.items()
                           if name != 'error' and captured.get(name) and not read]
                self.assertEqual(missing, [], 'read from the capture but not from live CrossRef. %s'
                                 % current.get('error', ''))

    def test_pii_lookups_still_find_their_dois(self):
        for pii in fixtures.captured_alternative_ids():
            with self.subTest(pii=pii):
                live = crossref.fetch_alternative_id(pii)
                self.assertIsNotNone(live, 'the lookup failed')
                captured = crossref.parse_works(fixtures.captured_alternative_id(pii))
                self.assertEqual([d.lower() for d in crossref.parse_works(live)],
                                 [d.lower() for d in captured])

    def test_title_searches_still_find_the_paper_first(self):
        # Later matches shift as CrossRef grows; the best one should not
        for title, captured in fixtures.captured_searches().items():
            with self.subTest(title=title):
                live = crossref.fetch_bibliographic(title, 5)
                self.assertIsNotNone(live, 'the search failed')
                self.assertEqual(crossref.parse_works(live)[0].lower(),
                                 crossref.parse_works(captured)[0].lower())
