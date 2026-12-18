"""
Importing from URLs and DOIs (issue #1), with the network replaced: CrossRef
answers from the captured XML and web pages from FakeWeb.
"""
import os
import unittest
from unittest import mock

from . import fixtures
from .test_import import LibraryTest
import xlibris.scratch as scratch
import xlibris.client as client
import xlibris.command as cmd
import xlibris.doi as doi
import xlibris.www as www

NATURE = '10.1038/nature09828'
NATURE_PDF = os.path.join(fixtures.PDF_DIR, 'article_doi_prefix.pdf')   # names NATURE
OTHER_PDF = os.path.join(fixtures.PDF_DIR, 'duplicate_issue.pdf')


class DoiFromUrlTests(unittest.TestCase):
    def test_candidates(self):
        cases = {
            'https://doi.org/10.1038/nature09828': ['10.1038/nature09828'],
            'http://dx.doi.org/10.1007/s11068-008-9033-8': ['10.1007/s11068-008-9033-8'],
            # A known publisher ending makes the shorter form most likely
            'https://agupubs.onlinelibrary.wiley.com/doi/10.1029/2005JB003941/abstract':
                ['10.1029/2005JB003941', '10.1029/2005JB003941/abstract'],
            'https://onlinelibrary.wiley.com/doi/epdf/10.1002/dvdy.21695': ['10.1002/dvdy.21695'],
            # Escaped
            'https://link.springer.com/article/10.1007%2FBF00876946': ['10.1007/BF00876946'],
            # In the query
            'https://journals.plos.org/plosbiology/article?id=10.1371/journal.pbio.0050304&rev=2':
                ['10.1371/journal.pbio.0050304'],
            # A DOI with '/' in it, then a known ending
            'https://iopscience.iop.org/article/10.1088/0034-4885/41/12/003/pdf':
                ['10.1088/0034-4885/41/12/003', '10.1088/0034-4885/41/12/003/pdf',
                 '10.1088/0034-4885/41/12', '10.1088/0034-4885/41', '10.1088/0034-4885'],
            # No DOI
            'https://www.sciencedirect.com/science/article/pii/S0040195109005678': [],
            'https://www.nature.com/articles/nature00886': [],
        }
        for url, expected in cases.items():
            with self.subTest(url=url):
                self.assertEqual(doi.doi_candidates_from_url(url), expected)

    def test_crossref_decides_where_the_doi_ends(self):
        with fixtures.offline_crossref():
            # '/figures' is not a known ending, so the full form is tried first
            self.assertEqual(cmd.find_doi_in_url('https://example.org/doi/10.1038/nature09828/figures'),
                             NATURE)
            self.assertEqual(cmd.find_doi_in_url(
                'https://www.degruyterbrill.com/document/doi/10.1515/9781501509476-010/html'),
                '10.1515/9781501509476-010')
            self.assertIsNone(cmd.find_doi_in_url('https://example.org/doi/10.9999/unknown'))


