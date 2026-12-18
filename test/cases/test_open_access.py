"""
Open-access PDFs from Unpaywall, and PDFs downloaded in the user's own
browser.  Unpaywall and the hosts of its PDFs are faked: nothing here
touches the network.
"""
import email.message
import io
import json
import os
import shutil
import tempfile
import unittest
import urllib.error
import urllib.parse
from unittest import mock

from . import fixtures
from .test_import import LibraryTest
import xlibris.scratch as scratch
import xlibris
import xlibris.browser as browser
import xlibris.client as client
import xlibris.command as cmd
import xlibris.unpaywall as unpaywall

JELLINEK = '10.1038/nature09828'
EMAIL = 'someone@example.org'
REPOSITORY_PDF = 'https://repository.example.org/jellinek.pdf'
PUBLISHER_PDF = 'https://www.nature.com/articles/nature09828.pdf'


def unpaywall_url(doi, address=EMAIL):
    return 'https://api.unpaywall.org/v2/%s?email=%s' % (doi, address.replace('@', '%40'))


def record(*pdf_urls, is_oa=True):
    """An Unpaywall record in the documented v2 form"""
    locations = [{'url_for_pdf': u, 'url': u, 'host_type': 'repository'} for u in pdf_urls]
    return json.dumps({'doi': JELLINEK, 'is_oa': is_oa,
                       'best_oa_location': locations[0] if locations else None,
                       'oa_locations': locations})


def record_prompts(ui):
    """The prompts an interaction reads with, as they happen"""
    prompts = []
    read = ui.read
    ui.read = lambda s='': prompts.append(s) or read(s)
    return prompts


class Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


class FakeHTTP(object):
    """Stands in for urlopen in client: URLs registered with their answers"""
    def __init__(self):
        self.pages = {}
        self.requested = []

    def add(self, url, body, status=200):
        self.pages[url] = (status, body.encode('utf-8') if isinstance(body, str) else body)

    def __call__(self, request, timeout=None):
        url = request.full_url
        self.requested.append(url)
        status, body = self.pages.get(url, (404, b'not found'))
        if status >= 400:
            error = urllib.error.HTTPError(url, status, 'error', email.message.Message(), io.BytesIO(body))
            error.close()
            raise error
        return Response(body)


def pdf_bytes(name='book.pdf'):
    with open(os.path.join(fixtures.PDF_DIR, name), 'rb') as f:
        return f.read()


class NetworkTest(unittest.TestCase):
    def setUp(self):
        self.http = FakeHTTP()
        for p in (mock.patch.object(client.urllib.request, 'urlopen', self.http),
                  mock.patch.object(client.time, 'sleep', lambda s: None),
                  mock.patch.object(client, 'user_email', EMAIL)):
            p.start()
            self.addCleanup(p.stop)
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)


class UnpaywallTests(NetworkTest):
    def test_asks_with_the_email(self):
        self.http.add(unpaywall_url(JELLINEK), record(REPOSITORY_PDF))
        self.assertEqual(unpaywall.pdf_urls(JELLINEK), [REPOSITORY_PDF])
        self.assertEqual(self.http.requested, [unpaywall_url(JELLINEK)])

    def test_nothing_asked_without_an_email(self):
        client.user_email = None
        self.assertEqual(unpaywall.pdf_urls(JELLINEK), [])
        self.assertEqual(self.http.requested, [])

    def test_best_first_without_repeats(self):
        self.http.add(unpaywall_url(JELLINEK), record(REPOSITORY_PDF, PUBLISHER_PDF, REPOSITORY_PDF))
        self.assertEqual(unpaywall.pdf_urls(JELLINEK), [REPOSITORY_PDF, PUBLISHER_PDF])

    def test_locations_without_a_pdf(self):
        self.http.add(unpaywall_url(JELLINEK), json.dumps({
            'is_oa': True, 'best_oa_location': {'url_for_pdf': None, 'url': 'https://x.org/page'},
            'oa_locations': [{'url_for_pdf': None}]}))
        self.assertEqual(unpaywall.pdf_urls(JELLINEK), [])

    def test_not_open_access(self):
        # Even if a location were listed
        self.http.add(unpaywall_url(JELLINEK), record(REPOSITORY_PDF, is_oa=False))
        self.assertEqual(unpaywall.pdf_urls(JELLINEK), [])

    def test_unknown_doi_and_errors(self):
        self.assertEqual(unpaywall.pdf_urls('10.1/unknown'), [])
        self.http.add(unpaywall_url(JELLINEK), 'unprocessable', status=422)
        with self.assertLogs(xlibris.LOG, 'WARNING'):
            self.assertEqual(unpaywall.pdf_urls(JELLINEK), [])
        self.http.add(unpaywall_url(JELLINEK), '<html>oops</html>')
        with self.assertLogs(xlibris.LOG, 'WARNING'):
            self.assertEqual(unpaywall.pdf_urls(JELLINEK), [])

    def test_downloads_the_first_pdf_that_is_a_pdf(self):
        self.http.add(unpaywall_url(JELLINEK), record(PUBLISHER_PDF, REPOSITORY_PDF))
        # The publisher sends a challenge page instead
        self.http.add(PUBLISHER_PDF, '<html>Verify you are human</html>')
        self.http.add(REPOSITORY_PDF, pdf_bytes())
        pdf = unpaywall.get_pdf(JELLINEK, self.dir)
        with open(pdf, 'rb') as f:
            self.assertEqual(f.read(), pdf_bytes())
        # The page that wasn't a PDF left no file behind
        self.assertEqual(os.listdir(self.dir), [os.path.basename(pdf)])
        # PDF hosts get the same honest User-Agent
        self.assertEqual(self.http.requested, [unpaywall_url(JELLINEK), PUBLISHER_PDF, REPOSITORY_PDF])

    def test_no_pdf_anywhere(self):
        self.http.add(unpaywall_url(JELLINEK), record(PUBLISHER_PDF))
        self.assertIsNone(unpaywall.get_pdf(JELLINEK, self.dir))
        self.assertEqual(os.listdir(self.dir), [])


