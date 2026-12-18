"""
xlibris ocr: a scan's stored PDF given a text layer by OCRmyPDF, which is
not run here: what it would write is made up.
"""
import argparse
import io
import os
import shutil
import subprocess
from unittest import mock

from .test_agent_import import load_script, PROXY_DOI
from .test_nodoi import NoDoiTest, KINDS
import xlibris.command as cmd
import xlibris.fulltext as ft
import xlibris.nodoi as nodoi
import xlibris.ocr as xocr
import xlibris.pdf as xpdf
import xlibris.search as xsearch

# A scan's text: only the line a publisher stamps on it
STAMP = ['Downloaded 2009']


def make(lines, path):
    tmp = xpdf.simple_pdf(lines)
    shutil.move(tmp, path)
    return path


class OcrTest(NoDoiTest):
    def setUp(self):
        super().setUp()
        which = mock.patch.object(xocr.shutil, 'which', lambda c: '/usr/bin/ocrmypdf')
        which.start()
        self.addCleanup(which.stop)
        self.calls = []

    def entry_with_text(self, kind):
        """An entry of a kind whose PDF has text enough not to be a scan"""
        lines, details = KINDS[kind]
        entry = nodoi.import_document(self.make_pdf(lines + ['the smoother damps the error'] * 20, kind + '.pdf'),
                                      kind, **details)
        self.assertIsNotNone(entry, self.errors())
        return entry

    def scanned_entry(self):
        """A chapter whose stored PDF is a scan, its text kept as none"""
        entry = self.import_kind('chapter')
        self.path = os.path.join(self.settings.doc_dir, entry.filename)
        make(STAMP, self.path)
        xsearch.text_store().update(entry.id, self.path)
        self.assertEqual(xsearch.text_store().document(entry.id)[1], ft.NO_TEXT)
        return entry

    def ocrmypdf(self, lines=None, pages=1, code=0):
        """A stand-in for ocrmypdf that writes a PDF of lines, so many pages"""
        def run(args, **kw):
            self.calls.append(args)
            if code == 0:
                parts = [make(lines or KINDS['chapter'][0] + ['iterative smoothing of the error'] * 30,
                              args[-1] + '.%d' % i) for i in range(pages)]
                if pages == 1:
                    os.rename(parts[0], args[-1])
                else:
                    subprocess.run(['pdfunite'] + parts + [args[-1]], check=True)
            return subprocess.CompletedProcess(args, code, '', 'ERROR - the PDF is encrypted\n' if code else '')
        return mock.patch.object(xocr, '_run', run)

    def run_script(self, name, **kw):
        out = io.StringIO()
        code = 0
        try:
            with mock.patch('sys.stdout', out), mock.patch('sys.stderr', out):
                getattr(load_script(), name)(argparse.Namespace(**kw))
        except SystemExit as e:
            code = e.code
        return code, out.getvalue()


