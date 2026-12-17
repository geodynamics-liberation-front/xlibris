"""
Checking the details given for a PDF against its text, with scores.

The title is scored against the stretch of each page read that is most
like it, by difflib's ratio over letters and digits alone: the measure
find-doi's similarity uses.  Each surname is scored against whole words of
the pages by edit distance over the longer length, so one wrong letter
costs a short name more than a long one: at 0.85 a name of six letters or
fewer must match exactly.  Case, spacing, punctuation, hyphens, line
breaks, ligatures and accents are left out before scoring.  A check passes
when the scores reach the thresholds: for the title TITLE_MATCH, made
stricter for a short title (see title_threshold), and for a surname
AUTHOR_MATCH.

The thresholds and the number of pages read can be set for one import
(set_options); an entry imported with other settings records them.
"""
import difflib
import re
import unicodedata

from unidecode import unidecode

from . import pdf as xpdf

# The defaults, chosen from the scores of the test PDFs and a library of
# 300 papers: see docs/check.md
TITLE_MATCH = 0.85
AUTHOR_MATCH = 0.85
# Titles of this many words or fewer must match exactly; from here to
# FULL_TITLE words the threshold eases to TITLE_MATCH.  A short title's
# words turn up by chance: 'Mantle convection: A review' scores 0.9 on
# pages that only discuss it.
SHORT_TITLE = 6
FULL_TITLE = 10
# A long title is also found when all its words are (see
# _scattered_score) within a stretch this many times its length, each
# word this alike
SCATTER = 1.5
SCATTERED_WORD = 0.8
# The fewest words a part of a title (see _parts) may score by: a part
# of 9, 'On the likelihood of plate tectonics on super-Earths', was found
# in the prose of another paper
MIN_PART = FULL_TITLE


class Options(object):
    def __init__(self, title_match=None, author_match=None, pages=None):
        self.title_match = TITLE_MATCH if title_match is None else title_match
        # A threshold the operator gives holds for a title of any length:
        # only the default is raised for short titles (see title_threshold)
        self.title_given = title_match is not None
        self.author_match = AUTHOR_MATCH if author_match is None else author_match
        self.pages = pages

    def is_default(self):
        """
        Whether nothing is looser than the defaults: a title threshold given
        holds for short titles too, which need an exact match by default
        """
        return ((not self.title_given or self.title_match >= 1.0) and self.author_match >= AUTHOR_MATCH
                and self.pages is None)

    def describe(self):
        said = []
        if self.title_given and self.title_match < 1.0:
            said.append('title threshold %.2f (default %.2f, exact for %d words or fewer)'
                        % (self.title_match, TITLE_MATCH, SHORT_TITLE))
        if self.author_match != AUTHOR_MATCH:
            said.append('author threshold %.2f (default %.2f)' % (self.author_match, AUTHOR_MATCH))
        if self.pages is not None:
            said.append('%d pages read' % self.pages)
        return ', '.join(said)


# The settings for the import under way: see set_options
options = Options()


def set_options(title_match=None, author_match=None, pages=None):
    """Sets the thresholds and pages read for the imports that follow"""
    global options
    for name, value in (('title match', title_match), ('author match', author_match)):
        if value is not None and not 0 <= value <= 1:
            raise ValueError('the %s threshold must be from 0 to 1, not %s' % (name, value))
    if pages is not None and pages < 1:
        raise ValueError('at least one page must be read, not %s' % pages)
    options = Options(title_match, author_match, pages)


def _fold(text):
    """Lower case, without accents, ligatures folded"""
    return unidecode(unicodedata.normalize('NFKC', text or '')).lower()


# PowerPoint's and Keynote's PDFs often lose the 'ti' ligature of fonts such
# as Calibri, which pdftotext gives as '=': 'Convec=on'.  Only between
# letters, two or more before it, so 'a=b' in an equation is left alone.
_LOST_TI = re.compile(r'(?<=[a-z]{2})=(?=[a-z])')


def _tokens(text):
    return re.findall(r'[a-z0-9]+', _LOST_TI.sub('ti', _fold(text)))


class Match(object):
    def __init__(self, score=0.0, page=None):
        self.score = score
        self.page = page

    def better(self, score, page):
        if score > self.score:
            self.score, self.page = score, page
            return True
        return False

    def __repr__(self):
        return 'Match(%.3f, page %s)' % (self.score, self.page)


