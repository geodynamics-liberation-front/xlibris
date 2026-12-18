"""Finding the paper a command is given: stored name, path, DOI or arXiv identifier; and xlibris show"""
import argparse
import io
import json
import sqlite3
from unittest import mock

from .test_agent_import import load_script, PROXY_DOI, OTHER_DOI
from .test_duplicates import DuplicateTest
import xlibris.command as cmd
import xlibris.papers as xpapers
import xlibris.wanted as xwanted


class Answers(object):
    """An interaction that answers read() in turn and keeps what it was told"""
    def __init__(self, answers):
        self.answers = list(answers)
        self.said = io.StringIO()

    def write(self, s):
        self.said.write(s)

    def read(self, prompt=''):
        self.said.write(prompt)
        return self.answers.pop(0)


class PapersTest(DuplicateTest):
    def paper(self):
        cmd.import_file(self.copy(), PROXY_DOI)
        return self.entry(PROXY_DOI)

    def other(self):
        """Another paper, held as a placeholder"""
        return xwanted.want(OTHER_DOI, ())

    def with_manuscript(self):
        """The published paper, a placeholder, and its manuscript"""
        with mock.patch.object(cmd, 'open_access_pdf', lambda article: None):
            cmd.import_manuscript(self.copy(), PROXY_DOI)
        return self.entry(PROXY_DOI), self.manuscript()

    def set_doi(self, article, doi):
        db = sqlite3.connect(self.settings.db_file)
        db.execute('UPDATE article SET doi=? WHERE id=?', (doi, article.id))
        db.commit()
        db.close()

    def run_script(self, func, **kw):
        out, err = io.StringIO(), io.StringIO()
        code = 0
        try:
            with mock.patch('sys.stdout', out), mock.patch('sys.stderr', err):
                getattr(load_script(), func)(argparse.Namespace(**kw))
        except SystemExit as e:
            code = e.code
        return code, out.getvalue(), err.getvalue()


class IdentifierTests(PapersTest):
    def test_doi_forms(self):
        self.assertEqual(xpapers.doi_in('10.1038/ngeo2922'), '10.1038/ngeo2922')
        for text in ('doi:10.1038/ngeo2922', 'DOI: 10.1038/ngeo2922', 'https://doi.org/10.1038/ngeo2922',
                     'http://dx.doi.org/10.1038/ngeo2922', 'doi.org/10.1038/ngeo2922', '10.1038\\ngeo2922',
                     ' 10.1038/ngeo2922. ', 'https://doi.org/10.1038%2Fngeo2922'):
            self.assertEqual(xpapers.doi_in(text), '10.1038/ngeo2922', text)

    def test_arxiv_forms(self):
        for text in ('2101.00001', 'arXiv:2101.00001', 'arxiv:2101.00001v3', 'https://arxiv.org/abs/2101.00001v2',
                     'https://arxiv.org/pdf/2101.00001.pdf', 'arXiv: 2101.00001'):
            self.assertEqual(xpapers.doi_in(text), '10.48550/arXiv.2101.00001', text)
        self.assertEqual(xpapers.doi_in('hep-th/9901001'), '10.48550/arXiv.hep-th/9901001')
        self.assertEqual(xpapers.doi_in('arXiv:HEP-TH/9901001v2'), '10.48550/arXiv.hep-th/9901001')
        self.assertEqual(xpapers.doi_in('arXiv:math.ag/0501001'), '10.48550/arXiv.math.AG/0501001')

    def test_not_identifiers(self):
        for text in ('nature.pdf', 'Abers,etal-NatGeo-2017-10.1038\\ngeo2922.pdf', '', '2101', 'imp'):
            self.assertIsNone(xpapers.doi_in(text), text)


