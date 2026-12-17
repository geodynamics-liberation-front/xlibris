"""How an agent uses xlibris: import with --doi and --tag, and agent-guidance"""
import argparse
import importlib.machinery
import importlib.util
import os
import re
import unittest
from unittest import mock

from . import fixtures
from .test_import import LibraryTest
from .test_pdf_metadata import needs_poppler, pdf
import xlibris.command as cmd
import xlibris.lookup as lookup
import xlibris.xlibris_store as xlstore

SCRIPT = os.path.join(os.path.dirname(fixtures.TEST_DIR), 'src', 'scripts', 'xlibris')
# Its first page shows this DOI's title
PROXY_PDF = 'article_doi_prefix.pdf'
PROXY_DOI = '10.1038/nature09828'
# A different paper
OTHER_DOI = '10.1038/nature09839'


def load_script():
    loader = importlib.machinery.SourceFileLoader('xlibris_script', SCRIPT)
    spec = importlib.util.spec_from_loader('xlibris_script', loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class AgentTest(LibraryTest):
    def setUp(self):
        super().setUp()
        saved = (cmd.import_tags, list(cmd.imported))
        cmd.imported.clear()

        def restore():
            cmd.import_tags = saved[0]
            cmd.imported[:] = saved[1]
        self.addCleanup(restore)
        # A --doi import must not need to ask anything
        self.settings.prompt_doi = True
        self.settings.prompt_pdf = True

    def dois(self):
        return [d for (d,) in self.query('SELECT doi FROM article')]

    def tags(self):
        # Manuscripts have no DOI, and sort first
        return sorted(self.query('SELECT a.doi, t.name FROM article a '
                                 'JOIN article_tag at ON at.article_id=a.id '
                                 'JOIN tag t ON t.id=at.tag_id'), key=lambda r: (r[0] or '', r[1]))

    def output(self):
        return cmd._interaction.out.getvalue()


class TitleInTextTests(unittest.TestCase):
    def test_exact_despite_case_breaks_and_hyphenation(self):
        page = 'Seismic tremors and magma wag-\nging during EXPLOSIVE volcanism\nNature 2011'
        self.assertTrue(lookup.title_in_text('Seismic tremors and magma wagging during explosive volcanism', page))

    def test_markup_and_accents(self):
        self.assertTrue(lookup.title_in_text('Plates on <i>Vénus</i>', 'Plates on Venus'))
        # Markup inside a word, as CrossRef gives chemical formulae
        self.assertTrue(lookup.title_in_text('<scp>MgSiO</scp><sub>3</sub> perovskite', 'MgSiO3 perovskite'))

    def test_most_words_is_enough(self):
        # One word of eight garbled in the PDF's text, so no exact match
        title = 'Seismic tremors and magma wagging during explosive volcanism'
        page = 'Seismic tremors and magma wagging during expl0sive volcanism'
        self.assertFalse(lookup._letters(title) in lookup._letters(page))
        self.assertTrue(lookup.title_in_text(title, page))
        # Two of eight is too many
        self.assertFalse(lookup.title_in_text(title, page.replace('magma', 'rnagma')))

    def test_another_paper(self):
        self.assertFalse(lookup.title_in_text('Seismic tremors and magma wagging during explosive volcanism',
                                              'Mantle convection with a brittle lithosphere'))

    def test_empty_title(self):
        self.assertFalse(lookup.title_in_text('', 'anything'))
        self.assertFalse(lookup.title_in_text(None, 'anything'))


@needs_poppler
class DoiAndTagTests(AgentTest):
    def test_the_given_doi_is_used_and_checked(self):
        cmd.import_file(pdf(PROXY_PDF), 'doi:' + PROXY_DOI)
        self.assertEqual(self.dois(), [PROXY_DOI])

    def test_a_doi_whose_title_is_not_on_the_pdf_is_refused(self):
        cmd.import_file(pdf(PROXY_PDF), OTHER_DOI)
        self.assertEqual(self.dois(), [])
        self.assertEqual(cmd.imported, [])
        self.assertIn('does not show the title CrossRef has for doi:%s' % OTHER_DOI, self.output())

    def test_a_doi_crossref_does_not_know_is_refused(self):
        cmd.import_file(pdf(PROXY_PDF), '10.9999/not-a-record')
        self.assertEqual(self.dois(), [])
        self.assertIn('No record of DOI 10.9999/not-a-record', self.output())

    def test_a_given_doi_must_look_like_one(self):
        cmd.import_file(pdf(PROXY_PDF), 'nonsense')
        self.assertEqual(self.dois(), [])
        self.assertIn("'nonsense' is not a DOI", self.output())

    def test_no_questions_are_asked(self):
        with mock.patch.object(cmd._interaction, 'read', side_effect=AssertionError('asked')):
            cmd.import_file(pdf(PROXY_PDF), PROXY_DOI)
        self.assertEqual(self.dois(), [PROXY_DOI])

    def test_tags_are_given_on_import(self):
        cmd.import_tags = ('imp', 'cold-nose')
        cmd.import_file(pdf(PROXY_PDF), PROXY_DOI)
        self.assertEqual(self.tags(), [(PROXY_DOI, 'cold-nose'), (PROXY_DOI, 'imp')])

    def test_reimporting_adds_tags(self):
        cmd.import_tags = ('imp',)
        cmd.import_file(pdf(PROXY_PDF), PROXY_DOI)
        cmd.import_tags = ('imp', 'damage')
        cmd.import_file(pdf(PROXY_PDF), PROXY_DOI)
        self.assertEqual(self.dois(), [PROXY_DOI])
        self.assertEqual(self.tags(), [(PROXY_DOI, 'damage'), (PROXY_DOI, 'imp')])

    def test_the_stored_file_is_reported(self):
        cmd.import_file(pdf(PROXY_PDF), PROXY_DOI)
        self.assertEqual(len(cmd.imported), 1)
        stored = os.path.join(self.settings.doc_dir, cmd.imported[0])
        self.assertTrue(os.path.exists(stored))
        self.assertIn('Stored as %s' % stored, self.output())


@needs_poppler
class CommandLineTests(AgentTest):
    def setUp(self):
        super().setUp()
        self.script = load_script()

    def run_import(self, sources, tags=None, doi=None):
        args = argparse.Namespace(source=sources, method='guess', tags=tags, doi=doi)
        try:
            self.script.import_document(args)
        except SystemExit as e:
            return e.code
        return 0

    def test_imported_with_tags_exits_0(self):
        self.assertEqual(self.run_import([pdf(PROXY_PDF)], tags=['imp', 'yin-yang'], doi=PROXY_DOI), 0)
        self.assertEqual(self.tags(), [(PROXY_DOI, 'imp'), (PROXY_DOI, 'yin-yang')])

    def test_a_refused_doi_exits_1(self):
        self.assertEqual(self.run_import([pdf(PROXY_PDF)], tags=['imp'], doi=OTHER_DOI), 1)
        self.assertEqual(self.tags(), [])

    def test_doi_needs_exactly_one_file(self):
        self.assertEqual(self.run_import([pdf(PROXY_PDF), pdf('article_metadata_doi.pdf')], doi=PROXY_DOI), 2)
        self.assertEqual(self.run_import([PROXY_DOI], doi=PROXY_DOI), 2)
        self.assertEqual(self.dois(), [])

    def test_the_parser_has_the_options(self):
        parser_help = self.script_help('import')
        for option in ('--tag', '--doi'):
            self.assertIn(option, parser_help)
        self.assertNotIn('--yes', parser_help)

    def script_help(self, command):
        import subprocess
        import sys
        env = dict(os.environ, PYTHONPATH=os.path.join(os.path.dirname(fixtures.TEST_DIR), 'src'))
        return subprocess.run([sys.executable, SCRIPT, command, '--help'], capture_output=True,
                              text=True, env=env).stdout


class GuidanceTests(AgentTest):
    def guidance(self):
        return cmd.agent_guidance()

    def test_lists_the_existing_tags_with_counts(self):
        store = self.settings.store
        store.store_tag(xlstore.Tag('empty-one'))
        cmd.import_tags = ('imp',)
        with mock.patch.object(cmd, 'get_article', return_value=fixtures.parse_fixture(PROXY_DOI)):
            cmd.import_file(pdf(PROXY_PDF))
        text = self.guidance()
        self.assertIn('- imp (1)', text)
        self.assertIn('- empty-one (0)', text)

    def test_says_when_there_are_no_tags(self):
        self.assertIn('- none yet', self.guidance())

    def test_names_the_library(self):
        import xlibris
        text = self.guidance()
        self.assertIn('xlibris %s' % xlibris.__version__, text)
        self.assertIn(self.settings.xlibris_dir, text)

    def test_a_stale_mount_record_is_not_reported_as_mounted(self):
        with mock.patch.object(cmd, 'mounted_at', return_value=self.settings.xlibris_dir):
            self.assertIn('Not mounted', self.guidance())

    def test_not_mounted_with_the_service(self):
        import xlibris.service as xlservice
        with mock.patch.object(cmd, 'mounted_at', return_value=None), \
                mock.patch.object(xlservice, 'installed', return_value=True):
            text = self.guidance()
        self.assertIn('The xlibris service mounts it, so tell the operator', text)
        self.assertNotIn('xlibris mount', text)

    def test_not_mounted_without_the_service(self):
        import xlibris.service as xlservice
        with mock.patch.object(cmd, 'mounted_at', return_value=None), \
                mock.patch.object(xlservice, 'installed', return_value=False):
            text = self.guidance()
        self.assertIn('Not mounted.  Ask the operator to mount it.', text)
        self.assertNotIn('xlibris mount', text)

    def test_asks_for_approval_before_importing(self):
        text = self.guidance()
        self.assertIn('wait for their approval', text)
        self.assertIn('Import nothing until the operator approves', text)

    def test_names_only_commands_and_options_that_exist(self):
        # The guidance must not drift from the command line
        text = self.guidance()
        script = open(SCRIPT, encoding='utf-8').read()
        commands = set(re.findall(r"add_parser\('([a-z-]+)'", script))
        for used in set(re.findall(r'`xlibris ([a-z-]+)', text)):
            self.assertIn(used, commands)
        import_options = set(re.findall(r"add_argument\('(--[a-z-]+)'", script))
        for option in set(re.findall(r'xlibris import[^\n`]*', text)):
            for used in re.findall(r'--[a-z-]+', option):
                self.assertIn(used, import_options)
        self.assertNotIn('--yes', text)


if __name__ == '__main__':
    unittest.main()
