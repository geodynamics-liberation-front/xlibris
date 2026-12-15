#!/usr/bin/env python3
"""
Refreshes the captured CrossRef responses: unixref XML for DOIs in
test/fixtures/unixref, and the works recorded with a PII in
test/fixtures/alternative-id.

    python3 test/update_fixtures.py               # refresh every capture
    python3 test/update_fixtures.py 10.x/abc      # capture a new DOI as well
    python3 test/update_fixtures.py S0031920101002187   # or a new PII
    python3 test/update_fixtures.py --title "Some title" # or a title search

Title searches go in test/fixtures/bibliographic, as the search text and
CrossRef's response, and keep only the DOIs.

Reference lists (<citation_list>) are removed: xlibris does not read them and
they make up most of each file.  After a refresh, `git diff test/fixtures`
shows what CrossRef changed.
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, 'cases'))
sys.path.insert(0, os.path.join(HERE, '..', 'src'))

import fixtures  # noqa: E402
import xlibris.crossref as crossref  # noqa: E402
import xlibris.lookup as lookup  # noqa: E402
import xlibris.pii as pii  # noqa: E402

CITATION_LIST = re.compile(r'\s*<citation_list>.*?</citation_list>', re.S)


def main(args):
    extra, extra_titles = [], []
    while args:
        arg = args.pop(0)
        if arg == '--title':
            extra_titles.append(args.pop(0))
        else:
            extra.append(arg)
    extra_piis = [pii.normalize(e) for e in extra if pii.is_pii(e)]
    extra_dois = [e for e in extra if not pii.is_pii(e)]
    status = 0
    for title in sorted(set(fixtures.captured_searches()) | set(extra_titles)):
        text = crossref.fetch_bibliographic(title, lookup.TITLE_MATCHES)
        if text is None:
            print('FAILED   %s' % title)
            status = 1
            continue
        os.makedirs(fixtures.BIBLIOGRAPHIC_DIR, exist_ok=True)
        with open(fixtures.bibliographic_path(title), 'w', encoding='utf-8') as f:
            f.write(json.dumps({'query': title, 'response': json.loads(text)},
                               indent=2, sort_keys=True, ensure_ascii=False) + '\n')
        print('updated  %s' % title)
    for alternative_id in sorted(set(fixtures.captured_alternative_ids()) | set(extra_piis)):
        text = crossref.fetch_alternative_id(alternative_id)
        if text is None:
            print('FAILED   %s' % alternative_id)
            status = 1
            continue
        # Pretty-printed, so that git diff shows what changed
        os.makedirs(fixtures.ALTERNATIVE_ID_DIR, exist_ok=True)
        with open(fixtures.alternative_id_path(alternative_id), 'w', encoding='utf-8') as f:
            f.write(json.dumps(json.loads(text), indent=2, sort_keys=True) + '\n')
        print('updated  %s' % alternative_id)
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
