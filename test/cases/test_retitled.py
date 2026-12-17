"""
A preprint retitled after it was posted: its DOI's record has the new
title, while its PDF still prints the old one (EarthArXiv's 10.31223/X51K5G).
"""
import argparse

from .test_agent_import import AgentTest, load_script, pdf, PROXY_PDF, PROXY_DOI
import xlibris.command as cmd

CERPA = '10.31223/X51K5G'
CERPA_PDF = 'article_retitled_preprint.pdf'
CERPA_PUBLISHED = '10.1038/s41561-022-00924-3'
RECORD_TITLE = 'Sea-level stability over geologic time owing to limited deep subduction of hydrated mantle'
PDF_TITLE = 'Hydrated peridotites control the scarcity of water subduction to mid-upper mantle depths'


class RetitledPreprintTests(AgentTest):
    def articles(self):
        return self.query('SELECT doi, type FROM article ORDER BY id')

    def test_refused_without_the_printed_title(self):
        cmd.import_file(pdf(CERPA_PDF), CERPA)
        self.assertEqual(self.articles(), [])

    def test_the_message_says_what_to_do(self):
        cmd.import_file(pdf(CERPA_PDF), CERPA)
        out = self.output()
        self.assertIn("does not show the title CrossRef has", out)
        self.assertIn('give that title with --pdf-title', out)
        # As agent-guidance tells the agent to look for
        self.assertIn('may have been retitled', out)
        guidance = cmd.agent_guidance()
        self.assertIn('may have been retitled', guidance)
        self.assertIn('--pdf-title "TITLE AS PRINTED"', guidance)

    def test_no_hint_for_a_published_paper(self):
        # The guidance allows --pdf-title only when the message suggests it
        cmd.import_file(pdf(CERPA_PDF), PROXY_DOI)
        self.assertNotIn('--pdf-title', self.output())

    def test_imported_with_the_printed_title(self):
        cmd.import_tags = ('imp', 'dewatering')
        cmd.import_file(pdf(CERPA_PDF), CERPA, PDF_TITLE)
        [(doi, type, title, pdf_title, version_of)] = self.query(
            "SELECT doi, type, title, pdf_title, version_of FROM article WHERE type='preprint'")
        self.assertEqual((doi, type, title, pdf_title, version_of),
                         (CERPA, 'preprint', RECORD_TITLE, PDF_TITLE, CERPA_PUBLISHED))
        self.assertIn((CERPA, 'imp'), self.tags())
        # Both titles are shown, with the reason
        out = self.output()
        self.assertIn('Accepted a title that differs', out)
        self.assertIn(RECORD_TITLE, out)
        self.assertIn(PDF_TITLE, out)
        self.assertIn('Cerpa, Arcay, Padrón-Navarta', out)

    def test_the_printed_title_is_kept_where_it_can_be_found(self):
        import xlibris.edit as xedit
        import xlibris.tex as xtex
        cmd.import_file(pdf(CERPA_PDF), CERPA, PDF_TITLE)
        [(filename,)] = self.query("SELECT filename FROM article WHERE type='preprint'")
        self.assertIn('Titled {%s} on this copy' % PDF_TITLE, cmd.bibtex([filename], xtex.BIBTEX_KEY))
        article = self.settings.store.get_article_by_filename(filename)
        self.assertIn('pdf_title: %s' % PDF_TITLE, xedit.form(article))

    def test_a_printed_title_that_is_not_on_the_pdf_is_refused(self):
        for wrong in ('Water subduction into the transition zone of the mantle',
                      # Too short to tell papers apart
                      'Hydrated peridotites'):
            cmd.import_file(pdf(CERPA_PDF), CERPA, wrong)
            self.assertEqual(self.articles(), [], wrong)
        self.assertIn('is not on its first pages either', self.output())

    def test_authors_missing_from_the_pdf_are_refused(self):
        # The same preprint record against a PDF of another paper
        cmd.import_file(pdf(PROXY_PDF), CERPA, 'Seismic tremors and magma wagging during explosive volcanism')
        self.assertEqual(self.articles(), [])
        self.assertNotIn('Accepted', self.output())

    def test_a_different_paper_s_doi_is_still_refused(self):
        # A published paper's DOI, as one a PDF cites: --pdf-title does not
        # get it in, even with the PDF's real title
        cmd.import_file(pdf(CERPA_PDF), PROXY_DOI, PDF_TITLE)
        self.assertEqual(self.articles(), [])
        self.assertIn('--pdf-title is only for a preprint', self.output())

    def test_a_journal_article_with_its_authors_on_the_page_is_still_refused(self):
        # Only a preprint's record follows its retitling: a published paper
        # whose authors are on the page but whose title isn't is refused
        import xlibris.registry as registry
        from unittest import mock
        real = registry.get_article_from_doi

        def as_journal_article(doi):
            a = real(doi)
            if a is not None:
                a.type = 'journal-article'
            return a
        with mock.patch.object(registry, 'get_article_from_doi', as_journal_article):
            cmd.import_file(pdf(CERPA_PDF), CERPA, PDF_TITLE)
        self.assertEqual(self.articles(), [])

    def test_one_author_is_not_enough(self):
        import xlibris.lookup as lookup
        import xlibris.xlibris_store as xlstore
        article = xlstore.Article(CERPA, RECORD_TITLE, '', '', None, None, type='preprint')
        article.authors.append(xlstore.Author('Nestor', 'Cerpa'))
        text = 'Hydrated peridotites ... Nestor G. Cerpa'
        self.assertTrue(lookup.authors_in_text(article.authors, text))
        self.assertFalse(cmd.retitled_preprint(article, text))