class CapturedRecordTests(unittest.TestCase):
    """
    A real Unpaywall record, captured once: Ioannidis 2005 in PLOS
    Medicine.  Its best location has no PDF; a later one does.
    """
    DOI = '10.1371/journal.pmed.0020124'
    PDF = ('https://journals.plos.org/plosmedicine/article/file'
           '?id=10.1371/journal.pmed.0020124&type=printable')

    def captured(self, doi):
        path = os.path.join(fixtures.TEST_DIR, 'fixtures', 'unpaywall',
                            urllib.parse.quote(doi, safe='') + '.json')
        with open(path, encoding='utf-8') as f:
            return f.read()

    def test_the_pdf_from_a_later_location(self):
        text = self.captured(self.DOI)
        self.assertIsNone(json.loads(text)['best_oa_location']['url_for_pdf'])
        with mock.patch.object(unpaywall, 'fetch', self.captured):
            self.assertEqual(unpaywall.pdf_urls(self.DOI), [self.PDF])


class ImportTests(LibraryTest):
    def setUp(self):
        LibraryTest.setUp(self)
        NetworkTest.setUp(self)
        patch, self.publisher = fixtures.fake_web()
        patch.start()
        self.addCleanup(patch.stop)

    def stored_pdf(self):
        (name,) = os.listdir(self.settings.doc_dir)
        with open(os.path.join(self.settings.doc_dir, name), 'rb') as f:
            return f.read()

    def test_imports_the_open_access_pdf(self):
        self.http.add(unpaywall_url(JELLINEK), record(REPOSITORY_PDF))
        self.http.add(REPOSITORY_PDF, pdf_bytes('duplicate_issue.pdf'))
        cmd.import_doi(JELLINEK)
        self.assertEqual(self.count('article'), 1)
        self.assertEqual(self.stored_pdf(), pdf_bytes('duplicate_issue.pdf'))
        # The publisher's page wasn't needed, and the download was tidied away
        self.assertEqual(self.publisher.requested, [])
        self.assertEqual(os.listdir(scratch.directory()), [])

    def test_the_download_is_in_xlibris_private_folder(self):
        self.http.add(unpaywall_url(JELLINEK), record(REPOSITORY_PDF))
        self.http.add(REPOSITORY_PDF, pdf_bytes('duplicate_issue.pdf'))
        given = []
        real = cmd.import_article
        with mock.patch.object(cmd, 'import_article', lambda article, pdf, *a, **k: (given.append(pdf), real(article, pdf, *a, **k))[1]):
            cmd.import_doi(JELLINEK)
        self.assertEqual([os.path.dirname(p) for p in given], [scratch.directory()])

    def test_falls_back_to_the_publisher_and_then_asks(self):
        self.http.add(unpaywall_url(JELLINEK), record(is_oa=False))
        prompts = record_prompts(cmd._interaction)
        cmd.import_doi(JELLINEK)
        self.assertTrue(self.publisher.requested)
        # QuietInteraction answers the prompt with a proxy PDF
        self.assertTrue(any("'b' to download it in your browser" in p for p in prompts), prompts)
        self.assertEqual(self.count('article'), 1)

    def test_without_an_email_says_how_to_use_unpaywall(self):
        client.user_email = None
        with mock.patch.object(cmd, '_told_about_email', False):
            cmd.import_doi(JELLINEK)
        self.assertIn('Set user_email', cmd._interaction.out.getvalue())
        self.assertEqual(self.http.requested, [])


class WatcherTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)

    def write(self, name, data):
        path = os.path.join(self.dir, name)
        with open(path, 'wb') as f:
            f.write(data)
        return path

    def test_a_new_pdf_once_it_stops_growing(self):
        self.write('old.pdf', b'%PDF-1.4 old')
        watcher = browser.DownloadWatcher(self.dir)
        self.assertIsNone(watcher.poll())
        self.write('paper.pdf.crdownload', b'%PDF-1.4 par')
        # Still downloading, however long it sits there
        self.assertIsNone(watcher.poll())
        self.assertIsNone(watcher.poll())
        os.rename(os.path.join(self.dir, 'paper.pdf.crdownload'), os.path.join(self.dir, 'paper.pdf'))
        # First seen: not yet known to be finished
        self.assertIsNone(watcher.poll())
        self.assertEqual(watcher.poll(), os.path.join(self.dir, 'paper.pdf'))

    def test_a_growing_file_waits(self):
        watcher = browser.DownloadWatcher(self.dir)
        self.write('paper.pdf', b'%PDF-1.4 a')
        self.assertIsNone(watcher.poll())
        self.write('paper.pdf', b'%PDF-1.4 a longer file')
        self.assertIsNone(watcher.poll())
        self.assertIsNotNone(watcher.poll())

    def test_not_a_pdf(self):
        watcher = browser.DownloadWatcher(self.dir)
        self.write('login.pdf', b'<html>Sign in</html>')
        self.write('.hidden.pdf', b'%PDF-1.4')
        for _ in range(3):
            self.assertIsNone(watcher.poll())

    def test_a_download_replacing_a_file_of_the_same_name(self):
        path = self.write('paper.pdf', b'%PDF-1.4 old')
        os.utime(path, (1, 1))
        watcher = browser.DownloadWatcher(self.dir)
        self.write('paper.pdf', b'%PDF-1.4 new')
        watcher.poll()
        self.assertEqual(watcher.poll(), path)


class BrowserPromptTests(LibraryTest):
    def setUp(self):
        LibraryTest.setUp(self)
        self.downloads = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.downloads)
        self.settings.browser_download_dir = self.downloads
        self.opened = []
        p = mock.patch.object(browser, 'open_page', lambda url: self.opened.append(url) or True)
        p.start()
        self.addCleanup(p.stop)
        self.ui = cmd._interaction
        self.ui.BROWSER_POLL = 1

    def test_imports_what_the_browser_downloads(self):
        ticks = []

        def input_ready(timeout):
            ticks.append(timeout)
            if len(ticks) == 2:
                shutil.copy(os.path.join(fixtures.PDF_DIR, 'book.pdf'),
                            os.path.join(self.downloads, 'nature09828.pdf'))
            return False
        self.ui.input_ready = input_ready
        self.ui.answers["'s' to skip"] = 'b'
        pdf = self.ui.no_pdf('the DOI', page='https://doi.org/' + JELLINEK)
        self.assertEqual(pdf, os.path.join(self.downloads, 'nature09828.pdf'))
        self.assertEqual(self.opened, ['https://doi.org/' + JELLINEK])

    def test_enter_stops_waiting(self):
        self.ui.input_ready = lambda timeout: True
        self.assertIsNone(self.ui.download_in_browser('https://doi.org/' + JELLINEK))

    def test_gives_up_after_a_while(self):
        waits = []
        self.ui.input_ready = lambda timeout: waits.append(timeout) and False
        self.ui.BROWSER_WAIT = 3
        self.assertIsNone(self.ui.download_in_browser('https://doi.org/' + JELLINEK))
        self.assertEqual(sum(waits), 3)
        self.assertIn('No PDF arrived', self.ui.out.getvalue())

    def test_no_browser_option_without_a_page(self):
        prompts = record_prompts(self.ui)
        self.ui.no_pdf('a file')
        self.assertTrue(prompts)
        self.assertFalse(any("'b'" in p for p in prompts), prompts)
        prompts[:] = []
        self.ui.no_pdf('a file', page='https://doi.org/' + JELLINEK)
        self.assertTrue(any("'b'" in p for p in prompts), prompts)
