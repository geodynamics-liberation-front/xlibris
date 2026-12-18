"""Finding the paper a command is given: stored name, path, DOI or arXiv identifier; and xlibris show"""
import argparse
import io
import json
import os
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
        self.sql('UPDATE article SET doi=? WHERE id=?', (doi, article.id))

    def sql(self, statement, values=()):
        db = sqlite3.connect(self.settings.db_file)
        db.execute(statement, values)
        db.commit()
        db.close()

    def unowned(self):
        """Two versions filed under PROXY_DOI, and no entry whose own DOI it is: (preprint, manuscript)"""
        paper, manuscript = self.with_manuscript()
        self.sql("UPDATE article SET version_of=doi, doi=NULL, type='preprint' WHERE id=?", (paper.id,))
        return self.entry(filename=paper.filename), manuscript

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
        with mock.patch.object(cmd, 'mounted_at', lambda: '/mnt/xlibris'):
            for text in (paper.filename, self.stored(paper), '/mnt/xlibris/tag/imp/' + paper.filename,
                         '/mnt/xlibris/author/Jellinek, A. Mark/' + paper.filename):
                self.assertEqual(xpapers.resolve(text).id, paper.id, text)

    def test_a_stored_name_without_its_pdf(self):
        paper = self.paper()
        self.assertEqual(xpapers.resolve(paper.filename[:-4]).id, paper.id)
        with mock.patch.object(cmd, 'mounted_at', lambda: '/mnt/xlibris'):
            self.assertEqual(xpapers.resolve('/mnt/xlibris/all/' + paper.filename[:-4]).id, paper.id)

    def test_a_path_outside_the_library_is_not_taken_by_its_name(self):
        paper = self.paper()
        with mock.patch.object(cmd, 'mounted_at', lambda: '/mnt/xlibris'):
            for text in ('/nonexistent/dir/' + paper.filename, './' + paper.filename,
                         os.path.join(os.path.dirname(self.settings.xlibris_dir), 'elsewhere', paper.filename)):
                with self.assertRaises(xpapers.NotResolved) as found:
                    xpapers.resolve(text, ask=False)
                self.assertEqual(found.exception.kind, 'not_found')
                self.assertIn("is not in the library's folder or its mount", str(found.exception))
            # A folder beside the mount's isn't in it
            with self.assertRaises(xpapers.NotResolved):
                xpapers.resolve('/mnt/xlibris-old/' + paper.filename, ask=False)

    def test_a_relative_path_inside_the_mount(self):
        paper = self.paper()
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        os.chdir(self.settings.doc_dir)
        self.assertEqual(xpapers.resolve('./' + paper.filename).id, paper.id)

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

    def test_a_doi_names_the_entry_that_owns_it(self):
        paper, manuscript = self.with_manuscript()
        self.assertEqual(xpapers.resolve(PROXY_DOI, ask=False).id, paper.id)
        # Its stored name finds the manuscript
        self.assertEqual(xpapers.resolve(manuscript.filename, ask=False).id, manuscript.id)

    def test_a_preprint_with_its_own_doi(self):
        paper, manuscript = self.with_manuscript()
        self.sql("UPDATE article SET doi='10.31223/X51K5G', type='preprint' WHERE id=?", (manuscript.id,))
        self.assertEqual(xpapers.resolve(PROXY_DOI, ask=False).id, paper.id)
        self.assertEqual(xpapers.resolve('10.31223/x51k5g', ask=False).id, manuscript.id)
        self.assertEqual([a.id for a in xpapers.versions_left(PROXY_DOI, paper)], [manuscript.id])
        self.assertEqual(xpapers.versions_left('10.31223/X51K5G', self.entry(filename=manuscript.filename)), [])

    def test_versions_no_entry_owns_are_listed_without_a_terminal(self):
        preprint, manuscript = self.unowned()
        with self.assertRaises(xpapers.NotResolved) as found:
            xpapers.resolve(PROXY_DOI, ask=False)
        e = found.exception
        self.assertEqual((e.kind, e.status(), e.query), ('ambiguous', 3, PROXY_DOI))
        message = str(e)
        self.assertIn("'%s' finds 2 entries; give the stored name of the one meant:" % PROXY_DOI, message)
        self.assertIn("  %s  (author's manuscript of doi:%s)" % (manuscript.filename, PROXY_DOI), message)
        self.assertIn('  %s  (preprint of doi:%s)' % (preprint.filename, PROXY_DOI), message)

    def test_a_doi_two_entries_own_is_undecided(self):
        paper = self.paper()
        other = self.other()
        self.set_doi(other, PROXY_DOI.upper())
        with self.assertRaises(xpapers.NotResolved) as found:
            xpapers.resolve(PROXY_DOI, ask=False)
        self.assertEqual({a.id for a in found.exception.candidates}, {paper.id, other.id})

    def test_one_version_no_entry_owns_is_found(self):
        paper, manuscript = self.with_manuscript()
        cmd.remove([paper.filename])
        self.assertEqual(xpapers.resolve(PROXY_DOI, ask=False).id, manuscript.id)
        # Changed, it is said to be a version, not to be left alone
        err = io.StringIO()
        self.assertEqual(xpapers.resolve_all([PROXY_DOI], err=err, changing=True)[1], 0)
        self.assertEqual(err.getvalue(), "The paper doi:%s itself is not in the library; %s is its "
                         "author's manuscript.\n" % (PROXY_DOI, manuscript.filename))

    def test_at_a_terminal_the_user_chooses(self):
        preprint, manuscript = self.unowned()
        asked = Answers(['x', '3', '2'])
        chosen = xpapers.resolve(PROXY_DOI, interaction=asked, ask=True)
        self.assertIn('  1) %s' % preprint.filename, asked.said.getvalue())
        self.assertEqual(chosen.id, manuscript.id)
        self.assertEqual(asked.said.getvalue().count('Which?'), 3)
        with self.assertRaises(xpapers.NotResolved) as found:
            xpapers.resolve(PROXY_DOI, interaction=Answers(['']), ask=True)
        self.assertEqual(found.exception.status(), 3)

    def test_asks_only_at_a_terminal(self):
        self.unowned()
        with mock.patch('sys.stdin', io.StringIO('1\n')):
            with self.assertRaises(xpapers.NotResolved):
                xpapers.resolve(PROXY_DOI, interaction=Answers(['1']))
        tty = mock.Mock()
        tty.isatty.return_value = True
        with mock.patch('sys.stdin', tty):
            self.assertEqual(xpapers.resolve(PROXY_DOI, interaction=Answers(['1'])).version_of, PROXY_DOI)

    def test_resolve_all_keeps_order_once_each_and_says_why(self):
        paper = self.paper()
        other = self.other()
        err = io.StringIO()
        found, status = xpapers.resolve_all([OTHER_DOI, 'nope.pdf', paper.filename, 'doi:' + OTHER_DOI], err=err)
        self.assertEqual([a.id for a in found], [other.id, paper.id])
        self.assertEqual(status, 1)
        self.assertEqual(err.getvalue().count('No paper in the library matches'), 1)
        self.assertEqual(xpapers.resolve_all([PROXY_DOI])[1], 0)

    def test_the_status_is_1_if_any_is_missing_else_3(self):
        self.unowned()
        err = io.StringIO()
        self.assertEqual(xpapers.resolve_all([PROXY_DOI], err=err, ask=False)[1], 3)
        self.assertEqual(xpapers.resolve_all([PROXY_DOI, 'nope'], err=err, ask=False)[1], 1)
        self.assertEqual(xpapers.resolve_all(['nope', PROXY_DOI], err=err, ask=False)[1], 1)

    def test_a_change_by_doi_says_which_versions_it_left(self):
        paper, manuscript = self.with_manuscript()
        err = io.StringIO()
        found, status = xpapers.resolve_all([PROXY_DOI], err=err, changing=True)
        self.assertEqual(([a.id for a in found], status), ([paper.id], 0))
        self.assertEqual(err.getvalue(), 'Only %s; not the version filed under doi:%s: %s.\n'
                         % (paper.filename, PROXY_DOI, manuscript.filename))
        # Not when reading, nor when named by stored name
        err = io.StringIO()
        xpapers.resolve_all([PROXY_DOI], err=err)
        xpapers.resolve_all([paper.filename], err=err, changing=True)
        self.assertEqual(err.getvalue(), '')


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

    def test_several_entries_exit_3(self):
        self.unowned()
        for func, kw in (('bibtex', {'source': [PROXY_DOI], 'bibtexkey': '{article.doi}'}),
                         ('tag', {'source': PROXY_DOI, 'tag': ['imp']}),
                         ('show', {'source': [PROXY_DOI], 'json': False})):
            code, out, err = self.run_script(func, **kw)
            self.assertEqual(code, 3, func)
            self.assertIn('finds 2 entries', err)

    def test_a_change_by_doi_names_the_versions_it_left(self):
        paper, manuscript = self.with_manuscript()
        code, _, err = self.run_script('tag', source=PROXY_DOI, tag=['cold_nose'])
        self.assertEqual(code, 0, err)
        self.assertEqual(self.tag_names(paper), ['cold_nose'])
        self.assertEqual(self.tag_names(manuscript), [])
        self.assertIn('not the version filed under doi:%s: %s' % (PROXY_DOI, manuscript.filename), err)
        # Reading doesn't say so
        self.assertEqual(self.run_script('bibtex', source=[PROXY_DOI], bibtexkey='{article.doi}')[2], '')

    def test_bibtex_with_a_key_format_that_names_no_field(self):
        self.paper()
        for key in ('{author}{year}', '{article.nosuch}', '{article.title:04d}'):
            code, out, err = self.run_script('bibtex', source=[PROXY_DOI], bibtexkey=key)
            self.assertEqual((code, out), (2, ''), key)
            self.assertEqual(err.count('\n'), 1, err)
            self.assertIn("the key format %r" % key, err)
            self.assertIn("the default is '{article.authors[0].surname}", err)

    def test_a_key_detail_a_paper_lacks_falls_back(self):
        import types
        import xlibris.tex as xtex
        book = types.SimpleNamespace(issue=None, authors=[types.SimpleNamespace(surname='Gerya')], title='Numerical',
                                     get_earliest_publication=lambda: types.SimpleNamespace(year=2009))
        self.assertEqual(xtex.bibkey(book, '{article.issue.volume}{iter}'), 'gerya2009')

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

    def test_the_venue_is_labelled_by_kind(self):
        paper = self.paper()
        code, out, _ = self.run_script('show', source=[PROXY_DOI], json=False)
        self.assertIn('  Journal:     Nature, 470', out)
        code, out, _ = self.run_script('show', source=[PROXY_DOI], json=True)
        self.assertEqual(json.loads(out)[0]['venue'], 'Nature')
        self.assertNotIn('journal', json.loads(out)[0])
        self.sql("UPDATE article SET type='abstract' WHERE id=?", (paper.id,))
        self.assertIn('  Meeting:     Nature', self.run_script('show', source=[PROXY_DOI], json=False)[1])
        for kind, label in (('phd-thesis', 'University'), ('preprint', 'Server'), ('report', 'Institution'),
                            ('lecture-notes', 'Course'), ('book-chapter', 'Venue'), ('poster', 'Meeting')):
            self.assertEqual(xpapers.venue_label(kind), label)

    def test_no_tags_is_said(self):
        self.paper()
        self.assertIn('  Tags:        (none)', self.run_script('show', source=[PROXY_DOI], json=False)[1])

    def test_one_missing(self):
        paper = self.paper()
        code, out, err = self.run_script('show', source=[PROXY_DOI, 'nope'], json=False)
        self.assertEqual(code, 1)
        self.assertTrue(out.startswith(paper.filename))
        self.assertIn("No paper in the library matches 'nope'", err)

    def test_json_has_an_element_for_each_identifier_in_order(self):
        paper = self.paper()
        code, out, err = self.run_script('show', source=['nope', PROXY_DOI, '10.1000/x', PROXY_DOI], json=True)
        self.assertEqual(code, 1)
        self.assertEqual(err, '')
        found = json.loads(out)
        self.assertEqual([e['query'] for e in found], ['nope', PROXY_DOI, '10.1000/x', PROXY_DOI])
        self.assertEqual((found[0]['error'], found[0]['wanted']), ('not_found', False))
        self.assertNotIn('filename', found[0])
        self.assertIn("No paper in the library matches 'nope'", found[0]['message'])
        self.assertEqual((found[1]['filename'], found[3]['filename']), (paper.filename, paper.filename))
        self.assertNotIn('error', found[1])
        self.assertEqual(found[2]['error'], 'not_found')

    def test_json_of_several_entries(self):
        preprint, manuscript = self.unowned()
        code, out, _ = self.run_script('show', source=[PROXY_DOI], json=True)
        self.assertEqual(code, 3)
        [found] = json.loads(out)
        self.assertEqual((found['query'], found['error']), (PROXY_DOI, 'ambiguous'))
        self.assertEqual(sorted(found['candidates'], key=lambda c: c['type']),
                         [{'filename': manuscript.filename, 'type': 'manuscript', 'doi': PROXY_DOI, 'held': 'pdf'},
                          {'filename': preprint.filename, 'type': 'preprint', 'doi': PROXY_DOI,
                           'held': 'pdf'}])

    def test_a_doi_whose_paper_is_not_held_but_a_version_is(self):
        paper, manuscript = self.with_manuscript()
        cmd.remove([paper.filename])
        code, out, err = self.run_script('show', source=[PROXY_DOI], json=False)
        self.assertEqual(code, 4)
        self.assertTrue(out.startswith(manuscript.filename))
        self.assertEqual(err, "The paper doi:%s itself is not in the library; %s is its author's manuscript.\n"
                         % (PROXY_DOI, manuscript.filename))
        code, out, err = self.run_script('show', source=[PROXY_DOI], json=True)
        self.assertEqual((code, err), (4, ''))
        [found] = json.loads(out)
        self.assertEqual((found['match'], found['filename']), ('version', manuscript.filename))
        # By its stored name it is simply found
        code, out, _ = self.run_script('show', source=[manuscript.filename], json=True)
        self.assertEqual((code, json.loads(out)[0]['match']), (0, 'name'))
        # 1 and 3 come before 4
        self.assertEqual(self.run_script('show', source=[PROXY_DOI, 'nope'], json=True)[0], 1)

    def test_how_each_matched(self):
        paper = self.paper()
        self.sql("INSERT INTO identifier VALUES (?, 'report', 'SAND92-1382', 'SAND921382')", (paper.id,))
        code, out, _ = self.run_script('show', json=True,
                                       source=[PROXY_DOI, paper.filename, paper.filename[:-4], 'SAND92-1382'])
        self.assertEqual(code, 0)
        self.assertEqual([e['match'] for e in json.loads(out)], ['own', 'name', 'name', 'identifier'])

    def test_other_commands_say_so_and_go_on(self):
        paper, manuscript = self.with_manuscript()
        cmd.remove([paper.filename])
        code, out, err = self.run_script('bibtex', source=[PROXY_DOI], bibtexkey='{article.title}')
        self.assertEqual(code, 0)
        self.assertIn('@', out)
        self.assertIn('itself is not in the library', err)

    def test_a_doi_with_versions_shows_the_paper_and_its_versions(self):
        paper, manuscript = self.with_manuscript()
        code, out, err = self.run_script('show', source=[PROXY_DOI], json=False)
        self.assertEqual(code, 0, err)
        self.assertTrue(out.startswith(paper.filename + '\n'))
        self.assertIn('  Versions:    %s' % manuscript.filename, out)

    def test_the_command_line(self):
        from .test_agent_import import CommandLineTests
        text = CommandLineTests.script_help(self, 'show')
        self.assertIn('--json', text)
        self.assertIn('an arXiv identifier', text)
