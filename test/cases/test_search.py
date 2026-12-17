"""Full-text search: keeping the text of the library's PDFs, and searching it"""
import argparse
import io
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from .test_agent_import import AgentTest, load_script, PROXY_DOI, OTHER_DOI
from .test_pdf_metadata import pdf
import xlibris.command as cmd
import xlibris.fulltext as ft
import xlibris.placeholder as xplaceholder
import xlibris.search as xsearch
import xlibris.xlibris_store as xlstore

# Three pages; the second has what is searched for.  Its first page shows
# PROXY_DOI's title, so it imports under that DOI.
PAPER_PDF = 'fulltext_paper.pdf'
# One page, with OTHER_DOI's title
OTHER_PDF = 'fulltext_other.pdf'
# No text at all
SCAN_PDF = 'fulltext_scan.pdf'


class PassageTests(unittest.TestCase):
    def test_line_end_hyphens_both_ways(self):
        [(text, joined)] = ft.passages_of_page('strongly temperature-\ndependent and wag-\nging')
        self.assertEqual(text, 'strongly temperature-dependent and wag-ging')
        self.assertEqual(joined, 'strongly temperaturedependent and wagging')

    def test_ligatures(self):
        [(text, joined)] = ft.passages_of_page('the ﬂuid is eﬃcient')
        self.assertEqual(text, 'the fluid is efficient')
        self.assertEqual(joined, '')

    def test_a_lost_ti_ligature(self):
        # As pdftotext gives PowerPoint's PDFs in fonts such as Calibri
        [(text, _)] = ft.passages_of_page('Mantle Convec=on and es=mates, where a=b and T=10')
        self.assertEqual(text, 'Mantle Convection and estimates, where a=b and T=10')

    def test_long_pages_are_split_and_short_blocks_merged(self):
        page = '\n\n'.join(['word ' * 30] * 3 + ['other ' * 500])
        passages = ft.passages_of_page(page)
        self.assertEqual(passages[0][0].split().count('word'), 90)
        self.assertTrue(all(len(t.split()) <= ft.PASSAGE_MAX_WORDS for t, _ in passages))
        self.assertEqual(sum(len(t.split()) for t, _ in passages), 590)


class QueryTests(unittest.TestCase):
    def test_words_and_phrases(self):
        self.assertEqual(ft.keyword_query('"compaction pressure" melt'), '"compaction pressure" AND "melt"')

    def test_hyphenated_words_split_or_joined(self):
        self.assertEqual(ft.keyword_query('temperature-dependent'),
                         '("temperature dependent" OR "temperaturedependent")')

    def test_ligatures_and_case(self):
        self.assertEqual(ft.keyword_query('ﬂuid'), '"fluid"')

    def test_operators_are_words(self):
        # Nothing a person types is taken as FTS5 syntax
        self.assertEqual(ft.keyword_query('NOT melt* title:x (a OR b)'),
                         '"NOT" AND "melt" AND ("title x" OR "titlex") AND "a" AND "OR" AND "b"')

    def test_errors(self):
        with self.assertRaises(ft.QueryError):
            ft.keyword_query('"compaction pressure')
        with self.assertRaises(ft.QueryError):
            ft.keyword_query('-- " "')


class TextStoreTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.store = ft.TextStore(os.path.join(self.dir, ft.TEXT_FILE))

    def found(self, query):
        return [(r.article_id, r.page) for r in self.store.keyword_search(ft.keyword_query(query))]

    def test_hyphens_ligatures_and_stems(self):
        # As a pdftotext that does not join words across lines gives them
        self.store.store(1, 'x', ft.TEXT, ['A temperature-\ndependent ﬂuid is weakening the wag-\nging rock'])
        for query in ('temperature-dependent', '"temperature dependent fluid"', 'FLUID',
                      'weaken', 'wagging', 'wag-ging'):
            self.assertEqual(self.found(query), [(1, 1)], query)
        self.assertEqual(self.found('"dependent temperature"'), [])

    def test_a_lost_ti_ligature_is_found(self):
        self.store.store(1, 'x', ft.TEXT, ['Geodynamics III: Mantle Convec=on'])
        self.assertEqual(self.found('"mantle convection"'), [(1, 1)])

    def test_marks(self):
        self.store.store(1, 'x', ft.TEXT, ['The compaction pressure falls'])
        [r] = self.store.keyword_search(ft.keyword_query('"compaction pressure"'))
        # A phrase is marked as one
        self.assertEqual([r.text[s:e] for s, e in r.marks], ['compaction pressure'])
        [r] = self.store.keyword_search(ft.keyword_query('pressure compaction'))
        self.assertEqual([r.text[s:e] for s, e in r.marks], ['compaction', 'pressure'])

    def test_replaced_and_removed(self):
        self.store.store(1, 'x', ft.TEXT, ['magma'])
        self.store.store(1, 'y', ft.TEXT, ['basalt'])
        self.assertEqual(self.found('magma'), [])
        self.assertEqual(self.found('basalt'), [(1, 1)])
        self.store.remove(1)
        self.assertEqual(self.found('basalt'), [])
        self.assertIsNone(self.store.document(1))

    def test_index_is_separate_from_the_text(self):
        self.store.store(1, 'x', ft.TEXT, ['magma', 'basalt'])
        self.store.drop_keyword_index()
        self.assertEqual(self.store.counts()[1], 2)
        self.assertEqual(self.store.page(1, 2), ['basalt'])
        self.store.rebuild_keyword_index()
        self.assertEqual(self.found('basalt'), [(1, 2)])
        # Opening it again puts back an index that was dropped
        self.store.drop_keyword_index()
        reopened = ft.TextStore(self.store.db_file)
        self.assertEqual([r.page for r in reopened.keyword_search('"magma"')], [1])

    def test_passages_keep_their_place(self):
        self.store.store(7, 'x', ft.TEXT, ['first page', 'second page\n\n' + 'more ' * 300])
        [r] = self.store.keyword_search('"second"')
        self.assertEqual((r.article_id, r.page, r.position), (7, 2, 0))

    def test_extract_statuses(self):
        self.assertEqual(ft.extract(pdf(PAPER_PDF))[0], ft.TEXT)
        self.assertEqual(len(ft.extract(pdf(PAPER_PDF))[1]), 3)
        self.assertEqual(ft.extract(pdf(SCAN_PDF))[0], ft.NO_TEXT)
        self.assertEqual(ft.extract(os.path.join(self.dir, 'nothing.pdf'))[0], ft.FAILED)
        article = xlstore.Article('10.1/x', 'A paper we could not get', 'https://example.org', None, None, None)
        proxy = xplaceholder.make(article)
        self.addCleanup(os.remove, proxy)
        self.assertEqual(ft.extract(proxy)[0], ft.PLACEHOLDER)


class FuseTests(unittest.TestCase):
    def test_reciprocal_rank_fusion(self):
        def r(article, method, marks=()):
            return ft.Result(article, 1, 0, article, 'text', [list(m) for m in marks], 0.0, method)
        keyword = [r(1, 'keyword', [(0, 1)]), r(2, 'keyword')]
        other = [r(2, 'embedding'), r(3, 'embedding'), r(1, 'embedding', [(2, 3)])]
        fused = xsearch.fuse([keyword, other])
        self.assertEqual([f.article_id for f in fused], [2, 1, 3])
        self.assertEqual(fused[0].method, 'keyword+embedding')
        self.assertEqual(fused[1].marks, [[0, 1], [2, 3]])


