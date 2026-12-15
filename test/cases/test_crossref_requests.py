"""How xlibris asks CrossRef: who it is, how fast, and what it does when busy"""
import email.message
import io
import os
import re
import unittest
import urllib.error
from unittest import mock

from . import fixtures
import xlibris
import xlibris.crossref as crossref

SEMVER = re.compile(r'^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)'
                    r'(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$')


class Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def http_error(code, retry_after=None):
    headers = email.message.Message()
    if retry_after is not None:
        headers['Retry-After'] = retry_after
    return urllib.error.HTTPError('https://api.crossref.org/x', code, 'error', headers, None)


class RequestTests(unittest.TestCase):
    def setUp(self):
        self.requests = []
        self.answers = []
        self.sleeps = []
        self.clock = [1000.0]
        patches = [
            mock.patch.object(crossref.urllib.request, 'urlopen', self.urlopen),
            mock.patch.object(crossref.time, 'sleep', self.sleep),
            mock.patch.object(crossref.time, 'monotonic', lambda: self.clock[0]),
            mock.patch.object(crossref, '_last_request', None),
            mock.patch.object(crossref, 'contact_email', None),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def urlopen(self, request, timeout=None):
        self.requests.append(request)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return Response(answer.encode('utf-8'))

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.clock[0] += seconds

    def user_agent(self):
        return self.requests[-1].get_header('User-agent')

    # Who is asking
    def test_user_agent_names_xlibris_its_version_and_page(self):
        self.answers = ['<xml/>']
        crossref.fetch_unixref('10.1038/nature09828')
        self.assertEqual(self.user_agent(), 'xlibris/%s (%s)' % (xlibris.__version__, xlibris.PROJECT_URL))

    def test_user_agent_carries_the_email(self):
        self.assertTrue(crossref.set_contact_email(' someone@example.org '))
        self.answers = ['{"message": {"items": []}}']
        crossref.dois_for_bibliographic('Some title of a paper')
        self.assertEqual(self.user_agent(), 'xlibris/%s (%s; mailto:someone@example.org)'
                         % (xlibris.__version__, xlibris.PROJECT_URL))
        # Only in the header, not the URL
        self.assertNotIn('example.org', self.requests[-1].full_url)

    def test_something_else_is_not_sent_as_an_email(self):
        for bad in ('someone', 'a b@example.org', 'x@y', 'a@b.c; evil', 'a@b.c)'):
            self.assertFalse(crossref.set_contact_email(bad), bad)
            self.assertIsNone(crossref.contact_email)
        self.assertTrue(crossref.set_contact_email(''))
        self.assertIsNone(crossref.contact_email)

    # How fast
    def test_requests_are_spaced(self):
        self.answers = ['a', 'b', 'c']
        for doi in ('10.1/a', '10.1/b', '10.1/c'):
            crossref.fetch_unixref(doi)
        self.assertEqual(self.sleeps, [crossref.MIN_INTERVAL] * 2)

    def test_no_wait_when_requests_are_already_apart(self):
        self.answers = ['a', 'b']
        crossref.fetch_unixref('10.1/a')
        self.clock[0] += 5
        crossref.fetch_unixref('10.1/b')
        self.assertEqual(self.sleeps, [])

    # When busy
    def test_waits_as_told_and_retries(self):
        self.answers = [http_error(429, '7'), '<xml/>']
        self.assertEqual(crossref.fetch_unixref('10.1/a'), '<xml/>')
        self.assertIn(7, self.sleeps)
        self.assertEqual(len(self.requests), 2)

    def test_retry_after_as_a_date(self):
        wait = crossref._retry_after('Wed, 21 Oct 2099 07:28:00 GMT', 0)
        self.assertEqual(wait, crossref.MAX_WAIT)
        self.assertEqual(crossref._retry_after('Wed, 21 Oct 2015 07:28:00 GMT', 0), 2)

    def test_backs_off_without_retry_after(self):
        self.answers = [http_error(503), http_error(503), '<xml/>']
        crossref.fetch_unixref('10.1/a')
        self.assertEqual([s for s in self.sleeps if s >= 1], [2, 4])

    def test_gives_up_after_the_retries(self):
        self.answers = [http_error(429, '1')] * (crossref.MAX_RETRIES + 1)
        with self.assertLogs(xlibris.LOG, 'WARNING') as logs:
            self.assertIsNone(crossref.fetch_unixref('10.1/a'))
        self.assertEqual(len(self.requests), crossref.MAX_RETRIES + 1)
        self.assertIn('429', logs.output[-1])

    def test_waits_are_capped(self):
        self.assertEqual(crossref._retry_after('86400', 0), crossref.MAX_WAIT)

    def test_unknown_doi_is_not_retried(self):
        self.answers = [http_error(404)]
        self.assertIsNone(crossref.fetch_unixref('10.1/unknown'))
        self.assertEqual(len(self.requests), 1)

    def test_unreachable(self):
        self.answers = [urllib.error.URLError('no network')]
        with self.assertLogs(xlibris.LOG, 'WARNING'):
            self.assertEqual(crossref.dois_for_alternative_id('S0031920101002187'), [])


class VersionTests(unittest.TestCase):
    def test_semantic_version(self):
        self.assertRegex(xlibris.__version__, SEMVER)

    def test_the_package_takes_its_version_from_the_code(self):
        with open(os.path.join(os.path.dirname(fixtures.TEST_DIR), 'pyproject.toml')) as f:
            self.assertIn('version = { attr = "xlibris.__version__" }', f.read())