class UrlImportTests(LibraryTest):
    def setUp(self):
        LibraryTest.setUp(self)
        patch, self.web = fixtures.fake_web()
        patch.start()
        self.addCleanup(patch.stop)

    def imported(self):
        return [d for (d,) in self.query('SELECT doi FROM article')]

    def stored_pdf(self):
        (filename,) = self.query('SELECT filename FROM article')[0]
        with open(os.path.join(self.settings.doc_dir, filename), 'rb') as f:
            return f.read()

    def output(self):
        return cmd._interaction.out.getvalue()

    def assertDownloadsCleanedUp(self):
        self.assertEqual(os.listdir(scratch.directory()), [])

    def test_doi_in_url_needs_no_page(self):
        # The publisher blocks scripts, but the DOI is in the URL
        cmd.import_url('https://agupubs.onlinelibrary.wiley.com/doi/10.1038/nature09828/abstract')
        self.assertEqual(self.imported(), [NATURE])
        # With no PDF available the proxy PDF is used
        self.assertTrue(self.stored_pdf().startswith(b'%PDF-'))
        self.assertDownloadsCleanedUp()

    def test_link_to_a_pdf_is_imported_as_a_file(self):
        url = 'https://example.org/files/paper.pdf'
        self.web.add_pdf(url, NATURE_PDF)
        cmd.import_url(url)
        self.assertEqual(self.imported(), [NATURE])
        with open(NATURE_PDF, 'rb') as f:
            self.assertEqual(self.stored_pdf(), f.read())
        self.assertDownloadsCleanedUp()

    def test_a_pdf_link_is_downloaded_into_xlibris_private_folder(self):
        url = 'https://example.org/files/paper.pdf'
        self.web.add_pdf(url, NATURE_PDF)
        given = []
        real = cmd.import_file
        with mock.patch.object(cmd, 'import_file', lambda path, *a, **k: (given.append(path), real(path, *a, **k))[1]):
            cmd.import_url(url)
        self.assertEqual([os.path.dirname(p) for p in given], [scratch.directory()])

    def test_pdf_sent_as_a_download_is_recognised(self):
        url = 'https://example.org/download?id=123'
        with open(NATURE_PDF, 'rb') as f:
            self.web.add(url, f.read(), 'application/octet-stream')
        cmd.import_url(url)
        self.assertEqual(self.imported(), [NATURE])
        self.assertDownloadsCleanedUp()

    def test_page_declaring_its_doi_and_pdf(self):
        self.web.add('https://example.org/article/123',
                     b'<html><head><meta name="citation_doi" content="doi:10.1038/nature09828">'
                     b'<meta name="citation_pdf_url" content="/article/123.pdf"></head></html>')
        self.web.add_pdf('https://example.org/article/123.pdf', OTHER_PDF)
        cmd.import_url('https://example.org/article/123')
        self.assertEqual(self.imported(), [NATURE])
        with open(OTHER_PDF, 'rb') as f:
            self.assertEqual(self.stored_pdf(), f.read())
        self.assertDownloadsCleanedUp()

    def test_page_naming_a_doi_only_in_its_text(self):
        self.web.add('https://example.org/blog/post',
                     b'<html><body><p>See doi:10.1038/nature09828 for details.</p></body></html>')
        cmd.import_url('https://example.org/blog/post')
        self.assertEqual(self.imported(), [NATURE])

    def test_paywalled_pdf_link_gives_a_login_page(self):
        self.web.add('https://doi.org/10.1038/nature09828',
                     b'<html><head><meta name="citation_pdf_url" content="https://example.org/n.pdf">'
                     b'</head></html>')
        self.web.add('https://example.org/n.pdf', b'<html>Please log in</html>')
        cmd._interaction = fixtures.QuietInteraction(missing_pdf='s')
        cmd.import_doi(NATURE)
        self.assertIn('Unable to download the PDF', self.output())
        self.assertEqual(self.imported(), [])
        self.assertDownloadsCleanedUp()

    def test_blocked_page_without_a_doi_in_its_url(self):
        cmd.import_url('https://www.science.org/content/article/some-news')
        self.assertEqual(self.imported(), [])
        self.assertIn('the site blocks automated access', self.output())
        self.assertIn('Import it by its DOI', self.output())

    def test_import_by_doi_does_not_need_the_publisher(self):
        # Every page is blocked: metadata comes from CrossRef, the PDF is a proxy
        cmd.import_doi(NATURE)
        self.assertEqual(self.imported(), [NATURE])
        # Asked once with each header, and no more
        self.assertEqual(self.web.requested.count('https://doi.org/10.1038/nature09828'), 2)
        self.assertDownloadsCleanedUp()

    def test_user_supplied_pdf_is_never_deleted(self):
        cmd._interaction = fixtures.QuietInteraction(missing_pdf=OTHER_PDF)
        cmd.import_doi(NATURE)
        self.assertEqual(self.imported(), [NATURE])
        self.assertTrue(os.path.exists(OTHER_PDF))


