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
