"""The list of papers to download: xlibris want, wanted and fetch, and --move"""
import argparse
import io
import os
import shutil
from unittest import mock

from .test_agent_import import load_script, OTHER_DOI, PROXY_DOI
from .test_duplicates import DuplicateTest
import xlibris.command as cmd
import xlibris.placeholder as xplaceholder
import xlibris.wanted as xwanted
import xlibris.xlibris_db as xldb

FREE = 'https://hal.science/hal-01623155'


class FakeTerminal(object):
    """Answers fetch's questions in turn; a browser that downloads what it is given"""
    def __init__(self, answers, downloads):
        self.answers = list(answers)
        self.downloads = list(downloads)
        self.opened = []

    def read(self, prompt=''):
        return self.answers.pop(0)

    def download_in_browser(self, url):
        self.opened.append(url)
        return self.downloads.pop(0)


class WantTest(DuplicateTest):
    def want(self, doi=PROXY_DOI, urls=(FREE,), note='The interplate domain', tags=('imp',)):
        cmd.import_tags = tuple(tags)
        return xwanted.want(doi, urls, note)

    def run_script(self, func, **kw):
        out, err = io.StringIO(), io.StringIO()
        code = 0
        try:
            with mock.patch('sys.stdout', out), mock.patch('sys.stderr', err):
                getattr(load_script(), func)(argparse.Namespace(**kw))
        except SystemExit as e:
            code = e.code
        return code, out.getvalue() + err.getvalue()


class WantTests(WantTest):
    def test_a_paper_not_held_is_wanted_with_its_links_and_note(self):
        paper = self.want('https://doi.org/' + PROXY_DOI)
        self.assertTrue(xplaceholder.is_placeholder(paper))
        self.assertEqual(self.tag_names(paper), ['imp'])
        self.assertEqual(xwanted.links(paper), [FREE, 'https://doi.org/' + PROXY_DOI])
        out = io.StringIO()
        xwanted.report(out)
        self.assertIn('    The interplate domain\n    %s\n    https://doi.org/%s\n' % (FREE, PROXY_DOI),
                      out.getvalue())
        self.assertIn('xlibris fetch', out.getvalue())

    def test_wanted_again_adds_links_and_tags_and_replaces_the_note(self):
        self.want()
        paper = self.want(urls=(FREE, 'https://example.org/copy.pdf'), note='Again', tags=('benchmarks',))
        self.assertEqual(xwanted.links(paper), [FREE, 'https://example.org/copy.pdf', 'https://doi.org/' + PROXY_DOI])
        self.assertEqual(self.settings.store.db.get_wanted_note(paper.id), 'Again')
        self.assertEqual(self.tag_names(paper), ['benchmarks', 'imp'])
        self.assertEqual(len(self.settings.store.get_all_article()), 1)

    def test_links_keep_the_order_given(self):
        urls = ('https://m.example/1', 'https://z.example/2', 'https://a.example/3')
        paper = self.want(urls=urls)
        self.assertEqual(xwanted.links(paper), list(urls) + ['https://doi.org/' + PROXY_DOI])

    def test_only_this_paper_is_imported_and_no_placeholder_is_left_behind(self):
        made = []
        real_make = xplaceholder.make
        with mock.patch.object(xplaceholder, 'make', side_effect=lambda a: made.append(real_make(a)) or made[-1]), \
                mock.patch.object(cmd, 'import_article', wraps=cmd.import_article) as imported:
            self.want()
        self.assertEqual(imported.call_args.kwargs, {'import_published': False})
        self.assertTrue(made and not os.path.exists(made[0]))

    def test_a_placeholder_imported_again_keeps_the_links(self):
        paper = self.want()
        import xlibris.registry as registry
        record = registry.get_article_from_doi(PROXY_DOI)
        pdf = xplaceholder.make(record)
        self.addCleanup(lambda: os.path.exists(pdf) and os.remove(pdf))
        # Not the same file as the one stored, which would only be tagged
        with open(pdf, 'ab') as f:
            f.write(b'% made again\n')
        cmd.import_article(record, pdf)
        self.assertIn('Stored as', self.output())
        self.assertEqual(self.settings.store.db.get_wanted_urls(paper.id), [FREE])

    def test_a_paper_held_is_only_tagged(self):
        cmd.import_file(self.copy(), PROXY_DOI)
        paper = self.want(tags=('later',))
        self.assertIn('is in the library already, with its PDF', self.output())
        self.assertEqual(self.tag_names(paper), ['later'])
        self.assertEqual(self.settings.store.db.get_wanted_urls(paper.id), [])
        self.assertEqual(xwanted.find(), [])

    def test_its_pdf_imported_drops_the_links(self):
        paper = self.want()
        cmd.import_file(self.copy(), PROXY_DOI)
        db = self.settings.store.db
        self.assertEqual((db.get_wanted_urls(paper.id), db.get_wanted_note(paper.id)), ([], None))
        self.assertEqual(xwanted.find(), [])

    def test_removing_it_drops_the_links(self):
        paper = self.want()
        self.settings.store.remove_article(self.entry(PROXY_DOI))
        self.assertEqual(self.settings.store.db.get_wanted_urls(paper.id), [])

    def test_details_that_cant_be_used(self):
        with self.assertRaisesRegex(xwanted.WantError, 'not a DOI'):
            self.want('nothing')
        with self.assertRaisesRegex(xwanted.WantError, 'starts with http'):
            self.want(urls=('hal.science/hal-01623155',))
        self.assertEqual(self.settings.store.get_all_article(), [])

    def test_command_line(self):
        code, out = self.run_script('want', doi=[PROXY_DOI, OTHER_DOI], urls=[FREE], note=None, tags=None)
        self.assertEqual((code, out), (2, 'xlibris want: --url is for a single DOI.\n'))
        code, out = self.run_script('want', doi=[PROXY_DOI, OTHER_DOI], urls=None, note='n', tags=None)
        self.assertEqual(code, 2)
        code, out = self.run_script('want', doi=['nothing'], urls=None, note=None, tags=None)
        self.assertEqual(code, 2)
        code, out = self.run_script('want', doi=[PROXY_DOI], urls=[FREE], note='why', tags=['imp'])
        self.assertEqual(code, 0, out)
        self.assertEqual(xwanted.links(self.entry(PROXY_DOI))[0], FREE)
        with mock.patch.object(xwanted, 'want', return_value=None):
            code, _ = self.run_script('want', doi=[PROXY_DOI], urls=None, note=None, tags=None)
        self.assertEqual(code, 1)