class SearchTests(AgentTest):
    def setUp(self):
        super().setUp()
        cmd.import_tags = ('volcano',)
        cmd.import_file(pdf(PAPER_PDF), PROXY_DOI)
        cmd.import_tags = ('drought',)
        cmd.import_file(pdf(OTHER_PDF), OTHER_DOI)
        self.assertEqual(sorted(self.dois()), sorted([PROXY_DOI, OTHER_DOI]))

    def found(self, query, **kw):
        results, papers, _ = xsearch.search(query, **kw)
        return [(papers[r.article_id]['doi'], r.page) for r in results]

    def text_file(self):
        return os.path.join(os.path.dirname(self.settings.db_file), ft.TEXT_FILE)

    def article(self, doi):
        return self.settings.store.get_article_by_doi(doi)

    def test_text_is_kept_at_import(self):
        doc = xsearch.text_store().document(self.article(PROXY_DOI).id)
        self.assertEqual(doc[1:], (ft.TEXT, 3))

    def test_words_on_their_page(self):
        self.assertEqual(self.found('melt fraction'), [(PROXY_DOI, 2)])
        # Every word must be there
        self.assertEqual(self.found('melt megadroughts'), [])

    def test_phrase(self):
        self.assertEqual(sorted(self.found('"compaction pressure"')), [(PROXY_DOI, 2), (OTHER_DOI, 1)])
        self.assertEqual(self.found('"pressure compaction"'), [])

    def test_hyphenated_across_lines(self):
        # Broken across lines on page 2, at its hyphen and inside a word
        self.assertEqual(self.found('temperature-dependent'), [(PROXY_DOI, 2)])
        self.assertEqual(self.found('"magma is wagging"'), [(PROXY_DOI, 2)])

    def test_stems_and_case(self):
        self.assertEqual(self.found('WEAKENING'), [(OTHER_DOI, 1)])

    def test_tags(self):
        self.assertEqual(self.found('"compaction pressure"', tags=['drought']), [(OTHER_DOI, 1)])
        self.assertEqual(self.found('"compaction pressure"', tags=['drought', 'volcano']), [])
        self.assertEqual(self.found('"compaction pressure"', tags=['no-such-tag']), [])

    def test_author_journal_year(self):
        self.assertEqual(self.found('"compaction pressure"', authors=['bercovici']), [(PROXY_DOI, 2)])
        self.assertEqual(self.found('"compaction pressure"', authors=['Damste']), [(OTHER_DOI, 1)])
        self.assertEqual(self.found('"compaction pressure"', authors=['Sinninghe Damsté']), [(OTHER_DOI, 1)])
        self.assertEqual(self.found('"compaction pressure"', authors=['Donohoo']), [(OTHER_DOI, 1)])
        self.assertEqual(self.found('"compaction pressure"', authors=['Bercovic']), [])
        self.assertEqual(len(self.found('"compaction pressure"', journals=['nature'])), 2)
        self.assertEqual(self.found('"compaction pressure"', journals=['Science']), [])
        self.assertEqual(len(self.found('"compaction pressure"', year='2000-2020')), 2)
        self.assertEqual(self.found('"compaction pressure"', year='1990'), [])
        with self.assertRaises(xsearch.SearchError):
            xsearch.search('magma', year='recent')

    def test_limits(self):
        self.assertEqual(len(self.found('"compaction pressure"', limit=1)), 1)
        # magma is on both of the paper's first two pages
        self.assertEqual(len(self.found('magma', per_paper=1)), 1)
        self.assertEqual(len(self.found('magma', per_paper=0)), 2)

    def test_removed_papers_are_not_found(self):
        cmd.remove([self.article(PROXY_DOI).filename])
        self.assertEqual(self.found('"compaction pressure"'), [(OTHER_DOI, 1)])
        self.assertNotIn(PROXY_DOI, [d for d, in self.query('SELECT doi FROM article')])
        self.assertEqual(len(xsearch.text_store().article_ids()), 1)

    def test_text_of_a_paper_gone_without_xlibris_is_not_found(self):
        # Text whose paper is not in the library, as if left by a crash
        xsearch.text_store().store(999, 'x', ft.TEXT, ['compaction pressure'])
        self.assertNotIn(999, [r.article_id for r in xsearch.search('"compaction pressure"')[0]])
        xsearch.extract(out=io.StringIO())
        self.assertNotIn(999, xsearch.text_store().article_ids())

    def test_replaced_pdf_is_extracted_again(self):
        article = self.article(PROXY_DOI)
        os.chmod(os.path.join(self.settings.doc_dir, article.filename), 0o644)
        shutil.copyfile(pdf(SCAN_PDF), os.path.join(self.settings.doc_dir, article.filename))
        out = io.StringIO()
        xsearch.extract(out=out)
        self.assertEqual(xsearch.text_store().document(article.id)[1], ft.NO_TEXT)
        self.assertEqual(self.found('"compaction pressure"'), [(OTHER_DOI, 1)])
        self.assertIn('xlibris scans', out.getvalue())
        listed = io.StringIO()
        self.assertEqual(xsearch.scans(out=listed), 1)
        self.assertEqual(listed.getvalue(), '%s\tno text\n' % article.filename)

    def test_catching_up(self):
        # A library from before search: no text kept
        os.remove(self.text_file())
        self.assertEqual(self.found('magma'), [])
        out = io.StringIO()
        self.assertEqual(xsearch.extract(out=out), {ft.TEXT: 2})
        self.assertIn('[1/2]', out.getvalue())
        self.assertEqual(self.found('"compaction pressure"', per_paper=1, limit=1)[0][1] in (1, 2), True)
        # Run again, it does nothing more
        self.assertEqual(xsearch.extract(out=io.StringIO()), {})
        self.assertEqual(len(xsearch.extract(force=True, out=io.StringIO())), 1)

    def test_stopped_and_run_again(self):
        os.remove(self.text_file())
        real = ft.TextStore.update
        calls = []

        def stop_after_one(store, *a, **kw):
            if calls:
                raise KeyboardInterrupt
            calls.append(1)
            return real(store, *a, **kw)
        from unittest import mock
        out = io.StringIO()
        with mock.patch.object(ft.TextStore, 'update', stop_after_one):
            with self.assertRaises(KeyboardInterrupt):
                xsearch.extract(out=out)
        self.assertIn('run xlibris extract again', out.getvalue())
        self.assertEqual(xsearch.extract(out=io.StringIO()), {ft.TEXT: 1})

    def test_unsearched_papers_are_counted(self):
        article = self.article(OTHER_DOI)
        xsearch.text_store().remove(article.id)
        self.assertEqual(xsearch.search('magma')[2], 1)
        self.assertEqual(xsearch.search('magma', tags=['volcano'])[2], 0)

    def test_people_output(self):
        results, papers, unsearched = xsearch.search('"compaction pressure"', tags=['volcano'])
        out = io.StringIO()
        xsearch.print_results('"compaction pressure"', results, papers, unsearched, out=out)
        text = out.getvalue()
        filename = self.article(PROXY_DOI).filename
        self.assertIn('1. %s, page 2\n' % filename, text)
        self.assertIn('doi:%s  Jellinek & Bercovici (2011) Seismic tremors' % PROXY_DOI, text)
        self.assertIn('the **compaction pressure** of the matrix', text)
        self.assertIn('1 passage from 1 paper.', text)
        self.assertIn('read the page before relying on one', text)

    def test_json_output(self):
        results, papers, unsearched = xsearch.search('"compaction pressure"', tags=['volcano'])
        out = io.StringIO()
        xsearch.print_results('"compaction pressure"', results, papers, unsearched, as_json=True, out=out)
        data = json.loads(out.getvalue())
        self.assertEqual(data['version'], 1)
        self.assertEqual(data['methods'], ['keyword'])
        self.assertEqual(data['unsearched_papers'], 0)
        [r] = data['results']
        self.assertEqual({k: r[k] for k in ('rank', 'doi', 'page', 'type', 'year', 'filename')},
                         {'rank': 1, 'doi': PROXY_DOI, 'page': 2, 'type': 'journal-article', 'year': 2011,
                          'filename': self.article(PROXY_DOI).filename})
        self.assertEqual(r['passage'], {'page': 2, 'position': 0})
        self.assertEqual(r['authors'], ['A. Mark Jellinek', 'David Bercovici'])
        self.assertEqual([r['text'][s:e] for s, e in r['marks']], ['compaction pressure'])

    def test_page(self):
        out = io.StringIO()
        self.assertTrue(xsearch.page_text(self.article(PROXY_DOI).filename, [2], out=out))
        self.assertIn('page 2 of 3', out.getvalue())
        self.assertIn('compaction pressure', out.getvalue())
        self.assertFalse(xsearch.page_text(self.article(PROXY_DOI).filename, [9], out=io.StringIO()))

    def test_command_line(self):
        script = load_script()

        def run(*query, **kw):
            args = dict(query=list(query), tags=None, authors=None, journals=None, year=None,
                        limit=20, per_paper=3, methods=None, json=True)
            args.update(kw)
            from unittest import mock
            try:
                with mock.patch('sys.stdout', io.StringIO()), mock.patch('sys.stderr', io.StringIO()):
                    script.search(argparse.Namespace(**args))
            except SystemExit as e:
                return e.code
            return 0
        self.assertEqual(run('"compaction', 'pressure"'), 0)
        self.assertEqual(run('megadroughts', tags=['volcano']), 1)
        self.assertEqual(run('"unclosed'), 2)

    def test_guidance(self):
        guidance = cmd.agent_guidance()
        for words in ('xlibris search', '--json', 'cite', 'page', 'xlibris page',
                      'not a substitute for reading'):
            self.assertIn(words, guidance)