class RetitledCommandLineTests(AgentTest):
    def setUp(self):
        super().setUp()
        self.script = load_script()

    def run_import(self, sources, doi=None, pdf_title=None):
        args = argparse.Namespace(source=sources, method='guess', tags=['imp'], doi=doi,
                                  manuscript_of=None, pdf_title=pdf_title)
        try:
            self.script.import_document(args)
        except SystemExit as e:
            return e.code
        return 0

    def test_exit_status(self):
        self.assertEqual(self.run_import([pdf(CERPA_PDF)], doi=CERPA), 1)
        self.assertEqual(self.run_import([pdf(CERPA_PDF)], doi=CERPA, pdf_title=PDF_TITLE), 0)

    def test_pdf_title_needs_doi(self):
        self.assertEqual(self.run_import([pdf(CERPA_PDF)], pdf_title=PDF_TITLE), 2)
        self.assertEqual(self.query('SELECT doi FROM article'), [])


class AuthorsInTextTests(AgentTest):
    def test_surnames_as_words(self):
        import xlibris.lookup as lookup
        import xlibris.xlibris_store as xlstore
        people = [xlstore.Author('José Alberto', 'Padrón-Navarta'), xlstore.Author('Diane', 'Arcay')]
        self.assertTrue(lookup.authors_in_text(people, 'Padron Navarta, J. A. and D. ARCAY'))
        # Every author, not most
        self.assertFalse(lookup.authors_in_text(people, 'Padron Navarta, J. A. and D. Smith'))
        # A surname inside another word is not the author
        self.assertFalse(lookup.authors_in_text([xlstore.Author('', 'Li')], 'Lithosphere and climate'))
        self.assertFalse(lookup.authors_in_text([], 'anything'))


CHAPTER = '10.1007/978-3-031-19502-0_8'
CHAPTER_PDF = 'chapter_doi_footer.pdf'


class DoiPrintedTests(AgentTest):
    """--doi-printed: a person decides the DOI on the first page is the PDF's own"""

    def articles(self):
        return self.query('SELECT doi FROM article')

    def test_refused_without_the_flag_with_a_hint(self):
        cmd.import_file(pdf(CHAPTER_PDF), CHAPTER)
        self.assertEqual(self.articles(), [])
        self.assertIn('import it again with --doi-printed', self.output())

    def test_imported_with_the_flag(self):
        cmd.import_tags = ('imp',)
        cmd.import_file(pdf(CHAPTER_PDF), CHAPTER, doi_printed=True)
        self.assertEqual(self.articles(), [(CHAPTER,)])
        out = self.output()
        self.assertIn("Accepted a PDF that doesn't show the record's title", out)
        self.assertIn('Reinforcement Learning', out)

    def test_the_doi_must_be_on_the_first_page(self):
        # Cited on page 2, where references are
        cmd.import_file(pdf('doi_on_page_two.pdf'), PROXY_DOI, doi_printed=True)
        self.assertEqual(self.articles(), [])
        self.assertIn('does not print doi:%s' % PROXY_DOI, self.output())

    def test_another_doi_than_the_one_printed(self):
        # The chapter's PDF given another paper's DOI
        cmd.import_file(pdf(CHAPTER_PDF), PROXY_DOI, doi_printed=True)
        self.assertEqual(self.articles(), [])

    def test_no_hint_when_the_doi_is_not_printed(self):
        cmd.import_file(pdf(CERPA_PDF), PROXY_DOI)
        self.assertNotIn('--doi-printed', self.output())

    def test_guidance_says_when(self):
        guidance = cmd.agent_guidance()
        self.assertIn('--doi-printed', guidance)
        self.assertIn('import it again with --doi-printed', guidance)

    def test_command_line(self):
        script = load_script()

        def run(**kw):
            args = argparse.Namespace(source=[pdf(CHAPTER_PDF)], method='guess', tags=None,
                                      manuscript_of=None, pdf_title=None, **kw)
            try:
                script.import_document(args)
            except SystemExit as e:
                return e.code
            return 0
        self.assertEqual(run(doi=None, doi_printed=True), 2)
        self.assertEqual(run(doi=CHAPTER, doi_printed=False), 1)
        self.assertEqual(run(doi=CHAPTER, doi_printed=True), 0)


class PublishedFallbackTests(AgentTest):
    """A published DOI no agency knows: OpenAlex is asked for the paper"""

    def test_openalex_gives_the_paper(self):
        from unittest import mock
        import xlibris.openalex as openalex
        cmd.import_tags = ('imp',)
        with mock.patch.object(openalex, 'published_doi', return_value=PROXY_DOI) as asked:
            # Cerpa's record names a published DOI that isn't captured
            cmd.import_file(pdf(CERPA_PDF), CERPA, PDF_TITLE)
        asked.assert_called()
        self.assertIn((PROXY_DOI, 'imp'), self.tags())

    def test_not_asked_when_the_named_paper_is_found(self):
        from unittest import mock
        import xlibris.openalex as openalex
        import xlibris.registry as registry
        real = registry.get_article_from_doi
        found = lambda doi: real(PROXY_DOI) if doi == CERPA_PUBLISHED else real(doi)
        with mock.patch.object(openalex, 'published_doi') as asked, \
                mock.patch.object(registry, 'get_article_from_doi', found):
            cmd.import_file(pdf(CERPA_PDF), CERPA, PDF_TITLE)
        asked.assert_not_called()