def _ordered_score(words, pages, best):
    """The best ratio of the title's letters against a stretch of about as many words"""
    wanted = ''.join(words)
    matcher = difflib.SequenceMatcher(None, autojunk=False)
    matcher.set_seq2(wanted)
    n = len(words)
    for page, text in pages:
        tokens = _tokens(text)
        if wanted in ''.join(tokens):
            best.better(1.0, page)
            return best
        # Extraction and OCR can split or join words: stretches a few words
        # shorter or longer than the title
        for length in range(max(1, n - 2), n + 3):
            for i in range(0, max(1, len(tokens) - length + 1)):
                matcher.set_seq1(''.join(tokens[i:i + length]))
                if matcher.real_quick_ratio() <= best.score or matcher.quick_ratio() <= best.score:
                    continue
                best.better(matcher.ratio(), page)
    return best


def _scattered_score(words, pages, best):
    """
    1 when every one of a long title's words is found within a stretch of
    SCATTER times as many words, in any order, each word alike to
    SCATTERED_WORD or better: an old two-column title block that extraction
    reads out of order.  Most of the words is not enough: an abstract on
    the same subject has most of them.
    """
    wanted = [w for w in words if len(w) >= 3]
    if len(words) < FULL_TITLE or not wanted:
        return best
    width = int(len(words) * SCATTER)
    for page, text in pages:
        tokens = _tokens(text)
        cache = {}

        def matches(token):
            if token not in cache:
                cache[token] = {i for i, w in enumerate(wanted) if token == w or (
                    abs(len(token) - len(w)) <= 2 and
                    difflib.SequenceMatcher(None, token, w).ratio() >= SCATTERED_WORD)}
            return cache[token]
        found = [matches(t) for t in tokens]
        for i in range(0, max(1, len(tokens) - width + 1)):
            covered = set().union(*found[i:i + width]) if found[i:i + width] else set()
            if len(covered) == len(wanted):
                best.better(1.0, page)
                return best
    return best


def _parts(title):
    """
    The title, and the parts of one joined by ': ' or ' - ' of at least
    MIN_PART words: some records add a running head or a series' name
    """
    parts = [title]
    pieces = [p for p in re.split(r'\s*:\s+|\s+[-\u2013\u2014]\s+', title) if p.strip()]
    if len(pieces) > 1:
        candidates = pieces + [': '.join(pieces[:-1]), ': '.join(pieces[1:])]
        parts += [p for p in candidates if len(_tokens(p)) >= MIN_PART and p not in parts]
    return parts


def title_score(title, pages, threshold=None, flat=False):
    """
    The score of title against the pages, (page number, text), and the
    page: the best ratio of its letters against a stretch of the text of
    about as many words; for a long title, failing that, the share of its
    words within a short stretch.  A title of parts (see _parts) may score
    by a part instead.  Returns the Match and the threshold it is held to,
    choosing the part that passes by most.  flat: hold the title to
    threshold whatever its length, as for a threshold the operator gave.
    """
    threshold = options.title_match if threshold is None else threshold
    title = re.sub(r'<[^>]+>', ' ', title or '')  # CrossRef's <i> and the like
    chosen = None
    for part in _parts(title):
        words = _tokens(part)
        if not words:
            continue
        m = _ordered_score(words, pages, Match())
        if m.score < 1.0:
            _scattered_score(words, pages, m)
        needed = title_threshold(part, threshold, flat)
        if chosen is None or m.score - needed > chosen[0].score - chosen[1]:
            chosen = (m, needed)
    return chosen or (Match(), title_threshold(title, threshold, flat))


def _eased(threshold, size, short, full):
    """Exact at size short or less, easing to threshold at size full; 0 accepts any"""
    if threshold <= 0:
        return 0.0
    ease = min(1.0, max(0.0, (size - short) / float(full - short)))
    return 1.0 - (1.0 - threshold) * ease


def title_threshold(title, threshold=None, flat=False):
    """
    The score a title needs: exact for one of SHORT_TITLE words or fewer,
    easing to threshold at FULL_TITLE words.  flat: threshold whatever the
    length.  A threshold of 0 accepts any.
    """
    threshold = options.title_match if threshold is None else threshold
    if flat:
        return threshold
    return _eased(threshold, len(_tokens(re.sub(r'<[^>]+>', ' ', title or ''))), SHORT_TITLE, FULL_TITLE)


def surname_threshold(surname, threshold=None):
    """The score a surname needs: the same for every surname, as the measure is stricter for short ones"""
    return options.author_match if threshold is None else threshold


def _edit_distance(a, b):
    """Levenshtein's: the fewest letters inserted, deleted or changed to turn a into b"""
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1]


def _name_score(a, b):
    """1 less the edit distance over the longer length"""
    longer = max(len(a), len(b))
    return 1.0 - _edit_distance(a, b) / float(longer) if longer else 0.0


# German umlauts are also spelt out: Gassmöller is printed Gassmoeller
_SPELT_OUT = {'\u00e4': 'ae', '\u00f6': 'oe', '\u00fc': 'ue', '\u00c4': 'Ae', '\u00d6': 'Oe', '\u00dc': 'Ue', '\u00df': 'ss'}


