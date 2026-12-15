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


def abbreviate(title):
    """An abbreviation for a journal's (or a book's) title"""
    marked = _words(title or '')
    words = [w for w, minor in marked if not minor]
    if not words:
        return UNKNOWN
    if len(words) == 1:
        word = words[0]
        return word if word.isupper() else word[:3].capitalize()
    if len(words) == 2 and not any(w.isupper() for w in words):
        between = [w for w, minor in marked[marked.index((words[0], False)) + 1:] if minor]
        if between:
            # Journal of Glaciology is JoG
            return words[0][0].upper() + between[0][0].lower() + words[1][0].upper()
        # Nature Geoscience is NatGeo
        return ''.join(w[:3].capitalize() for w in words)
    return ''.join(_initial(w) for w in words)[:MAX_LENGTH]
