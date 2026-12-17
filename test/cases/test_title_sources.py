"""Title searches beyond CrossRef (OpenAlex, DataCite), and OpenAlex's published versions."""
import json
import unittest
from unittest import mock

from . import fixtures
from .test_agent_import import AgentTest, pdf
import xlibris.command as cmd
import xlibris.datacite as datacite
import xlibris.lookup as lookup
import xlibris.openalex as openalex
import xlibris.xlibris_store as xlstore

TITLE = ('Fault Valving and Pore Pressure Evolution in Simulations of Earthquake Sequences '
         'and Aseismic Slip')
PUBLISHED = '10.1038/s41467-020-18598-z'
ARXIV = '10.48550/arXiv.2001.03852'


class SearchTests(unittest.TestCase):
    def setUp(self):
        offline = fixtures.offline_crossref()
        offline.start()
        self.addCleanup(offline.stop)

    def test_openalex_keeps_close_titles(self):
        # Five results, of which only the paper itself is close
        self.assertEqual(openalex.dois_for_title(TITLE), [PUBLISHED])

    def test_datacite_keeps_close_titles(self):
        self.assertEqual(datacite.dois_for_title(TITLE), ['10.17605/osf.io/9ygrp', ARXIV.lower()])

    def test_datacite_drops_far_titles_and_data_sets(self):
        response = json.loads(fixtures.captured_search(fixtures.DATACITE_SEARCH_DIR)(TITLE))
        response['data'][0]['attributes']['types']['resourceTypeGeneral'] = 'Dataset'
        response['data'][1]['attributes']['titles'] = [{'title': 'Something else entirely'}]
        with mock.patch.object(datacite, 'fetch_search', lambda title: json.dumps(response)):
            self.assertEqual(datacite.dois_for_title(TITLE), [])

    def test_the_services_and_their_order(self):
        self.assertEqual([name for name, _ in lookup.title_searches()], ['CrossRef', 'OpenAlex', 'DataCite'])

    def test_searches_find_nothing_without_a_capture(self):
        self.assertEqual(openalex.dois_for_title('never captured'), [])
        self.assertEqual(datacite.dois_for_title('never captured'), [])


class QueryTests(unittest.TestCase):
    def test_datacite_query_is_plain_words(self):
        with mock.patch.object(datacite.client, 'get', return_value='{"data": []}') as get:
            datacite.fetch_search('MgSiO3: (a "test") title?')
        url = get.call_args.args[0]
        self.assertIn('titles.title%3A%28MgSiO3+a+test+title%29', url)


class CascadeTests(unittest.TestCase):
    """Each service is asked only if those before found no close title"""

    def setUp(self):
        self.asked = []

        def search(name, dois):
            def run(title, *args):
                self.asked.append(name)
                return dois
            return run
        self.searches = {'CrossRef': [], 'OpenAlex': [], 'DataCite': []}
        patch = mock.patch.object(lookup, 'title_searches', lambda: [
            (name, search(name, dois)) for name, dois in self.searches.items()])
        patch.start()
        self.addCleanup(patch.stop)

    def articles(self, dois):
        return [xlstore.Article(d, self.titles[d], '', '', None, None) for d in dois]

    def test_stops_at_the_first_close_title(self):
        self.titles = {'10.1/crossref-other': 'Something else', '10.1/openalex': TITLE, '10.1/datacite': TITLE}
        self.searches.update({'CrossRef': ['10.1/crossref-other'], 'OpenAlex': ['10.1/openalex'],
                              'DataCite': ['10.1/datacite']})
        found = lookup.articles_for_title(TITLE, self.articles)
        self.assertEqual([a.doi for a in found], ['10.1/openalex'])
        self.assertEqual(self.asked, ['CrossRef', 'OpenAlex'])

    def test_crossref_close_title_asks_no_one_else(self):
        self.titles = {'10.1/a': TITLE, '10.1/b': 'Other'}
        self.searches['CrossRef'] = ['10.1/b', '10.1/a']
        self.assertEqual([a.doi for a in lookup.articles_for_title(TITLE, self.articles)], ['10.1/a'])
        # For a person to choose: close first, then the rest
        self.assertEqual([a.doi for a in lookup.articles_for_title(TITLE, self.articles, keep_all=True)],
                         ['10.1/a', '10.1/b'])
        self.assertEqual(self.asked, ['CrossRef', 'CrossRef'])

    def test_nothing_close_anywhere(self):
        self.titles = {'10.1/b': 'Other'}
        self.searches['CrossRef'] = ['10.1/b']
        self.assertEqual(lookup.articles_for_title(TITLE, self.articles), [])
        self.assertEqual([a.doi for a in lookup.articles_for_title(TITLE, self.articles, keep_all=True)],
                         ['10.1/b'])


class TitleInLibraryTests(AgentTest):
    def test_a_title_crossref_does_not_find(self):
        # No CrossRef search was captured for it; OpenAlex finds the paper,
        # whose record isn't captured, so DataCite's arXiv preprint is found
        found = cmd.get_titled_articles(TITLE)
        self.assertEqual([a.doi for a in found], [ARXIV.lower()])


class PublishedFromOpenAlexTests(AgentTest):
    def preprint(self, title=None):
        a = datacite.get_article_from_doi(ARXIV)
        a.version_of = None
        if title:
            a.title = title
        return a

    def test_found_when_the_record_names_none(self):
        self.assertEqual(openalex.published_doi(self.preprint()), PUBLISHED)

    def test_not_when_the_titles_differ(self):
        self.assertIsNone(openalex.published_doi(self.preprint('An unrelated preprint about something else')))

    def test_not_when_openalex_answers_with_the_preprint(self):
        work = json.loads(fixtures.captured_by_doi(fixtures.OPENALEX_WORKS_DIR)(ARXIV))
        work['doi'] = 'https://doi.org/' + ARXIV
        with mock.patch.object(openalex, 'fetch_work', lambda doi: json.dumps(work)):
            self.assertIsNone(openalex.published_doi(self.preprint()))

    def test_used_on_import(self):
        # The arXiv record without its IsVersionOf link, as many have
        record = json.loads(fixtures.captured_by_doi(fixtures.DATACITE_DIR)(ARXIV))
        record['data']['attributes']['relatedIdentifiers'] = []
        with mock.patch.object(datacite, 'fetch', lambda doi: json.dumps(record)):
            cmd.import_file(pdf('article_arxiv.pdf'))
        self.assertEqual(self.query("SELECT version_of FROM article WHERE type='preprint'"), [(PUBLISHED,)])