class ResolveTests(PapersTest):
    def test_by_stored_name_and_path(self):
        paper = self.paper()
        for text in (paper.filename, self.stored(paper), '/mnt/xlibris/tag/imp/' + paper.filename,
                     '/mnt/xlibris/author/Jellinek, A. Mark/' + paper.filename):
            self.assertEqual(xpapers.resolve(text).id, paper.id, text)

    def test_by_doi_in_any_form_and_case(self):
        paper = self.paper()
        for text in (PROXY_DOI, 'doi:' + PROXY_DOI, 'https://doi.org/' + PROXY_DOI, PROXY_DOI.upper(),
                     PROXY_DOI.replace('/', '\\')):
            self.assertEqual(xpapers.resolve(text).id, paper.id, text)

    def test_by_arxiv_identifier(self):
        paper = self.paper()
        self.set_doi(paper, '10.48550/arXiv.2101.00001')
        for text in ('2101.00001', 'arXiv:2101.00001v2', 'https://arxiv.org/abs/2101.00001'):
            self.assertEqual(xpapers.resolve(text).id, paper.id, text)

    def test_by_an_identifier_recorded_with_id(self):
        paper = self.paper()
        paper_id = paper.id
        db = sqlite3.connect(self.settings.db_file)
        db.execute("INSERT INTO identifier VALUES (?, 'report', 'SAND92-1382', 'SAND921382')", (paper_id,))
        db.commit()
        db.close()
        self.assertEqual(xpapers.resolve('SAND92-1382').id, paper_id)
        self.assertEqual(xpapers.resolve('sand 92 1382').id, paper_id)

    def test_nothing_found_says_what_was_typed_and_what_is_accepted(self):
        self.paper()
        with self.assertRaises(xpapers.NotResolved) as found:
            xpapers.resolve('10.1000/nothing', ask=False)
        message = str(found.exception)
        self.assertIn("No paper in the library matches '10.1000/nothing'", message)
        self.assertIn('a stored name, a path to the file', message)
        self.assertIn('arXiv', message)
        self.assertIn('not on the list of papers to download either: xlibris want 10.1000/nothing', message)
        with self.assertRaises(xpapers.NotResolved) as found:
            xpapers.resolve('nothing.pdf', ask=False)
        self.assertNotIn('xlibris want', str(found.exception))

    def test_a_paper_on_the_list_is_found(self):
        xwanted.want(OTHER_DOI, ())
        self.assertEqual(xpapers.resolve(OTHER_DOI).doi, OTHER_DOI)

    def test_a_doi_with_versions_lists_them_without_a_terminal(self):
        paper, manuscript = self.with_manuscript()
        with self.assertRaises(xpapers.NotResolved) as found:
            xpapers.resolve(PROXY_DOI, ask=False)
        message = str(found.exception)
        self.assertIn("'%s' finds 2 entries; give the stored name of the one meant:" % PROXY_DOI, message)
        self.assertIn('  %s  (placeholder (the PDF is not held))' % paper.filename, message)
        self.assertIn("  %s  (author's manuscript of doi:%s)" % (manuscript.filename, PROXY_DOI), message)
        # The paper first
        self.assertLess(message.index(paper.filename), message.index(manuscript.filename))
        # Its stored name finds one
        self.assertEqual(xpapers.resolve(manuscript.filename, ask=False).id, manuscript.id)

    def test_at_a_terminal_the_user_chooses(self):
        paper, manuscript = self.with_manuscript()
        asked = Answers(['x', '3', '2'])
        self.assertEqual(xpapers.resolve(PROXY_DOI, interaction=asked, ask=True).id, manuscript.id)
        self.assertIn('  1) %s' % paper.filename, asked.said.getvalue())
        self.assertEqual(asked.said.getvalue().count('Which?'), 3)
        with self.assertRaises(xpapers.NotResolved):
            xpapers.resolve(PROXY_DOI, interaction=Answers(['']), ask=True)

    def test_asks_only_at_a_terminal(self):
        self.with_manuscript()
        with mock.patch('sys.stdin', io.StringIO('1\n')):
            with self.assertRaises(xpapers.NotResolved):
                xpapers.resolve(PROXY_DOI, interaction=Answers(['1']))
        tty = mock.Mock()
        tty.isatty.return_value = True
        with mock.patch('sys.stdin', tty):
            self.assertEqual(xpapers.resolve(PROXY_DOI, interaction=Answers(['1'])).doi, PROXY_DOI)

    def test_resolve_all_keeps_order_once_each_and_says_why(self):
        paper = self.paper()
        other = self.other()
        err = io.StringIO()
        found, ok = xpapers.resolve_all([OTHER_DOI, 'nope.pdf', paper.filename, 'doi:' + OTHER_DOI], err=err)
        self.assertEqual([a.id for a in found], [other.id, paper.id])
        self.assertFalse(ok)
        self.assertEqual(err.getvalue().count('No paper in the library matches'), 1)
        self.assertEqual(xpapers.resolve_all([PROXY_DOI])[1], True)