def _surname_forms(surname):
    """The surname's letters, folded, and with umlauts spelt out if it has any"""
    forms = {''.join(_tokens(surname))}
    forms.add(''.join(_tokens(''.join(_SPELT_OUT.get(c, c) for c in surname))))
    return [f for f in forms if f]


def surname_score(surname, pages):
    """
    The best score of a surname against the words of the pages, and the
    page.  Words are runs of letters, so digits and marks printed against
    a name split off ('Furuichi1*' is 'furuichi') and a name is never
    found inside a longer word.  A surname of several words ('Rees Jones',
    'van Heck', 'Regenauer-Lieb') is compared with as many consecutive
    words or fewer, joined, so that a lost space or hyphen does not
    matter, but its words apart from one another do not count.
    """
    forms = _surname_forms(surname)
    best = Match()
    if not forms:
        return best
    n = len(_tokens(surname))
    for page, text in pages:
        words = re.findall(r'[a-z]+', _fold(text))
        for size in range(1, n + 1):
            for i in range(0, len(words) - size + 1):
                printed = ''.join(words[i:i + size])
                for form in forms:
                    # A length this different can't beat the best so far
                    if 1.0 - abs(len(form) - len(printed)) / float(max(len(form), len(printed))) <= best.score:
                        continue
                    best.better(_name_score(form, printed), page)
                    if best.score >= 1.0:
                        return best
    return best


class Result(object):
    """The scores of a check, and whether it passed"""

    def __init__(self, title, title_threshold, authors, pages, opts, need_authors):
        self.title = title                  # Match, or None when no title was checked
        self.title_threshold = title_threshold
        self.authors = authors              # [(surname, Match, threshold)]
        self.author_threshold = opts.author_match
        self.pages = pages                  # pdf.CheckPages
        self.options = opts
        self.need_authors = need_authors    # 'any', 'all' or None

    def exact_title_note(self):
        """
        Why a short title was held to an exact match, when that refused it;
        '' otherwise
        """
        if self.title is None or self.title_passed or self.title_threshold < 1.0 \
                or getattr(self.options, 'title_given', False):
            return ''
        return ('  A title of %d words or fewer must match exactly by default, as its words turn up by '
                'chance; --title-match, which is the operator\'s, sets the score it needs for one file.'
                % SHORT_TITLE)

    @property
    def title_passed(self):
        return self.title is not None and (self.title_threshold <= 0 or
                                           self.title.score >= self.title_threshold)

    def author_passed(self, surname):
        return any(s == surname and m.score >= t for s, m, t in self.authors)

    @property
    def authors_passed(self):
        passed = [m.score >= t for s, m, t in self.authors]
        if self.need_authors == 'all':
            return bool(passed) and all(passed)
        if self.need_authors == 'any':
            return any(passed)
        return True

    @property
    def passed(self):
        return (self.title is None or self.title_passed) and self.authors_passed

    def scores(self):
        """The scores, for a person: 'title 0.97 on page 1 (needs 0.85); Hora 0.75 ...'"""
        def where(m):
            return 'on page %d' % m.page if m.page else 'not found'
        said = []
        if self.title is not None:
            said.append('title %.2f %s (needs %.2f)' % (self.title.score, where(self.title),
                                                       self.title_threshold))
        for surname, m, t in self.authors:
            said.append('%s %.2f %s (needs %.2f)' % (surname, m.score, where(m), t))
        return '; '.join(said)

    def as_dict(self):
        return {'title_score': None if self.title is None else round(self.title.score, 3),
                'title_page': None if self.title is None else self.title.page,
                'title_threshold': None if self.title_threshold is None else round(self.title_threshold, 3),
                'authors': [{'surname': s, 'score': round(m.score, 3), 'page': m.page, 'threshold': round(t, 3)}
                            for s, m, t in self.authors],
                'author_threshold': self.author_threshold,
                'pages': self.options.pages}


def check_pdf(f, title=None, surnames=(), need_authors='any', opts=None):
    """
    Scores a PDF's text against a title and surnames.  title None: the
    title isn't checked.  need_authors: 'any' author must reach its
    threshold, 'all' of them, or None, scored but not needed.
    """
    opts = opts or options
    pages = xpdf.check_pages(f, opts.pages)
    title_match, needed = title_score(title, pages.title_pages, opts.title_match,
                                      getattr(opts, 'title_given', False)) if title is not None \
        else (None, None)
    authors = [(s, surname_score(s, pages.author_pages), opts.author_match)
               for s in surnames]
    return Result(title_match, needed, authors, pages, opts, need_authors)
