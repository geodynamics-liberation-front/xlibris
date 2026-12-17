"""Reading CrossRef unixref XML, using captured responses."""
import unittest

from . import fixtures

# Taken from the captured XML, read independently of xlibris
ARTICLES = {
    '10.1146/annurev.earth.36.031207.124326': dict(
        title='Rheology of the Lower Crust and Upper Mantle: Evidence from Rock '
              'Mechanics, Geodesy, and Field Observations',
        authors=[('Roland', 'Bürgmann'), ('Georg', 'Dresen')],
        journal='Annual Review of Earth and Planetary Sciences',
        issn={'print': '00846597', 'electronic': '15454495'},
        volume='36', issue='1', pages=(531, 567), year='2008'),
    '10.1038/nature09828': dict(
        title='Seismic tremors and magma wagging during explosive volcanism',
        authors=[('A. Mark', 'Jellinek'), ('David', 'Bercovici')],
        journal='Nature',
        issn={'print': '00280836', 'electronic': '14764687'},
        volume='470', issue='7335', pages=(522, 525), year='2011'),
    '10.1007/s11068-008-9033-8': dict(
        title='Development of microscopic systems for high-speed dual-excitation '
              'ratiometric Ca2+ imaging',
        authors=[('Takashi', 'Fukano'), ('Satoshi', 'Shimozono'), ('Atsushi', 'Miyawaki')],
        journal='Brain Cell Biology',
        issn={'print': '15597105', 'electronic': '15597113'},
        volume='36', issue='1-4', pages=(43, 52), year='2008'),
    '10.1126/science.244.4907.950': dict(
        title="Three-Dimensional Spherical Models of Convection in the Earth's Mantle",
        authors=[('Dave', 'Bercovici'), ('Gerald', 'Schubert'), ('Gary A.', 'Glatzmaier')],
        journal='Science',
        issn={'print': '00368075', 'electronic': '10959203'},
        volume='244', issue='4907', pages=(950, 955), year='1989'),
    '10.1038/nature09839': dict(
        title='Extended megadroughts in the southwestern United States during '
              'Pleistocene interglacials',
        authors=[('Peter J.', 'Fawcett'), ('Josef P.', 'Werne'), ('R. Scott', 'Anderson'),
                 ('Jeffrey M.', 'Heikoop'), ('Erik T.', 'Brown'), ('Melissa A.', 'Berke'),
                 ('Susan J.', 'Smith'), ('Fraser', 'Goff'), ('Linda', 'Donohoo-Hurley'),
                 ('Luz M.', 'Cisneros-Dozal'), ('Stefan', 'Schouten'),
                 ('Jaap S.', 'Sinninghe Damsté'), ('Yongsong', 'Huang'), ('Jaime', 'Toney'),
                 ('Julianna', 'Fessenden'), ('Giday', 'WoldeGabriel'), ('Viorel', 'Atudorei'),
                 ('John W.', 'Geissman'), ('Craig D.', 'Allen')],
        journal='Nature',
        issn={'print': '00280836', 'electronic': '14764687'},
        volume='470', issue='7335', pages=(518, 521), year='2011'),
    '10.1038/nature12037': dict(
        title='Visualization of an endogenous retinoic acid gradient across '
              'embryonic development',
        authors=[('Satoshi', 'Shimozono'), ('Tadahiro', 'Iimura'), ('Tetsuya', 'Kitaguchi'),
                 ('Shin-ichi', 'Higashijima'), ('Atsushi', 'Miyawaki')],
        journal='Nature',
        issn={'print': '00280836', 'electronic': '14764687'},
        volume='496', issue='7445', pages=(363, 366), year='2013'),
}


BOOK_CHAPTER = '10.1016/S0091-679X(08)85016-9'
BOOK = dict(type='book', volume='', issue='', pages=(None, None))
# One ISSN given as both print and electronic, and no page numbers
ARTICLES['10.1029/2001GC000171'] = dict(
    title='Predicting plate velocities with mantle circulation models',
    authors=[('Thorsten W.', 'Becker'), ('Richard J.', "O'Connell")],
    journal='Geochemistry, Geophysics, Geosystems',
    issn={'print': '15252027', 'electronic': '15252027'},
    volume='2', issue='12', pages=(None, None), year='2001')

