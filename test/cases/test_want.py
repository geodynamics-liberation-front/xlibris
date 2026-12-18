"""The list of papers to download: xlibris want, wanted and fetch, and --move"""
import argparse
import io
import os
import select
import shutil
import unittest
from unittest import mock

from .test_agent_import import load_script, OTHER_DOI, PROXY_DOI
from .test_duplicates import DuplicateTest
import xlibris.command as cmd
import xlibris.placeholder as xplaceholder
import xlibris.wanted as xwanted
import xlibris.xlibris_db as xldb
import xlibris.xlibris_store as xlstore

FREE = 'https://hal.science/hal-01623155'


class FakeTerminal(object):
    """Answers fetch's questions in turn; a browser that downloads what it is given"""
    def __init__(self, answers, downloads):
        self.answers = list(answers)
        self.downloads = list(downloads)
        self.opened = []

    def read_key(self, prompt=''):
        return self.answers.pop(0) or 'enter'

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

    def test_more_than_nine_links_are_shown_nine_at_a_time(self):
        urls = tuple('https://example.org/%d' % i for i in range(1, 12))
        self.want(urls=urls)
        download = self.copy()
        terminal, got, passed, out = self.fetch(['down', '3', 'up', 'down', '1'], [None, download])
        # 12 links: 1-9, then 10-12; the third of those is the doi.org link
        self.assertIn('  9) https://example.org/9\n  links 1-9 of 12: Up and Down arrows show the others\n', out)
        self.assertIn('  1) https://example.org/10\n  2) https://example.org/11\n  3) https://doi.org/%s\n'
                      '  links 10-12 of 12' % PROXY_DOI, out)
        self.assertNotIn('  10) ', out)
        self.assertEqual(terminal.opened, ['https://doi.org/' + PROXY_DOI, 'https://example.org/10'])
        self.assertEqual(len(got), 1)

    def test_up_from_the_first_page_is_the_last(self):
        self.want(urls=tuple('https://example.org/%d' % i for i in range(1, 12)))
        terminal, _, _, out = self.fetch(['up', '3', ''], [None])
        self.assertEqual(terminal.opened, ['https://doi.org/' + PROXY_DOI])
        self.assertIn('Press a number from 1 to 3.', self.fetch(['down', '4', ''], [])[3])

    def test_one_page_has_no_pages(self):
        self.want()
        terminal, _, _, out = self.fetch(['down', ''], [])
        self.assertNotIn('links 1-', out)
        self.assertEqual(out.count('  1) %s' % FREE), 2)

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
        terminal, got, passed, out = self.fetch(['z', '9', '1', '1', ''], [None, other])
        self.assertIn('Press a number from 1 to 2.', out)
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
        self.assertEqual(xldb.schema_version(db_file), xldb.SCHEMA_VERSION)

    def test_the_command_offers_7_and_8(self):
        from .test_agent_import import CommandLineTests as AgentCommandLine
        self.assertIn('{3,4,5,6,7,8}', AgentCommandLine.script_help(self, 'downgrade'))

    def test_to_8_puts_them_back_on_the_list(self):
        paper = self.want()
        xwanted.unwant([paper.filename])
        db_file = self.settings.db_file
        self.assertTrue(xldb.downgrade(db_file, 8))
        self.assertEqual(xldb.schema_version(db_file), 8)
        self.assertEqual(xldb.XLibrisDB(db_file).get_wanted_urls(paper.id), [FREE])
        self.assertFalse(xldb.XLibrisDB(db_file).is_not_wanted(paper.id))


