xlibris
=====

A DOI based PDF management system.

Requirements
------------

- Python 3.12 or later (developed against Python 3.15)
- `pdftotext` from poppler-utils
- FUSE 2 and its headers (`libfuse-dev` on Debian/Ubuntu) to build `fuse-python`

Install
-------

    pip install .
    xlibris setup

Importing
---------

    xlibris import paper.pdf                       # a PDF that prints its DOI
    xlibris import 10.1038/nature09828             # a DOI
    xlibris import https://doi.org/10.1038/nature09828
    xlibris import https://example.org/paper.pdf   # a link to a PDF
    xlibris import S0031920101002187               # an Elsevier PII
    xlibris import "Mantle convection with a brittle lithosphere"   # a title

For a PDF, a DOI or PII in its metadata (title, keywords, subject and
XMP) is used first, then one printed in its text. If there is none, the
title in its metadata is searched for, and only works with a closely
matching title are offered. `pdfinfo`, from poppler-utils like
`pdftotext`, reads the metadata.

A title, of at least three words, is searched for in CrossRef and the best
matches are offered to choose from; `-t` searches for a shorter one. When a
PDF names no DOI, xlibris asks for one, and a PII or title can be typed
there instead.

DOIs can be of journal articles, book chapters, whole books or conference
papers. Metadata comes from CrossRef.

For a link, the DOI is taken from the link itself when it holds one, so
the page is not needed. ScienceDirect links hold a PII, Elsevier's own
identifier, which CrossRef turns into the DOI; so do PIIs printed on older
Elsevier PDFs that have no DOI. Otherwise the page is read for a DOI. Many
publishers block scripts. If a page can't be read, import by DOI, or save
the PDF from your browser and import the file.

xlibris downloads the PDF when the publisher's page links to one that it
can fetch, which in practice means open access. Otherwise it asks for a
PDF, or stores a one-page placeholder with a link to the article.

Editing
-------

CrossRef's records are sometimes wrong: a title in capitals, a misspelled
name. To fix one:

    xlibris edit paper.pdf                         # opens $EDITOR on a form
    xlibris edit paper.pdf 'title=A Better Title' 'authors=King, Scott D.'

The fields are title, authors, editors, year, pages, journal, abbreviation,
volume, issue, book_title, publisher, isbn, type and url. A journal's title
and abbreviation change it for all its articles; changing the volume, issue
or book title moves just this article. The PDF is renamed when its name
changes.

Tests
-----

The tests run offline: CrossRef is answered from XML captured in
`test/fixtures/unixref`.

    python3 test/test.py

To check that live CrossRef still returns the format the captures have
(this needs the network):

    XLIBRIS_LIVE_TESTS=1 python3 test/test.py

It compares which fields xlibris can read, not their values, so CrossRef
correcting a name or page does not fail it. If it fails, refresh the
captures and see what changed:

    python3 test/update_fixtures.py
    git diff test/fixtures

`update_fixtures.py` also takes DOIs to capture for new tests.
