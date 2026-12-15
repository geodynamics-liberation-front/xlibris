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

The import test looks up articles on CrossRef, so it needs network access.

    cd test
    python3 test.py