class OcrTests(OcrTest):
    def test_a_scan_is_given_text_and_kept_for_search(self):
        entry = self.scanned_entry()
        mode = os.stat(self.path).st_mode
        with self.ocrmypdf():
            line = xocr.ocr_entry(entry)
        self.assertRegex(line, r'\d+ letters on 1 pages, \d+ before')
        [args] = self.calls
        self.assertEqual(args[:-2], ['ocrmypdf', '--redo-ocr', '--output-type', 'pdf', '--optimize', '0', '--quiet'])
        self.assertEqual(args[-2], self.path)
        self.assertNotEqual(os.path.dirname(args[-1]), self.settings.doc_dir)
        self.assertIn('Basic iterative methods', xpdf.first_pages_text(self.path))
        self.assertEqual(os.stat(self.path).st_mode, mode)
        self.assertEqual(xsearch.text_store().document(entry.id)[1], ft.TEXT)
        self.assertEqual([r.article_id for r in xsearch.text_store().keyword_search(ft.keyword_query('smoothing'))][:1],
                         [entry.id])
        # Nothing left beside it
        self.assertEqual([n for n in os.listdir(self.settings.doc_dir) if n.startswith('.ocr-')], [])

    def unchanged(self, entry, **ocr):
        with open(self.path, 'rb') as f:
            before = f.read()
        with self.ocrmypdf(**ocr):
            with self.assertRaises(xocr.OcrError) as e:
                xocr.ocr_entry(entry)
        with open(self.path, 'rb') as f:
            self.assertEqual(f.read(), before)
        return str(e.exception)

    def test_other_pages_leave_it_as_it_was(self):
        self.assertIn('gave 2 pages for 1', self.unchanged(self.scanned_entry(), pages=2))

    def test_no_more_text_leaves_it_as_it_was(self):
        self.assertIn('found no more text', self.unchanged(self.scanned_entry(), lines=STAMP))

    def test_a_failure_is_said(self):
        self.assertIn('ocrmypdf failed (2): ERROR - the PDF is encrypted', self.unchanged(self.scanned_entry(), code=2))

    def test_a_pdf_with_text_only_with_force(self):
        entry = self.entry_with_text('chapter')
        self.path = os.path.join(self.settings.doc_dir, entry.filename)
        self.assertIn('has text already', self.unchanged(entry))
        self.assertEqual(self.calls, [])
        with self.ocrmypdf():
            xocr.ocr_entry(entry, force=True)
        self.assertEqual(len(self.calls), 1)

    def test_a_placeholder_is_not_a_scan(self):
        entry = self.scanned_entry()
        with mock.patch.object(xocr.xplaceholder, 'is_placeholder', lambda a: True):
            self.assertIn('is a placeholder', self.unchanged(entry))
        self.assertEqual(self.calls, [])

    def test_without_ocrmypdf(self):
        entry = self.scanned_entry()
        other = self.entry_with_text('lecture-notes')
        with mock.patch.object(xocr.shutil, 'which', lambda c: None):
            out = io.StringIO()
            self.assertEqual(xocr.run_ocr([entry, other], out), 2)
        # Said once, before any file
        self.assertEqual(out.getvalue().count('OCRmyPDF is not installed'), 1)
        self.assertTrue(out.getvalue().startswith('OCRmyPDF is not installed'))
        self.assertIn('apt install ocrmypdf', out.getvalue())
        self.assertIn('brew install ocrmypdf', out.getvalue())


class CommandTests(OcrTest):
    def test_scans_ocr_does_each_scan(self):
        entry = self.scanned_entry()
        self.entry_with_text('lecture-notes')
        xsearch.extract(out=io.StringIO())
        with self.ocrmypdf():
            code, out = self.run_script('scans', ocr=True)
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.calls), 1)
        self.assertIn('[1/1] %s' % entry.filename, out)
        code, out = self.run_script('scans', ocr=True)
        self.assertEqual((code, out), (0, 'No scans: every paper has text.\n'))

    def test_ocr_by_name(self):
        entry = self.scanned_entry()
        with self.ocrmypdf(lines=STAMP):
            code, out = self.run_script('ocr', source=[self.path], force=False)
        self.assertEqual(code, 1)
        self.assertIn('Not done: ocrmypdf found no more text', out)
        code, out = self.run_script('ocr', source=['nowhere.pdf'], force=False)
        self.assertEqual(code, 1)
        self.assertIn("No paper in the library matches 'nowhere.pdf'", out)
        with self.ocrmypdf():
            code, out = self.run_script('ocr', source=[entry.filename], force=False)
        self.assertEqual(code, 0, out)


class RefusalTests(OcrTest):
    def scan(self):
        return make(STAMP, os.path.join(self.settings.download_dir, 'scan.pdf'))

    def test_a_scan_refused_without_a_doi_says_so(self):
        lines, details = KINDS['chapter']
        self.assertIsNone(nodoi.import_document(self.scan(), 'chapter', **details))
        self.assertIn('has no text: it is a scan.  Give it a text layer first, with ocrmypdf --redo-ocr',
                      self.errors())

    def test_a_scan_refused_with_a_doi_says_so(self):
        cmd.import_file(self.scan(), PROXY_DOI)
        self.assertIn('it is a scan', self.errors())

    def test_a_scan_with_no_doi_found_says_so(self):
        with mock.patch.object(cmd._interaction, 'read', return_value=''):
            cmd.import_file(self.scan())
        self.assertIn('it is a scan', self.errors())

    def test_a_pdf_with_text_gets_no_note(self):
        self.assertEqual(xocr.scan_note(self.make_pdf(KINDS['chapter'][0] + ['more words'] * 40)), '')

    def test_the_note_says_how_to_install_it_when_missing(self):
        with mock.patch.object(xocr.shutil, 'which', lambda c: None):
            self.assertIn('OCRmyPDF is not installed', xocr.scan_note(self.scan()))
