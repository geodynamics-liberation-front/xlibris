"""
Shared test helpers: captured CrossRef XML, an offline CrossRef, and a
throwaway xlibris library.
"""
import contextlib
import io
import os
import shutil
import sys
import tempfile
import urllib.parse
from unittest import mock

TEST_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_DIR = os.path.join(os.path.dirname(TEST_DIR), 'src')
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

import xlibris.scratch as scratch
import xlibris.command as cmd  # noqa: E402
import xlibris.crossref as crossref  # noqa: E402
import xlibris.default_settings as default_settings  # noqa: E402
import xlibris.interaction as interaction  # noqa: E402
import xlibris.settings as xlsettings  # noqa: E402
import xlibris.xlibris_db as xldb  # noqa: E402
import xlibris.xlibris_store as xlstore  # noqa: E402

PDF_DIR = os.path.join(TEST_DIR, 'pdf')
UNIXREF_DIR = os.path.join(TEST_DIR, 'fixtures', 'unixref')
ALTERNATIVE_ID_DIR = os.path.join(TEST_DIR, 'fixtures', 'alternative-id')
BIBLIOGRAPHIC_DIR = os.path.join(TEST_DIR, 'fixtures', 'bibliographic')


def fixture_path(doi):
    """Captured XML files are named after the DOI, percent-encoded ('/' is %2F)."""
    return os.path.join(UNIXREF_DIR, urllib.parse.quote(doi, safe='()') + '.xml')


def captured_dois():
    """The DOIs that have captured XML."""
    return sorted(urllib.parse.unquote(f[:-len('.xml')])
                  for f in os.listdir(UNIXREF_DIR) if f.endswith('.xml'))


def read_fixture(doi):
    with open(fixture_path(doi), encoding='utf-8') as f:
        return f.read()


def captured_unixref(doi):
    """
    Stands in for crossref.fetch_unixref.  Never touches the network: a DOI
    without captured XML is unknown, as CrossRef answers for a DOI it does
    not have.  DOIs match in any case, as at CrossRef.  To capture one:
    test/update_fixtures.py DOI
    """
    captured = {d.lower(): d for d in captured_dois()}
    if doi.lower() not in captured:
        return None
    return read_fixture(captured[doi.lower()])


def alternative_id_path(alternative_id):
    return os.path.join(ALTERNATIVE_ID_DIR, urllib.parse.quote(alternative_id, safe='') + '.json')


def captured_alternative_ids():
    return sorted(urllib.parse.unquote(f[:-len('.json')])
                  for f in os.listdir(ALTERNATIVE_ID_DIR) if f.endswith('.json'))


def captured_alternative_id(alternative_id):
    """
    Stands in for crossref.fetch_alternative_id, from the captured JSON.  An
    id without a capture fails, as a lookup without the network would.  To
    capture one: test/update_fixtures.py PII
    """
    path = alternative_id_path(alternative_id)
    if not os.path.exists(path):
        return None
    with open(path, encoding='utf-8') as f:
        return f.read()


def bibliographic_path(text):
    """Searches are saved by a hash of their text, which may be long"""
    import hashlib
    return os.path.join(BIBLIOGRAPHIC_DIR, hashlib.sha1(text.encode('utf-8')).hexdigest()[:16] + '.json')


def captured_searches():
    """{search text: CrossRef's response text} for every captured search"""
    import json
    searches = {}
    for f in sorted(os.listdir(BIBLIOGRAPHIC_DIR)):
        if f.endswith('.json'):
            with open(os.path.join(BIBLIOGRAPHIC_DIR, f), encoding='utf-8') as fh:
                capture = json.load(fh)
            searches[capture['query']] = json.dumps(capture['response'])
    return searches


def captured_bibliographic(text, rows):
    """
    Stands in for crossref.fetch_bibliographic, from the captured JSON.  A
    search without a capture fails, as it would without the network.  To
    capture one: test/update_fixtures.py --title TEXT
    """
    return captured_searches().get(text)


AGENCY_DIR = os.path.join(TEST_DIR, 'fixtures', 'agency')
DATACITE_DIR = os.path.join(TEST_DIR, 'fixtures', 'datacite')
CSL_DIR = os.path.join(TEST_DIR, 'fixtures', 'csl')


def captured_by_doi(directory):
    """
    A stand-in for a fetch function: the JSON captured in directory for a
    DOI, matched in any case, or None, as for a DOI the service doesn't
    know.  Files are named after the DOI, percent-encoded.
    """
    def fetch(doi):
        for f in os.listdir(directory):
            if f.endswith('.json') and urllib.parse.unquote(f[:-len('.json')]).lower() == doi.lower():
                with open(os.path.join(directory, f), encoding='utf-8') as g:
                    return g.read()
        return None
    return fetch


class _Patches(object):
    """Several patches as one context manager"""
    def __init__(self, *patches):
        self.patches = patches

    def __enter__(self):
        for p in self.patches:
            p.__enter__()
        return self

    def __exit__(self, *exc):
        for p in reversed(self.patches):
            p.__exit__(*exc)
        return False

    def start(self):
        return self.__enter__()

    def stop(self):
        self.__exit__(None, None, None)


OPENALEX_SEARCH_DIR = os.path.join(TEST_DIR, 'fixtures', 'openalex-search')
OPENALEX_WORKS_DIR = os.path.join(TEST_DIR, 'fixtures', 'openalex-works')
DATACITE_SEARCH_DIR = os.path.join(TEST_DIR, 'fixtures', 'datacite-search')


