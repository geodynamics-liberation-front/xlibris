"""
Text for scans: OCRmyPDF (https://ocrmypdf.readthedocs.io), with
Tesseract, adds a text layer under each page's image, so a scan can be
searched, its text selected in any viewer, and checked on import.

It is optional: xlibris only says how to install it when it is wanted.
It runs with --redo-ocr, which reads every page's image even where a page
already has some text, such as the line a publisher stamps on a download,
and leaves text that is there alone; with --output-type pdf and
--optimize 0, so the images are not touched and the PDF is not made a
PDF/A.  The stored PDF is replaced only when the result has the same
pages and more text.
"""
import os
import shutil
import subprocess
import tempfile

from . import fulltext as ft
from . import placeholder as xplaceholder
from . import settings

COMMAND = 'ocrmypdf'
OPTIONS = ['--redo-ocr', '--output-type', 'pdf', '--optimize', '0', '--quiet']
INSTALL = ('OCRmyPDF is not installed.  Install it with your system\'s packages (apt install ocrmypdf; '
           'brew install ocrmypdf on macOS), or with uv tool install ocrmypdf, which needs '
           'Tesseract and Ghostscript.')


# How ocrmypdf is run; tests replace it
_run = subprocess.run


class OcrError(Exception):
    pass


def available():
    return shutil.which(COMMAND) is not None


def letters(path):
    """The letters pdftotext finds in a PDF, and its pages"""
    status, pages = ft.extract(path)
    return sum(c.isalpha() for page in pages for c in page), len(pages), status


def is_scan(path):
    """Whether a PDF has too little text to be anything but a scan"""
    return letters(path)[2] == ft.NO_TEXT


def scan_note(path):
    """For a refusal: what to do when the PDF refused is a scan; '' otherwise"""
    if not os.path.exists(path) or not is_scan(path):
        return ''
    return ('  %s has no text: it is a scan.  Give it a text layer first, with '
            'ocrmypdf --redo-ocr %s OUT.pdf, and import OUT.pdf.%s'
            % (path, _quote(path), '' if available() else '  ' + INSTALL))


def _quote(path):
    import shlex
    return shlex.quote(path)


def ocr_file(src, dest, run=None):
    """Writes src with a text layer to dest; raises OcrError"""
    if not available():
        raise OcrError(INSTALL)
    done = (run or _run)([COMMAND] + OPTIONS + [src, dest], capture_output=True, text=True)
    if done.returncode != 0:
        said = (done.stderr or done.stdout or '').strip().splitlines()
        raise OcrError('ocrmypdf failed (%d)%s' % (done.returncode, ': ' + said[-1] if said else ''))


def ocr_entry(article, force=False, run=None):
    """
    Gives an entry's stored PDF a text layer, replacing it, and keeps its
    text for search.  Without force, only a PDF without text.  Returns what
    was done, as a line; raises OcrError.
    """
    path = os.path.join(settings.settings.doc_dir, article.filename)
    if not os.path.isfile(path):
        raise OcrError('%s is missing' % article.filename)
    if xplaceholder.is_placeholder(article):
        raise OcrError('%s is a placeholder, not a scan' % article.filename)
    before, pages, status = letters(path)
    if status != ft.NO_TEXT and not force:
        raise OcrError('%s has text already (%d letters); --force reads its pages anyway' % (article.filename, before))
    work = tempfile.mkdtemp(prefix='xlibris-ocr-')
    try:
        out = os.path.join(work, 'ocr.pdf')
        ocr_file(path, out, run=run)
        after, after_pages, _ = letters(out)
        if after_pages != pages:
            raise OcrError('ocrmypdf gave %d pages for %d, so %s was left as it was'
                           % (after_pages, pages, article.filename))
        if after <= before:
            raise OcrError('ocrmypdf found no more text in %s, so it was left as it was' % article.filename)
        # Replaced in one step, from beside it, so the stored PDF is never half written
        beside = os.path.join(os.path.dirname(path), '.ocr-%s' % os.path.basename(path))
        shutil.copyfile(out, beside)
        shutil.copymode(path, beside)
        os.replace(beside, path)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    from . import search as xsearch
    xsearch.text_store().update(article.id, path)
    return '%s: %d letters on %d pages, %d before' % (article.filename, after, pages, before)


def scanned_entries():
    """The entries whose kept text says their PDF has none"""
    from . import search as xsearch
    store = settings.settings.store
    entries = [store.get_article(i) for i in xsearch.text_store().with_status(ft.NO_TEXT)]
    return sorted((a for a in entries if a is not None and a.filename), key=lambda a: a.filename)


def run_ocr(articles, out, force=False):
    """OCRs each entry, saying what was done; returns how many were not done"""
    if not available():
        out.write(INSTALL + '\n')
        return len(articles)
    failed = 0
    for n, article in enumerate(articles, 1):
        out.write('[%d/%d] %s\n' % (n, len(articles), article.filename))
        out.flush()
        try:
            out.write('  %s\n' % ocr_entry(article, force=force))
        except OcrError as e:
            out.write('  Not done: %s\n' % e)
            failed += 1
    return failed