class ExportTests(WantTest):
    def export(self, fmt, tags=()):
        out = io.StringIO()
        n = xwanted.export(out, fmt, tags)
        return n, out.getvalue()

    def test_markdown_checklist(self):
        paper = self.want()
        self.want(OTHER_DOI, urls=(), note=None, tags=('later',))
        n, text = self.export('markdown', ['imp'])
        self.assertEqual(n, 1)
        cite = xwanted.citation(paper)
        self.assertTrue(text.startswith('# Papers to download (1), tagged imp\n\n- [ ] %s\n' % xwanted._md(cite)), text)
        self.assertIn('  The interplate domain\n  Tags: `imp`\n  - <%s>\n  - <https://doi.org/%s>\n'
                      % (FREE, PROXY_DOI), text)
        n, text = self.export('markdown')
        self.assertEqual((n, text.count('- [ ] ')), (2, 2))

    def test_plain_text(self):
        paper = self.want()
        n, text = self.export('text')
        self.assertEqual(text, 'Papers to download (1)\n\n1. %s\n   The interplate domain\n   Tags: imp\n'
                               '   %s\n   https://doi.org/%s\n\n' % (xwanted.citation(paper), FREE, PROXY_DOI))

    def test_citation(self):
        paper = self.want()
        cite = xwanted.citation(paper)
        self.assertTrue(cite.startswith('Jellinek & Bercovici (2011), Seismic tremors and magma wagging'), cite)
        self.assertTrue(cite.endswith('explosive volcanism, Nature 470, 522-525'), cite)
        paper.authors[:] = [xlstore.Author('A', s) for s in ('One', 'Two', 'Three', 'Four')]
        self.assertTrue(xwanted.citation(paper).startswith('One et al. (2011)'))
        paper.authors[:] = [xlstore.Author('A', s) for s in ('One', 'Two', 'Three')]
        self.assertTrue(xwanted.citation(paper).startswith('One, Two & Three (2011)'))

    def test_markdown_shows_text_as_it_is(self):
        self.want(note='For SolCx_1 *and* [SolKz]')
        with mock.patch.object(xwanted, 'citation', return_value='Smith (2001), H_2O in *olivine*'):
            _, text = self.export('markdown')
        self.assertIn('- [ ] Smith (2001), H\\_2O in \\*olivine\\*\n  For SolCx\\_1 \\*and\\* \\[SolKz\\]\n', text)
        self.assertEqual(xwanted._md('a_b *c* [d] e|f <g>'), 'a\\_b \\*c\\* \\[d\\] e\\|f \\<g\\>')

    def test_held_version_is_named(self):
        cmd.import_manuscript(self.copy(), PROXY_DOI)
        n, text = self.export('text')
        self.assertIn("(the library holds its author's manuscript)", text)
        n, text = self.export('markdown')
        self.assertIn("(the library holds its author's manuscript)", text)

    def test_command_line(self):
        args = dict(open_access=False, json=False, format='markdown', tags=['imp'])
        self.want()
        code, out = self.run_script('wanted', **args)
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith('# Papers to download (1), tagged imp'))
        self.assertEqual(self.run_script('wanted', **dict(args, json=True))[0], 2)
        self.assertEqual(self.run_script('wanted', **dict(args, format=None))[0], 2)


class UnwantTests(WantTest):
    def test_taken_off_kept_and_put_back(self):
        paper = self.want()
        self.assertEqual(xwanted.unwant([paper.filename]), 1)
        self.assertEqual(xwanted.find(), [])
        self.assertEqual([a.id for a in xwanted.find(taken_off=True)], [paper.id])
        # The entry and its placeholder are kept, with its links
        self.assertTrue(xplaceholder.is_placeholder(self.entry(PROXY_DOI)))
        self.assertEqual(self.settings.store.db.get_wanted_urls(paper.id), [FREE])
        out = io.StringIO()
        xwanted.report(out)
        self.assertEqual(out.getvalue(), 'No papers to download.  1 more taken off the list '
                                         '(xlibris want DOI puts one back).\n')
        self.assertEqual(self.export('markdown')[0], 0)
        # Again, by DOI: off already
        self.assertEqual(xwanted.unwant(['doi:' + PROXY_DOI]), 0)
        self.assertIn('is off the list already', self.output())
        self.want(urls=())
        self.assertEqual([a.id for a in xwanted.find()], [paper.id])

    def export(self, fmt):
        out = io.StringIO()
        return xwanted.export(out, fmt), out.getvalue()

    def test_the_count_follows_the_list(self):
        self.want()
        self.want(OTHER_DOI, urls=(), note=None)
        xwanted.unwant([OTHER_DOI])
        out = io.StringIO()
        self.assertEqual(xwanted.report(out), 1)
        self.assertTrue(out.getvalue().endswith('1 more taken off the list (xlibris want DOI puts one back).\n'))

    def test_only_papers_on_the_list(self):
        cmd.import_file(self.copy(), PROXY_DOI)
        self.assertEqual(xwanted.unwant([PROXY_DOI, 'nothing.pdf']), 0)
        self.assertIn('is held with its PDF, so it is not on the list', cmd._interaction.err.getvalue())
        self.assertIn("No paper in the library matches 'nothing.pdf'", cmd._interaction.err.getvalue())

    def test_importing_its_pdf_or_removing_it_drops_the_mark(self):
        paper = self.want()
        xwanted.unwant([paper.filename])
        cmd.import_file(self.copy(), PROXY_DOI)
        self.assertFalse(self.settings.store.db.is_not_wanted(paper.id))
        other = self.want(OTHER_DOI, urls=(), note=None)
        xwanted.unwant([other.filename])
        self.settings.store.remove_article(self.entry(OTHER_DOI))
        self.assertFalse(self.settings.store.db.is_not_wanted(other.id))

    def test_x_in_fetch(self):
        paper = self.want()
        terminal = FakeTerminal(['x'], [])
        out = io.StringIO()
        got, passed = xwanted.fetch(terminal=terminal, out=out)
        self.assertEqual((got, passed, terminal.opened), ([], [], []))
        self.assertIn('is off the list; its entry and placeholder are kept', out.getvalue())
        self.assertTrue(self.settings.store.db.is_not_wanted(paper.id))

    def changed_meanwhile(self, change, answers):
        """fetch, while the second paper on the list is changed by change(paper) as the first is shown"""
        self.want()
        self.want(OTHER_DOI, urls=(), note=None)
        first, second = xwanted.find()

        class Changer(FakeTerminal):
            def read_key(inner, prompt=''):
                if not inner.answers:
                    raise AssertionError('asked again')
                if len(inner.answers) == len(answers):
                    change(second)
                return inner.answers.pop(0) or 'enter'
        out = io.StringIO()
        got, passed = xwanted.fetch(terminal=Changer(answers, []), out=out)
        return first, second, passed, out.getvalue()

    def test_fetch_passes_over_a_paper_taken_off_meanwhile(self):
        first, second, passed, out = self.changed_meanwhile(
            lambda p: self.settings.store.db.set_not_wanted(p.id, 'now'), [''])
        self.assertEqual(passed, [first.filename])
        self.assertIn('[2/2] %s is no longer on the list.' % second.filename, out)

    def test_fetch_passes_over_a_paper_imported_meanwhile(self):
        first, second, passed, out = self.changed_meanwhile(
            lambda p: cmd.import_file(self.copy(), p.doi), [''])
        self.assertIn('[2/2] %s is no longer on the list.' % second.filename, out)

    def test_q_counts_only_those_still_wanted(self):
        first, second, passed, out = self.changed_meanwhile(
            lambda p: self.settings.store.db.set_not_wanted(p.id, 'now'), ['q'])
        self.assertEqual(passed, [first.filename])

    def test_marked_twice_is_one_mark(self):
        paper = self.want()
        db = self.settings.store.db
        db.set_not_wanted(paper.id, 'first')
        db.set_not_wanted(paper.id, 'second')
        self.assertEqual(db._select('SELECT marked_at FROM not_wanted', ['marked_at'], ()), [{'marked_at': 'first'}])

    def test_command_line(self):
        paper = self.want()
        code, out = self.run_script('unwant', source=[paper.filename])
        self.assertEqual(code, 0)
        self.assertTrue(self.settings.store.db.is_not_wanted(paper.id))


