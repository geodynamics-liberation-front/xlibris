"""
xlibris's placeholder PDF, which stands in for a paper whose PDF the
library doesn't have.

Its first page names the paper.  When the library holds the paper's
preprint, or else its author's manuscript, the first page names that too,
with links to it online and to its file in the library, and its pages
follow, so that opening the paper shows the version there is.  It is still
a placeholder: its text isn't searched as the paper's, and importing the
paper's PDF replaces it.

A placeholder is made again when a version of its paper is imported or
removed (refresh_for), and xlibris lint finds those that are out of date.
"""
import os
import pathlib
import shutil
import subprocess
import tempfile
import textwrap

from unidecode import unidecode

from . import LOG
from . import pdf as xpdf
from . import settings
from . import xlibris_store as xlstore

FIRST_LINE = 'Proxy for an article whose PDF was not available'
FOLLOWS = 'which follows this page'
# A placeholder is known by its first line as simple_pdf writes it, in an
# uncompressed text operator near the start of the file; pdfunite, adding a
# version's pages, keeps the cover's content first.  Reading this much of
# the file is enough, and far quicker than pdftotext.
MARK = (xpdf._pdf_string(FIRST_LINE) + ' Tj').encode('ascii')
HEAD_BYTES = 4096
KIND = {xlstore.PREPRINT: 'preprint', xlstore.MANUSCRIPT: "author's manuscript"}


def _path(article):
    return os.path.join(settings.settings.doc_dir, article.filename)


def is_placeholder(article):
    """Whether an entry's stored PDF is a placeholder"""
    try:
        with open(_path(article), 'rb') as f:
            return MARK in f.read(HEAD_BYTES)
    except (OSError, TypeError):
        return False


def version_to_show(article):
    """
    The version of a paper its placeholder shows: its preprint, as usually
    the later, or else its author's manuscript, that the library holds a
    PDF of; and the others, to name.  (None, []) when there is none.
    """
    store = getattr(settings.settings, 'store', None)
    if store is None or not article.doi:
        return None, []
    versions = [v for v in store.get_article_versions(article.doi)
                if v.filename and os.path.isfile(_path(v)) and not is_placeholder(v)]
    versions.sort(key=lambda v: (v.type != xlstore.PREPRINT, v.filename))
    if not versions:
        return None, []
    return versions[0], versions[1:]


def _wrap(s):
    return textwrap.wrap(unidecode('%s' % (s or '')), 80) or ['']


def make(article):
    """
    The placeholder PDF for an article, as a temporary file the caller
    removes.
    """
    lines = [FIRST_LINE, '']
    for s in (article.title, 'doi:%s' % article.doi, article.url):
        lines.extend(_wrap(s))
    links = {}
    shown, others = version_to_show(article)
    if shown is not None:
        lines += ['', "The library holds its %s, %s:" % (KIND.get(shown.type, shown.type), FOLLOWS)]
        lines.extend(_wrap(shown.title))
        if shown.doi:
            links[len(lines)] = 'https://doi.org/%s' % shown.doi
            lines.append('https://doi.org/%s' % shown.doi)
        lines.append('Its file in the library:')
        uri = pathlib.Path(os.path.abspath(_path(shown))).as_uri()
        for part in _wrap(shown.filename):
            links[len(lines)] = uri
            lines.append(part)
        for other in others:
            lines += ['', 'The library also holds its %s:' % KIND.get(other.type, other.type)]
            lines.extend(_wrap(other.filename))
    cover = xpdf.simple_pdf(lines, links)
    if shown is None:
        return cover
    joined = tempfile.NamedTemporaryFile(suffix='.pdf', delete=False)
    joined.close()
    try:
        subprocess.run(['pdfunite', cover, _path(shown), joined.name], check=True, capture_output=True)
    except (OSError, subprocess.CalledProcessError) as e:
        # The cover alone still stands in for the paper
        LOG.warning('Could not add the pages of %s to the placeholder: %s', shown.filename, e)
        os.unlink(joined.name)
        return cover
    os.unlink(cover)
    return joined.name


def shows(article):
    """The file name of the version an entry's placeholder shows, or None"""
    text = ''.join(xpdf.first_pages_text(_path(article), 1).split())
    if FOLLOWS.replace(' ', '') not in text:
        return None
    after = text.split('Itsfileinthelibrary:', 1)
    return after[1] if len(after) > 1 else ''


def out_of_date(article):
    """Whether an entry's placeholder doesn't show the version it should"""
    shown, _ = version_to_show(article)
    current = shows(article)
    if shown is None:
        return current is not None
    if current is None:
        return True
    wanted = ''.join(unidecode(shown.filename).split())
    return not current.startswith(wanted)


def write(article):
    """Makes an entry's stored PDF its placeholder, and keeps its text with it"""
    from . import search as xsearch
    proxy = make(article)
    try:
        shutil.copyfile(proxy, _path(article))
    finally:
        os.unlink(proxy)
    xsearch.store_text(article)


def refresh_for(version, out=None):
    """
    After a version of a paper is imported or removed: makes the paper's
    placeholder again, if it has one, so that it shows what the library holds
    """
    if not version.version_of:
        return False
    store = settings.settings.store
    paper = store.get_published_version(version)
    if paper is None or not paper.filename or not is_placeholder(paper):
        return False
    write(paper)
    if out is not None:
        out.write("%s, a placeholder, now shows what the library holds of it\n" % paper.filename)
    return True
