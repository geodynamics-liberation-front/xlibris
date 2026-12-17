"""
The text of the library's PDFs, kept for search.

Each PDF's text is extracted once, with pdftotext, and kept page by page as
passages of about a paragraph, in its own database file beside the
library's (text.sql3), so that it can be rebuilt or dropped without
touching the papers' records.  A passage is known by its paper, page and
position on the page.

Indexes are built on the passages and are separate from them: the keyword
index is SQLite's FTS5, with Porter stemming, kept up to date by triggers.
Dropping or rebuilding an index never touches the passages, and another
index, such as one of embeddings, can be added beside it.  See
docs/search.md.
"""
import hashlib
import os
import re
import sqlite3
import subprocess
import unicodedata
from dataclasses import dataclass, field

from . import LOG

TEXT_FILE = 'text.sql3'
SCHEMA_VERSION = 1

# What a paper's stored text is
TEXT = 'text'                # passages were extracted
NO_TEXT = 'no-text'          # no extractable text: a scan without OCR
PLACEHOLDER = 'placeholder'  # xlibris's stand-in for a PDF it couldn't get
FAILED = 'failed'            # pdftotext could not read it
MISSING = 'missing'          # the stored PDF is not there

# A PDF with fewer letters than this in all is taken as a scan
MIN_LETTERS = 200
# Passages are about this many words: blocks of text are merged up to the
# first and split at the second
PASSAGE_MIN_WORDS = 80
PASSAGE_MAX_WORDS = 220

# The first line of xlibris's placeholder PDF (placeholder.make)
PLACEHOLDER_TEXT = 'Proxy for an article whose PDF was not available'

# Marks around matched words in the passages search returns
MARK_START = '\x02'
MARK_END = '\x03'

# A hyphen at the end of a line, before a word continued on the next
_LINE_END_HYPHEN = re.compile(r'(\w)[-‐­]\s*\n\s*(\w)')
# The "ti" ligature PowerPoint's PDFs lose to '=' ("Convec=on"): between
# letters, after two lower-case ones, so 'a=b' and 'T=10' are left alone
LOST_TI = re.compile(r'(?<=[a-z]{2})=(?=[a-z])')


def normalize(text):
    """
    Text as it is indexed and searched: ligatures and other compatibility
    characters folded (fi for U+FB01), the "ti" PowerPoint loses put back
    (LOST_TI), soft hyphens kept only at line ends
    """
    text = unicodedata.normalize('NFKC', text or '')
    text = LOST_TI.sub('ti', text)
    return re.sub('­(?!\\s*\n)', '', text)


def passages_of_page(text):
    """
    A page's text as passages of about a paragraph: (text, joined), where a
    word broken by a hyphen at a line end is whole in text, keeping its
    hyphen ('temperature-dependent', 'wag-ging'), and in joined, without it
    ('temperaturedependent', 'wagging'), so that either way of writing it is
    found.  joined is '' when it would be the same as text.
    """
    text = normalize(text)
    blocks = [b for b in re.split(r'\n\s*\n', text) if b.strip()]
    passages = []
    words = []
    joined = []

    def flush():
        if words:
            passages.append((' '.join(words), ' '.join(joined)))
            words.clear()
            joined.clear()
    for block in blocks:
        # Both have the same words, but for the broken ones
        block_words = _LINE_END_HYPHEN.sub(r'\1-\2', block).split()
        block_joined = _LINE_END_HYPHEN.sub(r'\1\2', block).split()
        if words and len(words) + len(block_words) > PASSAGE_MAX_WORDS:
            flush()
        words.extend(block_words)
        joined.extend(block_joined)
        while len(words) > PASSAGE_MAX_WORDS:
            passages.append((' '.join(words[:PASSAGE_MAX_WORDS]), ' '.join(joined[:PASSAGE_MAX_WORDS])))
            del words[:PASSAGE_MAX_WORDS]
            del joined[:PASSAGE_MAX_WORDS]
        if len(words) >= PASSAGE_MIN_WORDS:
            flush()
    flush()
    return [(t, j if j != t else '') for t, j in passages]