CHAPTER = dict(type='book-chapter', volume='', issue='')

# Books and chapters, from the captured XML read independently of xlibris.
# A book in a series has the series as its journal; otherwise the book is its own.
ARTICLES.update({
    # A chapter in a series; the record lists no authors and the book has no DOI
    BOOK_CHAPTER: dict(CHAPTER,
        title='Engineering FRET Constructs Using CFP and YFP',
        authors=[],
        journal='Methods in Cell Biology', issn={'print': '0091679X'},
        volume='85', pages=(381, 393), year='2008',
        book_title='Fluorescent Proteins', publisher='Elsevier', isbn='9780123725585'),
    # A chapter in an edited book with its own DOI
    '10.1515/9781501509476-010': dict(CHAPTER,
        title='6. Water in Nominally Anhydrous Crustal Minerals: Speciation, '
              'Concentration, and Geologic Significance',
        authors=[('Elizabeth A.', 'Johnson')],
        editors=[('Hans', 'Keppler'), ('Joseph R.', 'Smyth')],
        journal='Water in Nominally Anhydrous Minerals', issn={},
        pages=(117, 154), year='2006',
        book_title='Water in Nominally Anhydrous Minerals', publisher='De Gruyter',
        isbn='9781501509476'),
    # A chapter of a monograph
    '10.1007/978-3-031-19502-0_8': dict(CHAPTER,
        title='Reinforcement Learning',
        authors=[('Reza', 'Borhani'), ('Soheila', 'Borhani'), ('Aggelos K.', 'Katsaggelos')],
        journal='Fundamentals of Machine Learning and Deep Learning in Medicine', issn={},
        pages=(165, 189), year='2022',
        book_title='Fundamentals of Machine Learning and Deep Learning in Medicine',
        publisher='Springer International Publishing', isbn='978-3-031-19501-3'),
    # A chapter of the edited book below
    '10.7551/mitpress/6703.003.0008': dict(CHAPTER,
        title='Continental Fault Structure and Rheology from the Frictional-to-Viscous '
              'Transition Downward',
        authors=[('Mark R.', 'Handy'), ('Greg', 'Hirth'), ('Roland', 'Bürgmann')],
        editors=[('Mark R.', 'Handy'), ('Greg', 'Hirth'), ('Niels', 'Hovius')],
        journal='Tectonic Faults: Agents of Change on a Dynamic Earth', issn={},
        pages=(139, 182), year='2007',
        book_title='Tectonic Faults: Agents of Change on a Dynamic Earth',
        publisher='The MIT Press', isbn='9780262274845'),
    # A whole edited book, with a subtitle.  CrossRef lists one author besides the editors.
    '10.7551/mitpress/6703.001.0001': dict(BOOK,
        title='Tectonic Faults: Agents of Change on a Dynamic Earth',
        authors=[('Gloria', 'Custance')],
        editors=[('Mark R.', 'Handy'), ('Greg', 'Hirth'), ('Niels', 'Hovius')],
        journal='Tectonic Faults: Agents of Change on a Dynamic Earth', issn={},
        year='2007',
        book_title='Tectonic Faults: Agents of Change on a Dynamic Earth',
        publisher='The MIT Press', isbn='9780262274845'),
    # A whole monograph, with print and electronic ISBNs
    '10.1007/978-94-017-3427-1': dict(BOOK,
        title='The Philosophy of Quantum Mechanics',
        authors=[('D. I.', 'Blokhintsev')],
        journal='The Philosophy of Quantum Mechanics', issn={},
        year='1968',
        book_title='The Philosophy of Quantum Mechanics',
        publisher='Springer Netherlands', isbn='978-90-481-8335-7'),
})