class FetchTests(WantTest):
    def fetch(self, answers, downloads, **kw):
        terminal = FakeTerminal(answers, downloads)
        out = io.StringIO()
        got, passed = xwanted.fetch(terminal=terminal, out=out, **kw)
        return terminal, got, passed, out.getvalue()

    def test_the_link_chosen_is_opened_and_its_pdf_imported(self):
        paper = self.want()
        download = self.copy()
        terminal, got, passed, out = self.fetch(['2'], [download])
        self.assertEqual(terminal.opened, ['https://doi.org/' + PROXY_DOI])
        self.assertIn('  1) %s\n  2) https://doi.org/%s\n' % (FREE, PROXY_DOI), out)
        self.assertIn('    The interplate domain\n', out)
        self.assertEqual((got, passed), ([paper.filename], []))
        self.assertFalse(xplaceholder.is_placeholder(self.entry(PROXY_DOI)))
        # The download is kept, without --move
        self.assertTrue(os.path.exists(download))

    def test_move_deletes_the_download(self):
        self.want()
        download = self.copy()
        self.fetch(['1'], [download], move=True)
        self.assertFalse(os.path.exists(download))

    def test_no_pdf_or_the_wrong_one_asks_again(self):
        import xlibris.pdf as xpdf
        paper = self.want()
        other = os.path.join(self.settings.download_dir, 'other.pdf')
        shutil.move(xpdf.simple_pdf(['Another paper altogether', 'by somebody else entirely'] * 20), other)
        terminal, got, passed, out = self.fetch(['x', '9', '1', '1', ''], [None, other])
        self.assertIn('Give a number from 1 to 2.', out)
        self.assertIn('other.pdf was not imported for it; choose a link again', out)
        self.assertEqual(terminal.opened, [FREE, FREE])
        self.assertEqual((got, passed), ([], [paper.filename]))
        self.assertTrue(xplaceholder.is_placeholder(self.entry(PROXY_DOI)))
        self.assertTrue(os.path.exists(other))

    def test_only_those_named_or_tagged_and_q_stops(self):
        self.want(tags=('imp',))
        self.want(OTHER_DOI, urls=(), note=None, tags=('later',))
        first, second = sorted(a.filename for a in xwanted.find())
        _, _, passed, out = self.fetch(['q'], [], tags=['later'])
        self.assertEqual(passed, [self.entry(OTHER_DOI).filename])
        self.assertIn('Still wanted: 1', out)
        _, _, passed, _ = self.fetch(['', 'q'], [])
        self.assertEqual(passed, [first, second])
        _, _, passed, _ = self.fetch([''], [], names=['doi:' + PROXY_DOI])
        self.assertEqual(passed, [self.entry(PROXY_DOI).filename])
        _, _, passed, out = self.fetch([], [], names=['nothing.pdf'])
        self.assertEqual(out, 'No wanted papers of those named or tagged.\n')


