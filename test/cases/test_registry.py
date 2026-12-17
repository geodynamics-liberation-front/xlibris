"""DOIs registered with agencies other than CrossRef: DataCite (arXiv, Zenodo) and others through doi.org."""
import json
import unittest
from unittest import mock

from . import fixtures
from .test_agent_import import AgentTest, pdf
import xlibris.command as cmd
import xlibris.crossref as crossref
import xlibris.datacite as datacite
import xlibris.registry as registry
import xlibris.xlibris_store as xlstore

ARXIV = '10.48550/arXiv.2001.03852'
ARXIV_PUBLISHED = '10.1038/s41467-020-18598-z'
ZENODO = '10.5281/zenodo.7582206'
ARXIV_PDF = 'article_arxiv.pdf'


def read(directory, doi):
    return fixtures.captured_by_doi(directory)(doi)


class DataCiteTests(unittest.TestCase):
    def test_arxiv_preprint(self):
        a = datacite.parse(read(fixtures.DATACITE_DIR, ARXIV), ARXIV)
        # The DOI as asked for, not DataCite's lower case
        self.assertEqual(a.doi, ARXIV)
        self.assertEqual(a.type, xlstore.PREPRINT)
        self.assertEqual(a.version_of, ARXIV_PUBLISHED)
        self.assertEqual(a.title, 'Fault Valving and Pore Pressure Evolution in Simulations of '
                                  'Earthquake Sequences and Aseismic Slip')
        self.assertEqual([(p.given_name, p.surname) for p in a.authors],
                         [('Weiqiang', 'Zhu'), ('Kali L.', 'Allison'), ('Eric M.', 'Dunham'),
                          ('Yuyun', 'Yang')])
        self.assertEqual(a.issue.journal.title, 'arXiv')
        self.assertEqual(a.url, 'https://arxiv.org/abs/2001.03852')
        # First submitted, not the year of the last version
        pub = a.publications['online']
        self.assertEqual((pub.year, pub.month, pub.day), ('2020', '01', '12'))

    def test_zenodo_copy_of_a_paper(self):
        a = datacite.parse(read(fixtures.DATACITE_DIR, ZENODO), ZENODO)
        self.assertEqual(a.type, xlstore.JOURNAL_ARTICLE)
        self.assertEqual(a.issue.journal.title, 'Zenodo')
        # Its IsVersionOf is Zenodo's own concept DOI, not a published paper
        self.assertIsNone(a.version_of)
        # One creator is given only as a full name
        self.assertEqual([(p.given_name, p.surname) for p in a.authors],
                         [('Changyeol', 'Lee'), ('YoungHee', 'Kim')])
        self.assertEqual(a.get_publication_year(), '2023')

    def test_a_version_under_the_same_prefix_is_not_the_paper(self):
        # Zenodo's concept DOI, which groups the versions of a record
        attributes = {'relatedIdentifiers': [
            {'relationType': 'IsVersionOf', 'relatedIdentifierType': 'DOI',
             'relatedIdentifier': '10.5281/zenodo.7582205'}]}
        self.assertIsNone(datacite.published_version(attributes, ZENODO))
        attributes['relatedIdentifiers'].append(
            {'relationType': 'IsVersionOf', 'relatedIdentifierType': 'DOI',
             'relatedIdentifier': ARXIV_PUBLISHED})
        self.assertEqual(datacite.published_version(attributes, ZENODO), ARXIV_PUBLISHED)

    def test_data_sets_are_not_papers(self):
        record = json.loads(read(fixtures.DATACITE_DIR, ZENODO))
        record['data']['attributes']['types']['resourceTypeGeneral'] = 'Dataset'
        self.assertIsNone(datacite.parse(json.dumps(record), ZENODO))

    def record(self, kind, resource, publisher='ETH Zurich'):
        record = json.loads(read(fixtures.DATACITE_DIR, ZENODO))
        attributes = record['data']['attributes']
        attributes['types'] = {'resourceTypeGeneral': kind, 'resourceType': resource}
        attributes['publisher'] = publisher
        attributes.pop('container', None)
        return datacite.parse(json.dumps(record), ZENODO)

    def test_theses(self):
        for kind, resource, wanted in (('Dissertation', '', xlstore.PHD_THESIS),
                                       ('Text', 'Doctoral Thesis', xlstore.PHD_THESIS),
                                       ('Text', 'Master Thesis', xlstore.MASTERS_THESIS),
                                       ('Dissertation', 'Bachelor Thesis', xlstore.MASTERS_THESIS)):
            a = self.record(kind, resource)
            self.assertEqual(a.type, wanted, (kind, resource))
            # The university is the school
            self.assertEqual(a.issue.journal.title, 'ETH Zurich')

    def test_reports(self):
        self.assertEqual(self.record('Report', '').type, xlstore.REPORT)
        self.assertEqual(self.record('Text', 'Report').type, xlstore.REPORT)

    def test_posters_slides_and_manuals(self):
        self.assertEqual(self.record('Text', 'Poster').type, xlstore.POSTER)
        self.assertEqual(self.record('Text', 'Presentation').type, xlstore.SLIDES)
        self.assertEqual(self.record('Text', 'Lecture slides').type, xlstore.SLIDES)
        self.assertEqual(self.record('Text', 'User manual').type, xlstore.MANUAL)

    def test_other_text_stays_an_article(self):
        self.assertEqual(self.record('Text', 'Journal Article').type, xlstore.JOURNAL_ARTICLE)
        # A preprint server's record is a preprint whatever else it says
        self.assertEqual(self.record('Preprint', 'Dissertation').type, xlstore.PREPRINT)

    def test_names(self):
        self.assertEqual(vars_of(datacite.person({'name': 'Gray, Timothy'})), ('Timothy', 'Gray'))
        self.assertEqual(vars_of(datacite.person({'name': 'Timothy Stephen Gray'})),
                         ('Timothy Stephen', 'Gray'))
        self.assertEqual(vars_of(datacite.person({'name': 'NASA', 'nameType': 'Organizational'})),
                         ('', 'NASA'))


