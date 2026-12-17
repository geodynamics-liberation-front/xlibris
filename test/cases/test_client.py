"""How xlibris asks CrossRef and Unpaywall: who it is, how fast, and what it does when busy"""
import email.message
import io
import os
import re
import unittest
import urllib.error
from unittest import mock

from . import fixtures
import xlibris
import xlibris.client as client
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
        self.browser = client.BROWSER_USER_AGENT
        self.sleeps = []
        self.clock = [1000.0]
        patches = [
            mock.patch.object(client.urllib.request, 'urlopen', self.urlopen),
            mock.patch.object(client.time, 'sleep', self.sleep),
            mock.patch.object(client.time, 'monotonic', lambda: self.clock[0]),
            mock.patch.object(client, '_last_request', {}),
            mock.patch.object(client, '_browser_hosts', set()),
            mock.patch.object(client, 'browser_user_agent', lambda: self.browser),
            mock.patch.object(client, 'user_email', None),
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
        self.assertTrue(client.set_user_email(' someone@example.org '))
        self.answers = ['{"message": {"items": []}}']
        crossref.dois_for_bibliographic('Some title of a paper')
        self.assertEqual(self.user_agent(), 'xlibris/%s (%s; mailto:someone@example.org)'
                         % (xlibris.__version__, xlibris.PROJECT_URL))
        # Only in the header, not the URL
        self.assertNotIn('example.org', self.requests[-1].full_url)

    def test_something_else_is_not_sent_as_an_email(self):
        for bad in ('someone', 'a b@example.org', 'x@y', 'a@b.c; evil', 'a@b.c)'):
            self.assertFalse(client.set_user_email(bad), bad)
            self.assertIsNone(client.user_email)
        self.assertTrue(client.set_user_email(''))
        self.assertIsNone(client.user_email)

    # How fast
    def test_requests_are_spaced(self):
        self.answers = ['a', 'b', 'c']
        for doi in ('10.1/a', '10.1/b', '10.1/c'):
            crossref.fetch_unixref(doi)
        self.assertEqual(self.sleeps, [client.MIN_INTERVAL] * 2)

    def test_each_service_is_spaced_on_its_own(self):
        self.answers = ['a', 'b']
        client.get('https://api.crossref.org/works/10.1/a')
        client.get('https://api.datacite.org/dois/10.1/b')
        self.assertEqual(self.sleeps, [])

    def test_arxiv_is_asked_every_3_seconds(self):
        self.answers = ['a', 'b', 'c']
        client.get('https://export.arxiv.org/api/query?id_list=1')
        client.get('https://api.crossref.org/works/10.1/a')
        client.get('https://export.arxiv.org/api/query?id_list=2')
        self.assertEqual(self.sleeps, [3.0])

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
        wait = client._retry_after('Wed, 21 Oct 2099 07:28:00 GMT', 0)
        self.assertEqual(wait, client.MAX_WAIT)
        self.assertEqual(client._retry_after('Wed, 21 Oct 2015 07:28:00 GMT', 0), 2)

    def test_backs_off_without_retry_after(self):
        self.answers = [http_error(503), http_error(503), '<xml/>']
        crossref.fetch_unixref('10.1/a')
        self.assertEqual([s for s in self.sleeps if s >= 1], [2, 4])

    def test_gives_up_after_the_retries(self):
        self.answers = [http_error(429, '1')] * (client.MAX_RETRIES + 1)
        with self.assertLogs(xlibris.LOG, 'WARNING') as logs:
            self.assertIsNone(crossref.fetch_unixref('10.1/a'))
        self.assertEqual(len(self.requests), client.MAX_RETRIES + 1)
        self.assertIn('429', logs.output[-1])

    def test_waits_are_capped(self):
        self.assertEqual(client._retry_after('86400', 0), client.MAX_WAIT)

    def test_unknown_doi_is_not_retried(self):
        self.answers = [http_error(404)]
        self.assertIsNone(crossref.fetch_unixref('10.1/unknown'))
        self.assertEqual(len(self.requests), 1)

    def test_unreachable(self):
        self.answers = [urllib.error.URLError('no network')]
        with self.assertLogs(xlibris.LOG, 'WARNING'):
            self.assertEqual(crossref.dois_for_alternative_id('S0031920101002187'), [])


    # What is asked for
    def test_accept_header(self):
        self.answers = ['{}']
        client.get('https://doi.org/10.1/a', accept='application/vnd.citationstyles.csl+json')
        self.assertEqual(self.requests[-1].get_header('Accept'), 'application/vnd.citationstyles.csl+json')
        self.answers = ['{}']
        client.get('https://api.crossref.org/works/10.1/a')
        self.assertIsNone(self.requests[-1].get_header('Accept'))

    # When refused
    def test_refused_is_asked_once_more_as_a_browser(self):
        self.answers = [http_error(403), 'ok']
        self.assertEqual(client.get('https://api.example.org/a'), 'ok')
        agents = [r.get_header('User-agent') for r in self.requests]
        self.assertEqual(agents, [client.user_agent(), self.browser])

    def test_then_that_service_gets_the_browser_header_from_the_start(self):
        self.answers = [http_error(403), 'ok', 'ok2', 'other']
        client.get('https://api.example.org/a')
        client.get('https://api.example.org/b')
        client.get('https://api.crossref.org/works/10.1/a')
        agents = [r.get_header('User-agent') for r in self.requests]
        self.assertEqual(agents, [client.user_agent(), self.browser, self.browser, client.user_agent()])

    def test_refused_as_a_browser_too(self):
        self.answers = [http_error(403), http_error(403)]
        with self.assertRaises(client.ServiceError):
            client.get('https://api.example.org/a')
        self.assertEqual(len(self.requests), 2)

    def test_no_second_try_when_the_browser_header_is_off(self):
        self.browser = None
        self.answers = [http_error(403)]
        with self.assertRaises(client.ServiceError):
            client.get('https://api.example.org/a')
        self.assertEqual(len(self.requests), 1)


class VersionTests(unittest.TestCase):
    def test_semantic_version(self):
        self.assertRegex(xlibris.__version__, SEMVER)

    def test_the_package_takes_its_version_from_the_code(self):
        with open(os.path.join(os.path.dirname(fixtures.TEST_DIR), 'pyproject.toml')) as f:
            self.assertIn('version = { attr = "xlibris.__version__" }', f.read())