PAPER = dict(type='proceedings-article', volume='', issue='', issn={}, editors=[])

# Conference papers.  A proceedings volume in a series has the series as its
# journal; otherwise the volume is its own.
ARTICLES.update({
    # The example from issue #3
    '10.1109/FPL.2006.311191': dict(PAPER,
        title='High Performance Scientific Computing Using FPGAs with IEEE Floating Point '
              'and Logarithmic Arithmetic for Lattice QCD',
        authors=[('Owen', 'Callanan'), ('David', 'Gregg'), ('Andy', 'Nisbet'), ('Mike', 'Peardon')],
        journal='2006 International Conference on Field Programmable Logic and Applications',
        pages=(1, 6), year='2006',
        book_title='2006 International Conference on Field Programmable Logic and Applications',
        publisher='IEEE', isbn='1-4244-0312-X',
        conference=('2006 International Conference on Field Programmable Logic and Applications',
                    'Madrid, Spain', '2006-08-28/2006-08-30')),
    # In a series with a volume number; editors listed on the paper among the
    # authors; an article number for a page
    '10.1117/12.849647': dict(PAPER,
        title='Thin film thickness measurement of whole field based on spatial carrier '
              'frequency interferometry',
        authors=[('Junhong', 'Su'), ('Lihong', 'Yang'), ('Jinman', 'Ge')],
        editors=[('Chenggen', 'Quan'), ('Kemao', 'Qian'), ('Anand K.', 'Asundi'), ('Fook S.', 'Chau')],
        journal='SPIE Proceedings', issn={'': '0277786X'}, volume='7522',
        pages=('75226L', None), year='2009',
        book_title='Fourth International Conference on Experimental Mechanics',
        publisher='SPIE',
        # The date only as text
        conference=('Fourth International Conference on Experimental Mechanics',
                    'Singapore, Singapore', 'Wednesday 18 November 2009')),
    # No pages
    '10.1115/84-GT-234': dict(PAPER,
        title='Hot-Wire Measurements of Velocity and Temperature Fluctuations in a Heated '
              'Turbulent Boundary Layer',
        authors=[('M. F.', 'Blair'), ('J. C.', 'Bennett')],
        journal='Volume 4: Heat Transfer; Electric Power',
        pages=(None, None), year='1984',
        book_title='Volume 4: Heat Transfer; Electric Power',
        publisher='American Society of Mechanical Engineers', isbn='978-0-7918-7949-8',
        conference=('ASME 1984 International Gas Turbine Conference and Exhibit',
                    'Amsterdam, The Netherlands', '1984-06-04/1984-06-07')),
    # The first author (sequence="first") is listed sixth; the conference
    # chairs are not the paper's people
    '10.22323/1.336.0154': dict(PAPER,
        title='Study of deconfined quark matter at zero temperature and high density',
        authors=[('Alexander', 'Nikolaev'), ('Nikita', 'Astrakhantsev'), ('Vitaly', 'Bornyakov'),
                 ('Victor', 'Braguta'), ('Ernst-Michael', 'Ilgenfritz'),
                 ('Andrey Yuryevich', 'Kotov'), ('Alexander', 'Rothkopf')],
        journal='Proceedings of XIII Quark Confinement and the Hadron Spectrum — PoS(Confinement2018)',
        pages=(154, None), year='2019',
        book_title='Proceedings of XIII Quark Confinement and the Hadron Spectrum — PoS(Confinement2018)',
        publisher='Sissa Medialab',
        # A start date only
        conference=('XIII Quark Confinement and the Hadron Spectrum',
                    'Maynooth University , Ireland', '2018-07-31')),
})