class ReadKeyTests(unittest.TestCase):
    """One key, read from a terminal without Enter"""
    def read_key(self, fd):
        """read_key(fd), failing rather than waiting for ever when the key is lost"""
        import threading
        import xlibris.interaction as xinteraction
        found = []
        reader = threading.Thread(target=lambda: found.append(xinteraction.read_key(fd)), daemon=True)
        reader.start()
        reader.join(2)
        if not found:
            self.fail('no key read')
        return found[0]

    def keys(self, typed):
        import tty
        main, side = os.openpty()
        self.addCleanup(os.close, main)
        self.addCleanup(os.close, side)
        # Keys typed ahead reach a reader only in single-key mode
        tty.setcbreak(side)
        os.write(main, typed)
        found = []
        while select.select([side], [], [], 0.1)[0]:
            found.append(self.read_key(side))
        return found

    def test_a_key_typed_ahead_is_kept(self):
        main, side = os.openpty()
        self.addCleanup(os.close, main)
        self.addCleanup(os.close, side)
        import tty
        tty.setcbreak(side)
        os.write(main, b'5')
        self.assertEqual(self.read_key(side), '5')

    def test_keys(self):
        self.assertEqual(self.keys(b'3'), ['3'])
        self.assertEqual(self.keys(b'\n'), ['enter'])
        self.assertEqual(self.keys(b'X'), ['x'])
        self.assertEqual(self.keys(b'\x1b[A'), ['up'])
        self.assertEqual(self.keys(b'\x1bOB'), ['down'])
        self.assertEqual(self.keys(b'\x1b'), ['escape'])
        self.assertEqual(self.keys(b'2\x1b[B'), ['2', 'down'])

    def test_the_terminal_is_left_as_it_was(self):
        import termios
        main, side = os.openpty()
        self.addCleanup(os.close, main)
        self.addCleanup(os.close, side)
        import threading
        before = termios.tcgetattr(side)
        # Typed once the key is being waited for
        threading.Timer(0.2, os.write, (main, b'1')).start()
        self.assertEqual(self.read_key(side), '1')
        self.assertEqual(termios.tcgetattr(side), before)

    def test_a_line_when_not_a_terminal(self):
        import xlibris.interaction as xinteraction
        terminal = xinteraction.TerminalInteraction(out=io.StringIO(), err=io.StringIO())
        for line, key in (('', 'enter'), ('  3 ', '3'), ('Down', 'down')):
            with mock.patch('sys.stdin', io.StringIO(line + '\n')), mock.patch('builtins.input', return_value=line):
                self.assertEqual(terminal.read_key('? '), key)