class UserAgentTests(LibraryTest):
    """xlibris's own header first, the browser's only after a refusal"""
    PAGE = 'https://example.org/article/123'
    PDF = 'https://example.org/article/123.pdf'

    def setUp(self):
        LibraryTest.setUp(self)
        patch, self.web = fixtures.fake_web()
        patch.start()
        self.addCleanup(patch.stop)

    def add_article(self, browser_only=False, pdf_browser_only=None):
        self.web.add(self.PAGE,
                     b'<html><head><meta name="citation_pdf_url" content="/article/123.pdf"></head></html>',
                     browser_only=browser_only)
        self.web.add_pdf(self.PDF, OTHER_PDF,
                         browser_only=browser_only if pdf_browser_only is None else pdf_browser_only)

    def agents_for(self, url):
        return [a for u, a in zip(self.web.requested, self.web.agents) if u == url]

    def pdfs(self):
        pdfs = www.get_pdf(self.PAGE)
        self.addCleanup(lambda: [os.unlink(p) for p in pdfs if os.path.exists(p)])
        return pdfs

    def test_xlibris_header_alone_when_it_works(self):
        self.add_article()
        self.assertEqual(len(self.pdfs()), 1)
        self.assertEqual(self.agents_for(self.PAGE), [client.user_agent()])
        self.assertEqual(self.agents_for(self.PDF), [client.user_agent()])

    def test_refused_page_is_asked_again_as_a_browser(self):
        self.add_article(browser_only=True)
        self.assertEqual(len(self.pdfs()), 1)
        self.assertEqual(self.agents_for(self.PAGE), [client.user_agent(), www.BROWSER_USER_AGENT])

    def test_plain_403_counts_as_a_refusal(self):
        self.add_article(browser_only=(403, b'<html>Forbidden</html>'))
        self.assertEqual(len(self.pdfs()), 1)
        self.assertEqual(self.agents_for(self.PAGE), [client.user_agent(), www.BROWSER_USER_AGENT])

    def test_challenge_page_sent_as_success_counts_as_a_refusal(self):
        self.add_article(browser_only=(200, fixtures.FakeWeb.CHALLENGE))
        self.assertEqual(len(self.pdfs()), 1)
        self.assertEqual(self.agents_for(self.PAGE), [client.user_agent(), www.BROWSER_USER_AGENT])

    def test_site_that_refused_is_sent_the_browser_header_from_then_on(self):
        self.add_article(browser_only=True)
        self.pdfs()
        # The PDF on the same site is not first asked for with xlibris's header
        self.assertEqual(self.agents_for(self.PDF), [www.BROWSER_USER_AGENT])

    def test_other_sites_still_get_xlibris_header(self):
        self.add_article(browser_only=True)
        self.pdfs()
        self.web.add_pdf('https://other.example.net/x.pdf', OTHER_PDF)
        pdf = www.download_pdf('https://other.example.net/x.pdf')
        self.addCleanup(os.unlink, pdf)
        self.assertEqual(self.agents_for('https://other.example.net/x.pdf'), [client.user_agent()])

    def test_refused_only_for_the_pdf(self):
        self.add_article(pdf_browser_only=True)
        self.assertEqual(len(self.pdfs()), 1)
        self.assertEqual(self.agents_for(self.PDF), [client.user_agent(), www.BROWSER_USER_AGENT])

    def test_missing_page_is_not_asked_again(self):
        self.web.add(self.PAGE, b'<html>Not found</html>', status=404)
        self.assertEqual(self.pdfs(), [])
        self.assertEqual(self.agents_for(self.PAGE), [client.user_agent()])

    def test_rate_limit_is_not_asked_again(self):
        self.web.add(self.PAGE, b'<html>Slow down</html>', status=429)
        self.assertEqual(self.pdfs(), [])
        self.assertEqual(self.agents_for(self.PAGE), [client.user_agent()])

    def test_login_page_instead_of_pdf_is_not_asked_again(self):
        self.web.add(self.PAGE,
                     b'<html><head><meta name="citation_pdf_url" content="/article/123.pdf"></head></html>')
        self.web.add(self.PDF, b'<html>Please log in</html>')
        self.assertEqual(self.pdfs(), [])
        self.assertEqual(self.agents_for(self.PDF), [client.user_agent()])

    def test_browser_header_from_the_settings(self):
        self.settings.browser_user_agent = 'Mozilla/5.0 (X11; Linux) Test/1.0'
        self.add_article(browser_only=True)
        self.assertEqual(len(self.pdfs()), 1)
        self.assertEqual(self.agents_for(self.PAGE), [client.user_agent(), 'Mozilla/5.0 (X11; Linux) Test/1.0'])

    def test_no_browser_header_when_turned_off(self):
        self.settings.browser_user_agent = None
        self.add_article(browser_only=True)
        self.assertEqual(self.pdfs(), [])
        self.assertEqual(self.agents_for(self.PAGE), [client.user_agent()])

    def test_default_is_firefox_24(self):
        self.assertIn('Firefox/24.0', www.BROWSER_USER_AGENT)
        self.assertEqual(www.browser_user_agent(), www.BROWSER_USER_AGENT)


class PageTests(unittest.TestCase):
    def test_get_metadata_reads_meta_tags_case_insensitively(self):
        patch, web = fixtures.fake_web()
        with patch, fixtures.temporary_library():
            web.add('https://example.org/a',
                    b'<html><head><meta name="DC.Identifier" content="doi:10.1038/nature09828">'
                    b'<meta name="citation_title" content="T"></head></html>')
            kind, page = www.open_url('https://example.org/a')
            self.assertEqual(kind, 'page')
            meta = www.get_metadata(page)
        self.assertEqual(meta['doi'], [NATURE])
        self.assertEqual(meta['title'], ['T'])