# Elsevier articles found by PII (issue #5), journal articles like the rest
ARTICLES.update({
    '10.1016/S0031-9201(01)00218-7': dict(
        title='Subduction zones: observations and geodynamic models',
        authors=[('Scott D.', 'King')],
        journal='Physics of the Earth and Planetary Interiors', issn={'print': '00319201'},
        volume='127', issue='1-4', pages=(9, 24), year='2001'),
    '10.1016/0040-1951(93)90087-Z': dict(
        title='Narrow subducting slabs and the origin of backarc basins',
        authors=[('Jack', 'Dvorkin'), ('Amos', 'Nur'), ('Gary', 'Mavko'), ('Zvi', 'Ben-Avraham')],
        journal='Tectonophysics', issn={'print': '00401951'},
        volume='227', issue='1-4', pages=(63, 79), year='1993'),
    '10.1016/j.tecto.2009.10.008': dict(
        title='Interactions of 3D mantle flow and continental lithosphere near passive margins',
        authors=[('R.J.', 'Farrington'), ('D.R.', 'Stegman'), ('L.N.', 'Moresi'),
                 ('M.', 'Sandiford'), ('D.A.', 'May')],
        journal='Tectonophysics', issn={'print': '00401951'},
        volume='483', issue='1-2', pages=(20, 28), year='2010'),
})

# Found by title (issue #6)
ARTICLES.update({
    '10.1046/j.1365-246X.1998.00521.x': dict(
        title='Mantle convection with a brittle lithosphere: thoughts on the global '
              'tectonic styles of the Earth and Venus',
        authors=[('Louis', 'Moresi'), ('Viatcheslav', 'Solomatov')],
        journal='Geophysical Journal International',
        issn={'print': '0956540X', 'electronic': '1365246X'},
        volume='133', issue='3', pages=(669, 682), year='1998'),
    # The title has a U+2010 hyphen
    '10.1029/JB095iB09p14105': dict(
        title='Mantle dynamics in Mars and Venus: Influence of an immobile lithosphere on '
              'three\u2010dimensional mantle convection',
        authors=[('G.', 'Schubert'), ('D.', 'Bercovici'), ('G. A.', 'Glatzmaier')],
        journal='Journal of Geophysical Research: Solid Earth', issn={'print': '01480227'},
        volume='95', issue='B9', pages=(14105, 14129), year='1990'),
})

# A preprint, whose server stands in for the journal
ARTICLES.update({
    '10.5194/egusphere-2025-6546': dict(
        type='preprint',
        title='Lagrangian tracking methods applied to free surface boundaries in numerical '
              'geodynamic models',
        authors=[('Timothy Stephen', 'Gray'), ('Paul James', 'Tackley'), ('Taras', 'Gerya')],
        journal='EGUsphere', issn={}, volume='', issue='', pages=(None, None), year='2026'),
    # Retitled after it was posted; its record names no server
    '10.31223/X51K5G': dict(
        type='preprint',
        title='Sea-level stability over geologic time owing to limited deep subduction of '
              'hydrated mantle',
        authors=[('Nestor', 'Cerpa'), ('Diane', 'Arcay'), ('José Alberto', 'Padrón-Navarta')],
        journal='EarthArXiv', issn={}, volume='', issue='', pages=(None, None), year='2022'),
})


# CrossRef's test prefix: no real volume DOI was captured, so one is made
# from the IEEE paper's record by taking the paper out and giving the
# volume a DOI and an editor
VOLUME_DOI = '10.5555/fpl.2006'


def proceedings_volume():
    text = without(fixtures.read_fixture('10.1109/FPL.2006.311191'),
                   '<conference_paper', '</conference_paper>')
    return text.replace(
        '<proceedings_title>',
        '<contributors><person_name contributor_role="editor" sequence="first">'
        '<given_name>Ana</given_name><surname>Example</surname></person_name></contributors>'
        '<proceedings_title>', 1).replace(
        '</proceedings_metadata>',
        '<doi_data><doi>%s</doi><resource>https://example.org/fpl2006</resource></doi_data>'
        '</proceedings_metadata>' % VOLUME_DOI, 1)


def parse(text):
    import xlibris.crossref as crossref
    return crossref.parse_doi_xml(crossref.parse_unixref(text))