class CommandTests(PapersTest):
    def test_bibtex_by_doi(self):
        self.paper()
        code, out, err = self.run_script('bibtex', source=['doi:' + PROXY_DOI], bibtexkey='{article.doi}')
        self.assertEqual(code, 0, err)
        self.assertIn('@article{', out)
        self.assertIn(PROXY_DOI, out)

    def test_bibtex_of_several_and_one_missing(self):
        self.paper()
        self.other()
        code, out, err = self.run_script('bibtex', source=[PROXY_DOI, '10.1000/none', OTHER_DOI], bibtexkey='{article.doi}')
        self.assertEqual(code, 1)
        self.assertEqual(out.count('@article{'), 2)
        self.assertIn("No paper in the library matches '10.1000/none'", err)

    def test_tag_and_untag_by_doi(self):
        paper = self.paper()
        code, _, err = self.run_script('tag', source='https://doi.org/' + PROXY_DOI, tag=['cold_nose'])
        self.assertEqual(code, 0, err)
        self.assertIn('cold_nose', self.tag_names(paper))
        code, _, err = self.run_script('untag', source=PROXY_DOI.upper(), tag=['cold_nose'])
        self.assertEqual(code, 0, err)
        self.assertNotIn('cold_nose', self.tag_names(paper))

    def test_tag_with_more_files(self):
        paper = self.paper()
        other = self.other()
        code, _, err = self.run_script('tag', source=PROXY_DOI, tag=[self.stored(other), 'imp'])
        self.assertEqual(code, 0, err)
        self.assertEqual((self.tag_names(paper), self.tag_names(other)), (['imp'], ['imp']))

    def test_tag_of_nothing_fails(self):
        code, _, err = self.run_script('tag', source=PROXY_DOI, tag=['imp'])
        self.assertEqual(code, 1)
        self.assertIn('No paper in the library matches', err)

    def test_edit_page_and_remove_by_doi(self):
        paper = self.paper()
        with mock.patch.object(cmd, 'edit', return_value=True) as edit:
            self.assertEqual(self.run_script('edit', source=PROXY_DOI, fields=['year=2011'])[0], 0)
        edit.assert_called_once_with(paper.filename, ['year=2011'])
        import xlibris.search as xsearch
        with mock.patch.object(xsearch, 'page_text', return_value=True) as page:
            self.assertEqual(self.run_script('page', source='doi:' + PROXY_DOI, pages=['1'])[0], 0)
        page.assert_called_once_with(paper.filename, ['1'])
        code, _, err = self.run_script('remove', source=[PROXY_DOI, 'gone.pdf'])
        self.assertEqual(code, 1)
        self.assertIsNone(self.entry(PROXY_DOI))

    def test_unwant_and_fetch_by_any_identifier(self):
        xwanted.want(OTHER_DOI, ())
        self.assertEqual(xwanted.unwant(['https://doi.org/' + OTHER_DOI], out=Answers([])), 1)
        xwanted.want(OTHER_DOI, ())
        entries = xwanted.find()
        self.assertEqual(len(xwanted._chosen(entries, ['doi:' + OTHER_DOI.upper()], ())), 1)
        self.assertEqual(xwanted._chosen(entries, [PROXY_DOI], ()), [])


class ShowTests(PapersTest):
    def test_a_paper(self):
        paper = self.paper()
        cmd.tag([paper.filename], ['imp', 'cold_nose'])
        code, out, err = self.run_script('show', source=[PROXY_DOI], json=False)
        self.assertEqual(code, 0, err)
        self.assertTrue(out.startswith(paper.filename + '\n'))
        for line in ('  Title:       %s' % paper.title, '  DOI:         %s' % PROXY_DOI,
                     '  Tags:        cold_nose, imp', '  Held:        the PDF', '  Type:        journal-article'):
            self.assertIn(line, out)
        self.assertIn('  Authors:     Jellinek, ', out)
        self.assertIn('  Year:        2011', out)

    def test_json(self):
        paper, manuscript = self.with_manuscript()
        code, out, err = self.run_script('show', source=[paper.filename, manuscript.filename], json=True)
        self.assertEqual(code, 0, err)
        found = json.loads(out)
        self.assertEqual([r['filename'] for r in found], [paper.filename, manuscript.filename])
        self.assertEqual(found[0]['held'], 'placeholder')
        self.assertIs(found[0]['wanted'], True)
        self.assertEqual(found[0]['versions'], [manuscript.filename])
        self.assertIn('https://doi.org/' + PROXY_DOI, found[0]['links'])
        self.assertEqual((found[1]['version_of'], found[1]['held'], found[1]['doi']), (PROXY_DOI, 'pdf', None))
        self.assertEqual(found[1]['type'], 'manuscript')
        self.assertTrue(found[0]['authors'] and found[0]['year'])

    def test_a_placeholder_on_the_list_or_taken_off(self):
        xwanted.want(OTHER_DOI, (), 'For the cold nose')
        code, out, _ = self.run_script('show', source=[OTHER_DOI], json=False)
        self.assertIn('  Held:        a placeholder: on the list of papers to download', out)
        self.assertIn('  Note:        For the cold nose', out)
        self.assertIn('  Link:        https://doi.org/' + OTHER_DOI, out)
        xwanted.unwant([OTHER_DOI], out=Answers([]))
        code, out, _ = self.run_script('show', source=[OTHER_DOI], json=False)
        self.assertIn('  Held:        a placeholder: taken off the list of papers to download', out)

    def test_no_tags_is_said(self):
        self.paper()
        self.assertIn('  Tags:        (none)', self.run_script('show', source=[PROXY_DOI], json=False)[1])

    def test_one_missing(self):
        paper = self.paper()
        code, out, err = self.run_script('show', source=[PROXY_DOI, 'nope'], json=True)
        self.assertEqual(code, 1)
        self.assertEqual([r['filename'] for r in json.loads(out)], [paper.filename])
        self.assertIn("No paper in the library matches 'nope'", err)

    def test_the_command_line(self):
        from .test_agent_import import CommandLineTests
        text = CommandLineTests.script_help(self, 'show')
        self.assertIn('--json', text)
        self.assertIn('an arXiv identifier', text)