def captured_search(directory):
    """
    A stand-in for a title search: the response captured in directory for
    that title, or None, as a search without the network would give.
    Files hold {"query": title, "response": ...}.
    """
    def fetch(title):
        import json
        for f in sorted(os.listdir(directory)):
            with open(os.path.join(directory, f), encoding='utf-8') as g:
                record = json.load(g)
            if record['query'] == title:
                return json.dumps(record['response'])
        return None
    return fetch


def offline_crossref():
    """
    Patches lookups of DOIs to read the captured responses: CrossRef's XML
    and JSON, and doi.org's and DataCite's JSON.
    """
    import xlibris.datacite as datacite
    import xlibris.openalex as openalex
    import xlibris.registry as registry
    return _Patches(
        mock.patch.multiple(crossref, fetch_unixref=captured_unixref,
                            fetch_alternative_id=captured_alternative_id,
                            fetch_bibliographic=captured_bibliographic),
        mock.patch.multiple(registry, fetch_agency=captured_by_doi(AGENCY_DIR),
                            fetch_csl=captured_by_doi(CSL_DIR)),
        mock.patch.multiple(datacite, fetch=captured_by_doi(DATACITE_DIR),
                            fetch_search=captured_search(DATACITE_SEARCH_DIR)),
        mock.patch.multiple(openalex, fetch_search=captured_search(OPENALEX_SEARCH_DIR),
                            fetch_work=captured_by_doi(OPENALEX_WORKS_DIR)))


def parse_fixture(doi):
    return crossref.parse_doi_xml(crossref.parse_unixref(read_fixture(doi)))


class QuietInteraction(interaction.TerminalInteraction):
    """
    Answers every prompt without asking.  By default DOI prompts are
    skipped and a missing PDF is replaced by a proxy PDF; anything else
    is answered 'J'.  Output is collected rather than printed.
    """
    def __init__(self, doi='', missing_pdf='', abbreviation='J'):
        self.out = io.StringIO()
        self.answers = {'DOI': doi, "'s' to skip": missing_pdf}
        self.abbreviation = abbreviation
        self.reads = 0
        interaction.TerminalInteraction.__init__(self, out=self.out, err=self.out)

    # A prompt that keeps rejecting the same answer would loop forever
    MAX_READS = 50

    def read(self, s=''):
        self.reads += 1
        if self.reads > self.MAX_READS:
            raise AssertionError('Still prompting after %d answers; the last prompt was %r'
                                 % (self.MAX_READS, s))
        for prompt, answer in self.answers.items():
            if s.startswith(prompt):
                return answer
        return self.abbreviation

    def event(self, event):
        self.out.write('%s\n' % event)
        return interaction.NullProgress()


@contextlib.contextmanager
def temporary_library():
    """
    A fresh xlibris library in a temporary directory, installed as the
    current settings.  Yields the settings.
    """
    root = tempfile.mkdtemp(prefix='xlibris-test-')
    saved = (xlsettings.settings, cmd._interaction)
    try:
        settings = xlsettings.Bunch(
            xlibris_dir=root,
            doc_dir=os.path.join(root, 'docs'),
            download_dir=os.path.join(root, 'downloads'),
            db_file=os.path.join(root, 'xlibris.sql3'),
            move_file=False,
            prompt_doi=False,
            prompt_pdf=False,
            format_filename=default_settings.format_filename,
            # Journals are all 'J', so expected filenames stay simple
            abbreviate_journal=lambda title: 'J')
        os.makedirs(settings.doc_dir)
        os.makedirs(settings.download_dir)
        settings.db = xldb.XLibrisDB(settings.db_file)
        settings.store = xlstore.XLibrisStore(settings.db)
        xlsettings.settings = settings
        cmd._interaction = QuietInteraction()
        yield settings
    finally:
        xlsettings.settings, cmd._interaction = saved
        scratch.remove()
        shutil.rmtree(root)


class FakeWeb(object):
    """
    Stands in for www.get_response.  Pages are registered by URL; any other
    URL is blocked with the kind of 403 challenge many publishers send.  A
    page added with browser_only is refused the same way to xlibris's own
    header, or with browser_only=(status, body) in that way instead.  requested lists the URLs asked for, and agents the headers.
    """
    CHALLENGE = b'<html><title>Just a moment...</title>Verify you are human</html>'

    def __init__(self):
        import xlibris.www as www
        self.pages = {}
        self.requested = []
        self.agents = []
        # Forget which sites refused xlibris in earlier tests
        www._browser_hosts.clear()

    def add(self, url, body, content_type='text/html; charset=utf-8', status=200,
            browser_only=False):
        self.pages[url] = (status, content_type, body, browser_only)

    def add_pdf(self, url, pdf_file, browser_only=False):
        with open(pdf_file, 'rb') as f:
            self.add(url, f.read(), 'application/pdf', browser_only=browser_only)

    def __call__(self, url, user_agent):
        import email.message
        import urllib.error
        self.requested.append(url)
        self.agents.append(user_agent)
        status, content_type, body, browser_only = self.pages.get(
            url, (403, 'text/html', self.CHALLENGE, False))
        if browser_only and user_agent.startswith('xlibris/'):
            status, body = browser_only if browser_only is not True else (403, self.CHALLENGE)
            content_type = 'text/html'
        headers = email.message.Message()
        headers['Content-Type'] = content_type
        if status >= 400:
            raise urllib.error.HTTPError(url, status, 'Forbidden', headers, io.BytesIO(body))
        response = io.BytesIO(body)
        response.status, response.url, response.headers = status, url, headers
        return response


def fake_web():
    """Patches the network with a FakeWeb, which it yields"""
    import xlibris.www as www
    web = FakeWeb()
    return mock.patch.object(www, 'get_response', web), web