def file_hash(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            digest.update(chunk)
    return digest.hexdigest()


def extract(path):
    """(status, pages): a PDF's text, one string per page"""
    try:
        with open(os.devnull) as nul:
            out = subprocess.check_output(['pdftotext', '-enc', 'UTF-8', path, '-'], stderr=nul)
    except (OSError, subprocess.CalledProcessError) as e:
        LOG.warning('Could not extract the text of %s: %s', path, e)
        return FAILED, []
    pages = out.decode('utf-8', 'replace').split('\f')
    # pdftotext ends the last page with a form feed too
    if pages and not pages[-1].strip():
        pages.pop()
    if pages and pages[0].strip().startswith(PLACEHOLDER_TEXT):
        return PLACEHOLDER, pages
    if sum(c.isalpha() for page in pages for c in page) < MIN_LETTERS:
        return NO_TEXT, pages
    return TEXT, pages


@dataclass
class Result:
    """
    A passage found by a search.  score orders results within one search:
    its scale belongs to the method that ranked them.
    """
    article_id: int
    page: int
    position: int
    passage_id: int
    text: str
    marks: list = field(default_factory=list)
    score: float = 0.0
    method: str = 'keyword'


class TextStore(object):
    """The stored text of the library's PDFs, in db_file"""

    def __init__(self, db_file):
        self.db_file = db_file
        conn = self._connect()
        try:
            version = conn.execute('PRAGMA user_version').fetchone()[0]
            if version > SCHEMA_VERSION:
                raise sqlite3.DatabaseError('%s was written by a newer xlibris' % db_file)
            conn.executescript('''
                CREATE TABLE IF NOT EXISTS document (
                    article_id INTEGER PRIMARY KEY,
                    sha256 TEXT,
                    status TEXT NOT NULL,
                    pages INTEGER NOT NULL DEFAULT 0,
                    extracted TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
                CREATE TABLE IF NOT EXISTS passage (
                    id INTEGER PRIMARY KEY,
                    article_id INTEGER NOT NULL,
                    page INTEGER NOT NULL,
                    position INTEGER NOT NULL,
                    text TEXT NOT NULL,
                    joined TEXT NOT NULL DEFAULT '',
                    UNIQUE (article_id, page, position));
                PRAGMA user_version=%d;''' % SCHEMA_VERSION)
            self._create_keyword_index(conn)
            conn.commit()
        finally:
            conn.close()

    def _connect(self):
        return sqlite3.connect(self.db_file, timeout=30)

    # The keyword index
    def _create_keyword_index(self, conn):
        exists = conn.execute("SELECT 1 FROM sqlite_master WHERE name='passage_fts'").fetchone()
        conn.executescript('''
            CREATE VIRTUAL TABLE IF NOT EXISTS passage_fts USING fts5(
                text, joined, content='passage', content_rowid='id',
                tokenize='porter unicode61 remove_diacritics 2');
            CREATE TRIGGER IF NOT EXISTS passage_fts_insert AFTER INSERT ON passage BEGIN
                INSERT INTO passage_fts(rowid, text, joined) VALUES (new.id, new.text, new.joined);
            END;
            CREATE TRIGGER IF NOT EXISTS passage_fts_delete AFTER DELETE ON passage BEGIN
                INSERT INTO passage_fts(passage_fts, rowid, text, joined)
                    VALUES ('delete', old.id, old.text, old.joined);
            END;''')
        if not exists:
            conn.execute("INSERT INTO passage_fts(passage_fts) VALUES ('rebuild')")

    def drop_keyword_index(self):
        """Drops the keyword index; the passages are left as they are"""
        conn = self._connect()
        try:
            conn.executescript('''
                DROP TRIGGER IF EXISTS passage_fts_insert;
                DROP TRIGGER IF EXISTS passage_fts_delete;
                DROP TABLE IF EXISTS passage_fts;''')
            conn.commit()
        finally:
            conn.close()

    def rebuild_keyword_index(self):
        """Builds the keyword index again from the passages"""
        self.drop_keyword_index()
        conn = self._connect()
        try:
            self._create_keyword_index(conn)
            conn.commit()
        finally:
            conn.close()

    # Papers' text
    def document(self, article_id):
        """(sha256, status, pages) of a paper's stored text, or None"""
        conn = self._connect()
        try:
            return conn.execute('SELECT sha256, status, pages FROM document WHERE article_id=?',
                                (article_id,)).fetchone()
        finally:
            conn.close()

    def store(self, article_id, sha256, status, pages):
        """Replaces a paper's stored text with pages, a list of page texts"""
        conn = self._connect()
        try:
            with conn:
                conn.execute('DELETE FROM passage WHERE article_id=?', (article_id,))
                if status == TEXT:
                    rows = []
                    for page_number, page in enumerate(pages, 1):
                        for position, (text, joined) in enumerate(passages_of_page(page)):
                            rows.append((article_id, page_number, position, text, joined))
                    conn.executemany('INSERT INTO passage (article_id, page, position, text, joined) '
                                     'VALUES (?,?,?,?,?)', rows)
                conn.execute('INSERT OR REPLACE INTO document (article_id, sha256, status, pages) '
                             'VALUES (?,?,?,?)', (article_id, sha256, status, len(pages)))
        finally:
            conn.close()

    def update(self, article_id, path, force=False):
        """
        Extracts and stores the text of a paper's PDF at path, unless the
        same PDF's text is stored already.  Returns its status, and whether
        it was extracted now.
        """
        if not os.path.exists(path):
            self.store(article_id, None, MISSING, [])
            return MISSING, True
        sha256 = file_hash(path)
        current = self.document(article_id)
        if current and current[0] == sha256 and current[1] != FAILED and not force:
            return current[1], False
        status, pages = extract(path)
        self.store(article_id, sha256, status, pages)
        return status, True

    def remove(self, article_id):
        conn = self._connect()
        try:
            with conn:
                conn.execute('DELETE FROM passage WHERE article_id=?', (article_id,))
                conn.execute('DELETE FROM document WHERE article_id=?', (article_id,))
        finally:
            conn.close()

    def page(self, article_id, page):
        """The passages of a page, in order"""
        conn = self._connect()
        try:
            return [r[0] for r in conn.execute('SELECT text FROM passage WHERE article_id=? AND page=? '
                                               'ORDER BY position', (article_id, page))]
        finally:
            conn.close()

    def article_ids(self):
        conn = self._connect()
        try:
            return [r[0] for r in conn.execute('SELECT article_id FROM document')]
        finally:
            conn.close()

    def with_status(self, status):
        conn = self._connect()
        try:
            return [r[0] for r in conn.execute('SELECT article_id FROM document WHERE status=? '
                                               'ORDER BY article_id', (status,))]
        finally:
            conn.close()

    def counts(self):
        """{status: papers}, and the number of passages"""
        conn = self._connect()
        try:
            papers = dict(conn.execute('SELECT status, count(*) FROM document GROUP BY status'))
            passages = conn.execute('SELECT count(*) FROM passage').fetchone()[0]
            return papers, passages
        finally:
            conn.close()

    # Searching
    def keyword_search(self, query, article_ids=None):
        """
        Passages matching an FTS5 query, best first, as Results, lazily.
        article_ids, if not None, limits them to those papers.
        """
        sql = ('SELECT p.id, p.article_id, p.page, p.position, bm25(passage_fts), '
               'highlight(passage_fts, 0, ?, ?), highlight(passage_fts, 1, ?, ?) '
               'FROM passage_fts JOIN passage p ON p.id = passage_fts.rowid '
               'WHERE passage_fts MATCH ?')
        args = [MARK_START, MARK_END, MARK_START, MARK_END, query]
        if article_ids is not None:
            ids = sorted(set(article_ids))
            if not ids:
                return
            sql += ' AND p.article_id IN (%s)' % ','.join('?' * len(ids))
            args += ids
        sql += ' ORDER BY bm25(passage_fts)'
        conn = self._connect()
        try:
            for pid, article_id, page, position, score, text, joined in conn.execute(sql, args):
                # The words may have matched in the joined text only
                shown = text if MARK_START in text or not joined else joined
                plain, marks = _marks(shown)
                yield Result(article_id, page, position, pid, plain, marks, -score, 'keyword')
        finally:
            conn.close()


def _marks(marked):
    """Text without the marks, and the [start, end) of each marked stretch"""
    plain = []
    marks = []
    length = 0
    start = None
    for part in re.split('([%s%s])' % (MARK_START, MARK_END), marked):
        if part == MARK_START:
            start = length
        elif part == MARK_END:
            if start is not None:
                marks.append([start, length])
            start = None
        else:
            plain.append(part)
            length += len(part)
    return ''.join(plain), marks


class QueryError(ValueError):
    pass


def _phrase(tokens):
    """
    The FTS5 query for a phrase of tokens as typed.  A token with a hyphen,
    such as temperature-dependent, may be in the text as two words, or as
    one when pdftotext joined it across a line end (temperaturedependent),
    so both are matched.
    """
    split = []
    joined = []
    for token in tokens:
        words = re.findall(r'\w+', token)
        split.extend(words)
        if words:
            joined.append(''.join(words))
    if not split:
        return None
    forms = ['"%s"' % ' '.join(split)]
    if joined != split:
        forms.append('"%s"' % ' '.join(joined))
    return forms[0] if len(forms) == 1 else '(%s)' % ' OR '.join(forms)


def keyword_query(text):
    """
    The FTS5 query for what a person typed: every word must be in the
    passage, and words in double quotes as a phrase.  FTS5's own operators
    are not used, so any text is safe.
    """
    text = normalize(text)
    if text.count('"') % 2:
        raise QueryError('a phrase is missing its closing double quote')
    terms = []
    for i, part in enumerate(text.split('"')):
        groups = [part.split()] if i % 2 else [[token] for token in part.split()]
        for tokens in groups:
            term = _phrase(tokens)
            if term:
                terms.append(term)
    if not terms:
        raise QueryError('nothing to search for')
    return ' AND '.join(terms)


def text_store(settings):
    """The TextStore of a library, beside its database"""
    return TextStore(os.path.join(os.path.dirname(os.path.abspath(settings.db_file)), TEXT_FILE))
