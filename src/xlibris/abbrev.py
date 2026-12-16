"""
Abbreviating a journal's title for filenames, in the style of the
initials people use: Physics of the Earth and Planetary Interiors is PEPI,
Science is Sci and Nature Geoscience is NatGeo.  Used when a journal is
first imported; 'xlibris edit FILE abbreviation=...' changes one.
"""
import re

from unidecode import unidecode

# Words left out of the initials
MINOR_WORDS = {
    'a', 'an', 'and', 'at', 'by', 'for', 'from', 'in', 'into', 'of', 'on',
    'or', 'the', 'to', 'with',
    'de', 'del', 'der', 'des', 'di', 'die', 'du', 'et', 'fur', 'la', 'le',
    'les', 'und', 'y',
}
MAX_LENGTH = 8
UNKNOWN = 'J'


def _words(title):
    """
    The title's words, each as (word, minor): minor words are left out of
    the initials
    """
    # Before a colon is the journal; after it, the section, as in
    # "Journal of Geophysical Research: Solid Earth"
    main = title.split(':')[0].strip() or title
    # "(Online)", "(1978-2012)" and the like
    main = re.sub(r'\([^)]*\)', ' ', unidecode(main))
    words = [w.replace("'", '') for w in
             re.findall(r"[A-Za-z0-9']+", main.replace('&', ' and '))]
    marked = [(w, w.lower() in MINOR_WORDS) for w in words]
    # A section letter at the end, as in "Royal Society A", is kept
    if marked and len(words[-1]) == 1 and words[-1].isupper() and len(words) > 1:
        marked[-1] = (words[-1], False)
    return marked


def _initial(word):
    # An acronym in the title, such as IEEE or AGU, is kept whole
    if len(word) > 1 and word.isupper():
        return word
    if word.isdigit():
        return word
    return word[0].upper()


def _candidates(title):
    """
    Abbreviations for a title, the usual one first and then longer ones
    for when it is taken: more of a single word (Geo, Geol, Geolo...), of
    the second of two words (NatGeo, NatGeos...), or of the last word after
    initials (PEPI, PEPIn...)
    """
    marked = _words(title or '')
    words = [w for w, minor in marked if not minor]
    if not words:
        yield UNKNOWN
        return
    if len(words) == 1:
        word = words[0]
        if word.isupper():
            yield word
            return
        for n in range(3, len(word) + 1):
            yield word[:n].capitalize()
        return
    if len(words) == 2 and not any(w.isupper() for w in words):
        between = [w for w, minor in marked[marked.index((words[0], False)) + 1:] if minor]
        if between:
            # Journal of Glaciology is JoG
            first = words[0][0].upper() + between[0][0].lower()
            for n in range(1, len(words[1]) + 1):
                yield first + words[1][:n].capitalize()
            return
        # Nature Geoscience is NatGeo
        for n in range(3, len(words[1]) + 1):
            yield words[0][:3].capitalize() + words[1][:n].capitalize()
        return
    initials = ''.join(_initial(w) for w in words)[:MAX_LENGTH]
    yield initials
    last = words[-1]
    if not last.isupper() and not last.isdigit():
        for n in range(2, len(last) + 1):
            yield initials + last[1:n].lower()


def abbreviate(title, taken=()):
    """
    An abbreviation for a journal's (or a book's) title.  When it is in
    taken, the abbreviations other journals already have, a longer one is
    used, or failing that one with a number: Geology is Geo, and then
    Geoderma is Geod.  Case is ignored, as filesystems may.
    """
    taken = {t.lower() for t in taken if t}
    candidates = list(_candidates(title))
    for candidate in candidates:
        if candidate.lower() not in taken:
            return candidate
    n = 2
    while ('%s%d' % (candidates[0], n)).lower() in taken:
        n += 1
    return '%s%d' % (candidates[0], n)