class WeighingTests(unittest.TestCase):
    def test_cited_authors(self):
        self.assertEqual(xsearch.cited_authors(['Hansen']), 'Hansen')
        self.assertEqual(xsearch.cited_authors(['Hansen', 'Yuen']), 'Hansen & Yuen')
        self.assertEqual(xsearch.cited_authors(['Lee', 'Kim', 'Park']), 'Lee et al.')
        self.assertEqual(xsearch.cited_authors([]), '')

    def test_a_reference_list(self):
        self.assertTrue(xsearch.looks_like_references(
            'Wilson, J. T. (1966). Did the Atlantic close and then re-open? Nature, 211, 676-681. '
            'Fuchs, L., & Becker, T. W. (2019). Role of strain-dependent weakening memory. GJI, 218, 601. '
            'Bercovici, D. (2003). The generation of plate tectonics. EPSL, 205, 107-121. '
            'Tackley, P. J. (2000). Self-consistent generation of tectonic plates. G3, 1.'))
        self.assertFalse(xsearch.looks_like_references(
            'The Atlantic Ocean closed in the Paleozoic and opened again in the Mesozoic, as the '
            'distribution of fossils on either side shows; see Wilson (1966) for the argument, which '
            'rests on faunal provinces, structural trends and the ages of orogenic belts.'))
        # Citations in passing, without page ranges
        self.assertFalse(xsearch.looks_like_references(
            'Plates weaken where they bend (Bercovici, 2003; Foley and Bercovici, 2014; Fuchs and '
            'Becker, 2019), and the weakening is remembered (Tackley, 2000; Landuyt et al., 2008).'))

    def test_in_title(self):
        words = xsearch._query_words('"Atlantic close"')
        self.assertTrue(xsearch._in_title(words, 'Did the Atlantic close and then re-open?'))
        self.assertTrue(xsearch._in_title(xsearch._query_words('fault valving'),
                                          'Fault valving and pore pressure evolution'))
        self.assertFalse(xsearch._in_title(words, 'Role of strain-dependent weakening memory'))
        self.assertFalse(xsearch._in_title([], 'Anything'))

    def test_rerank(self):
        def result(article_id, page, text, score):
            return ft.Result(article_id, page, 0, article_id, text, [], score, 'keyword')
        refs = ('Wilson, J. T. (1966). Did the Atlantic close? Nature, 211, 676-681. Hansen, U. (1993). '
                'GRL, 20, 1-4. Lee, C. (2023). G3, 24, 2. Keller, T. (2016). JoP, 57, 1.')
        ranked = [result(1, 18, refs, 10.0), result(2, 1, 'Did the Atlantic close and then re-open?', 4.0)]
        with mock.patch.object(xsearch, '_papers', lambda ids: {
                1: {'title': 'Role of strain-dependent weakening memory'},
                2: {'title': 'Did the Atlantic close and then re-open?'}}):
            self.assertEqual([r.article_id for r in xsearch.rerank('"Atlantic close"', ranked)], [2, 1])
            # Each weight on its own: the title, and a reference list
            ranked = [result(1, 5, 'The Atlantic did close in the Paleozoic.', 1.5),
                      result(2, 5, 'Whether the Atlantic did close.', 1.0)]
            self.assertEqual([r.article_id for r in xsearch.rerank('"Atlantic close"', ranked)], [2, 1])
            ranked = [result(1, 5, refs, 2.0), result(1, 6, 'Whether the Atlantic did close.', 1.0)]
            self.assertEqual([r.page for r in xsearch.rerank('"Atlantic close"', ranked)], [6, 5])