def vars_of(person):
    return (person.given_name, person.surname)


class CslTests(unittest.TestCase):
    def test_arxiv_through_doi_org(self):
        a = registry.parse_csl(read(fixtures.CSL_DIR, ARXIV), ARXIV)
        self.assertEqual(a.doi, ARXIV)
        self.assertEqual(a.type, xlstore.JOURNAL_ARTICLE)
        self.assertEqual(a.issue.journal.title, 'arXiv')
        self.assertEqual([p.surname for p in a.authors], ['Zhu', 'Allison', 'Dunham', 'Yang'])
        self.assertEqual(a.get_publication_year(), '2020')

    def test_pages_and_other_kinds(self):
        record = {'type': 'article-journal', 'title': 'T', 'DOI': '10.1/x', 'page': '12-34',
                  'container-title': ['J'], 'volume': 3, 'issued': {'date-parts': [[2001, 2]]}}
        a = registry.parse_csl(json.dumps(record))
        self.assertEqual((a.first_page, a.last_page, a.issue.volume, a.issue.journal.title),
                         ('12', '34', '3', 'J'))
        self.assertIsNone(registry.parse_csl(json.dumps(dict(record, type='dataset'))))


class RoutingTests(unittest.TestCase):
    """Which service is asked about a DOI"""

    def setUp(self):
        self.asked = []

        def recorder(name, answer):
            def fetch(doi):
                self.asked.append(name)
                return answer(doi)
            return fetch
        patches = [
            mock.patch.object(crossref, 'fetch_unixref', recorder('crossref', fixtures.captured_unixref)),
            mock.patch.object(registry, 'fetch_agency', recorder('agency', fixtures.captured_by_doi(fixtures.AGENCY_DIR))),
            mock.patch.object(registry, 'fetch_csl', recorder('csl', fixtures.captured_by_doi(fixtures.CSL_DIR))),
            mock.patch.object(datacite, 'fetch', recorder('datacite', fixtures.captured_by_doi(fixtures.DATACITE_DIR))),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_crossref_first(self):
        self.assertEqual(registry.get_article_from_doi('10.1038/nature09828').doi, '10.1038/nature09828')
        self.assertEqual(self.asked, ['crossref'])

    def test_arxiv_goes_straight_to_datacite(self):
        self.assertEqual(registry.get_article_from_doi(ARXIV).doi, ARXIV)
        self.assertEqual(self.asked, ['datacite'])

    def test_another_agency_through_doi_org(self):
        with mock.patch.object(registry, 'fetch_agency', lambda doi: '[{"DOI": "%s", "RA": "mEDRA"}]' % doi), \
                mock.patch.object(registry, 'fetch_csl', lambda doi: read(fixtures.CSL_DIR, ARXIV)):
            a = registry.get_article_from_doi('10.1400/12345')
        self.assertEqual(a.title.split()[0], 'Fault')
        self.assertEqual(self.asked, ['crossref'])

    def test_unknown_everywhere(self):
        self.assertIsNone(registry.get_article_from_doi('10.9999/none'))
        self.assertEqual(self.asked, ['crossref', 'agency'])

    def test_crossref_s_but_not_a_paper(self):
        with mock.patch.object(crossref, 'fetch_unixref', lambda doi: None), \
                mock.patch.object(registry, 'fetch_agency', lambda doi: '[{"DOI": "%s", "RA": "Crossref"}]' % doi):
            self.assertIsNone(registry.get_article_from_doi('10.1/x'))
        self.assertEqual(self.asked, [])


class ArxivIdTests(unittest.TestCase):
    def test_identifiers_in_text(self):
        self.assertEqual(registry.arxiv_doi('arXiv:2001.03852v2 [physics.geo-ph] 15 May 2020'), ARXIV)
        self.assertEqual(registry.arxiv_doi('see arXiv: 1501.00001'), '10.48550/arXiv.1501.00001')
        self.assertEqual(registry.arxiv_doi('arXiv:hep-th/9901001v1'), '10.48550/arXiv.hep-th/9901001')
        self.assertEqual(registry.arxiv_doi('arXiv:math.AG/0601001'), '10.48550/arXiv.math.AG/0601001')
        self.assertIsNone(registry.arxiv_doi('no identifier, 2001.03852 alone'))

    def test_urls(self):
        for url in ('https://arxiv.org/abs/2001.03852', 'https://arxiv.org/pdf/2001.03852v2',
                    'http://export.arxiv.org/abs/2001.03852v1', 'https://arxiv.org/pdf/2001.03852.pdf'):
            self.assertEqual(registry.arxiv_doi_from_url(url), ARXIV, url)
        self.assertIsNone(registry.arxiv_doi_from_url('https://example.org/abs/2001.03852'))


class ArxivImportTests(AgentTest):
    def test_imported_as_the_preprint_from_its_stamp(self):
        # The PDF also prints the journal's DOI, whose record has the same
        # title, so it would pass the title check too; it must not win
        lookup = registry.get_article_from_doi

        def with_published(doi):
            if doi.lower() == ARXIV_PUBLISHED.lower():
                a = lookup(ARXIV)
                a.doi, a.type, a.version_of = ARXIV_PUBLISHED, xlstore.JOURNAL_ARTICLE, None
                return a
            return lookup(doi)
        cmd.import_tags = ('imp',)
        with mock.patch.object(registry, 'get_article_from_doi', with_published):
            self.assertEqual(with_published(ARXIV_PUBLISHED).doi, ARXIV_PUBLISHED)
            cmd.import_file(pdf(ARXIV_PDF))
        [(doi, type, version_of)] = self.query("SELECT doi, type, version_of FROM article "
                                               "WHERE type='preprint'")
        self.assertEqual((doi, type, version_of), (ARXIV, 'preprint', ARXIV_PUBLISHED))

    def test_with_doi_given_in_any_case(self):
        cmd.import_file(pdf(ARXIV_PDF), ARXIV.lower())
        cmd.import_file(pdf(ARXIV_PDF), ARXIV)
        self.assertEqual(len(self.query('SELECT id FROM article')), 1)

    def test_found_from_an_arxiv_url(self):
        self.assertEqual(cmd.find_doi_in_url('https://arxiv.org/abs/2001.03852v2'), ARXIV)