class MoveTests(WantTest):
    def import_args(self, source, **kw):
        args = dict(source=[source], method='guess', tags=None, doi=PROXY_DOI, manuscript_of=None,
                    pdf_title=None, doi_printed=False, no_doi=None, title=None, authors=None, year=None,
                    container=None, publisher=None, place=None, date=None, volume=None, issue=None,
                    pages=None, degree=None, ids=None, url=None, supplement_of=None, move=True)
        args.update(kw)
        return args

    def test_import_move_deletes_the_pdf_once_held(self):
        path = self.copy()
        code, out = self.run_script('import_document', **self.import_args(path))
        self.assertEqual(code, 0, out)
        self.assertFalse(os.path.exists(path))
        self.assertIn('Deleted %s' % path, out)
        # Held already: deleted too, as the library has it
        again = self.copy()
        shutil.copy(self.stored(self.entry(PROXY_DOI)), again)
        self.run_script('import_document', **self.import_args(again))
        self.assertFalse(os.path.exists(again))

    def test_kept_when_not_imported_or_without_move(self):
        path = self.copy()
        code, _ = self.run_script('import_document', **self.import_args(path, doi=OTHER_DOI))
        self.assertEqual(code, 1)
        self.assertTrue(os.path.exists(path))
        self.run_script('import_document', **self.import_args(path, move=False))
        self.assertTrue(os.path.exists(path))

    def test_an_import_without_a_doi_deletes_it_too(self):
        from .test_nodoi import KINDS
        import xlibris.pdf as xpdf
        lines, details = KINDS['report']
        path = os.path.join(self.settings.download_dir, 'report.pdf')
        shutil.move(xpdf.simple_pdf(lines), path)
        code, out = self.run_script('import_document', **self.import_args(path, doi=None, no_doi='report', **details))
        self.assertEqual(code, 0, out)
        self.assertFalse(os.path.exists(path))

    def test_never_the_librarys_own_file(self):
        cmd.import_file(self.copy(), PROXY_DOI)
        stored = self.stored(self.entry(PROXY_DOI))
        self.run_script('import_document', **self.import_args(stored))
        self.assertTrue(os.path.exists(stored))


class SchemaTests(WantTest):
    def test_to_7_drops_the_links(self):
        paper = self.want()
        db_file = self.settings.db_file
        self.assertTrue(xldb.downgrade(db_file, 7))
        self.assertEqual(xldb.schema_version(db_file), 7)
        db = xldb.XLibrisDB(db_file)
        self.assertEqual(db.get_wanted_urls(paper.id), [])
        self.assertEqual(xldb.schema_version(db_file), 8)

    def test_the_command_offers_7(self):
        from .test_agent_import import CommandLineTests as AgentCommandLine
        self.assertIn('{3,4,5,6,7}', AgentCommandLine.script_help(self, 'downgrade'))
