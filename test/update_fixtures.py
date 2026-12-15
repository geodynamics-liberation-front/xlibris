#!/usr/bin/env python3
"""
Refreshes the captured CrossRef XML in test/fixtures/unixref.

    python3 test/update_fixtures.py            # refresh every captured DOI
    python3 test/update_fixtures.py 10.x/abc   # capture a new DOI as well

Reference lists (<citation_list>) are removed: xlibris does not read them and
they make up most of each file.  After a refresh, `git diff test/fixtures`
shows what CrossRef changed.
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, 'cases'))
sys.path.insert(0, os.path.join(HERE, '..', 'src'))

import fixtures  # noqa: E402
import xlibris.crossref as crossref  # noqa: E402

CITATION_LIST = re.compile(r'\s*<citation_list>.*?</citation_list>', re.S)


def main(extra_dois):
    status = 0
    for doi in sorted(set(fixtures.captured_dois()) | set(extra_dois)):
        text = crossref.fetch_unixref(doi)
        if text is None:
            print('FAILED   %s' % doi)
            status = 1
            continue
        with open(fixtures.fixture_path(doi), 'w', encoding='utf-8') as f:
            f.write(CITATION_LIST.sub('', text))
        print('updated  %s' % doi)
    return status


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