def without(text, start, end):
    """text with everything from start up to and including end removed"""
    i = text.index(start)
    return text[:i] + text[text.index(end, i) + len(end):]


def names(persons):
    return [(p.given_name, p.surname) for p in persons]


class ParseTests(unittest.TestCase):
    def assertArticle(self, doi, expected, article=None):
        a = article or fixtures.parse_fixture(doi)
        self.assertEqual(a.doi, doi)
        self.assertEqual(a.type, expected.get('type', 'journal-article'))
        self.assertEqual(a.title, expected['title'])
        self.assertEqual(names(a.authors), expected['authors'])
        self.assertEqual(names(a.editors), expected.get('editors', []))
        self.assertEqual(a.issue.journal.title, expected['journal'])
        self.assertEqual(dict(a.issue.journal.issn), expected['issn'])
        self.assertEqual((a.issue.volume, a.issue.issue), (expected['volume'], expected['issue']))
        self.assertEqual((a.issue.title, a.issue.publisher, a.issue.isbn),
                         (expected.get('book_title', ''), expected.get('publisher', ''),
                          expected.get('isbn', '')))
        self.assertEqual((a.first_page, a.last_page), expected['pages'])
        self.assertEqual((a.issue.conference, a.issue.conference_location, a.issue.conference_date),
                         expected.get('conference', ('', '', '')))
        self.assertEqual(a.get_publication_year(), expected['year'])
        self.assertTrue(a.url.startswith('http'))

    def test_captured_records(self):
        for doi, expected in ARTICLES.items():
            with self.subTest(doi=doi):
                self.assertArticle(doi, expected)

    def test_every_capture_is_covered(self):
        self.assertEqual(set(fixtures.captured_dois()), set(ARTICLES))

    def test_book_outside_a_series(self):
        # The book's own title stands in for the journal, with no ISSN
        text = without(fixtures.read_fixture(BOOK_CHAPTER), '<series_metadata', '</series_metadata>')
        text = text.replace('book_series_metadata', 'book_metadata')
        expected = dict(ARTICLES[BOOK_CHAPTER], journal='Fluorescent Proteins', issn={})
        self.assertArticle(BOOK_CHAPTER, expected, parse(text))

    def test_journal_article_without_issue(self):
        doi = '10.1038/nature09828'
        text = without(fixtures.read_fixture(doi), '<journal_issue', '</journal_issue>')
        expected = dict(ARTICLES[doi], volume='', issue='')
        self.assertArticle(doi, expected, parse(text))

    def test_whole_journal_is_not_an_article(self):
        text = without(fixtures.read_fixture('10.1038/nature09828'), '<journal_article', '</journal_article>')
        self.assertIsNone(parse(text))

    def test_proceedings_without_paper_or_volume_doi_is_not_an_article(self):
        doi = '10.1109/FPL.2006.311191'
        text = without(fixtures.read_fixture(doi), '<conference_paper', '</conference_paper>')
        self.assertIsNone(parse(text))

    def test_whole_proceedings_volume(self):
        article = parse(proceedings_volume())
        self.assertArticle(VOLUME_DOI, dict(ARTICLES['10.1109/FPL.2006.311191'],
                                            type='proceedings',
                                            title='2006 International Conference on Field Programmable '
                                                  'Logic and Applications',
                                            authors=[], editors=[('Ana', 'Example')],
                                            pages=(None, None)),
                           article)

    def test_unsupported_record_type(self):
        self.assertIsNone(parse(
            '<?xml version="1.0"?><doi_records><doi_record><crossref>'
            '<dissertation><titles><title>A thesis</title></titles></dissertation>'
            '</crossref></doi_record></doi_records>'))

    def test_unknown_doi(self):
        import xlibris.crossref as crossref
        self.assertIsNone(crossref.parse_unixref(
            '<?xml version="1.0"?><doi_records><doi_record><crossref>'
            '<error>doi:10.9999/none not found in CrossRef</error>'
            '</crossref></doi_record></doi_records>'))
