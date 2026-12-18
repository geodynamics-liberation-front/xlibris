"""
Editing an article's fields, for when CrossRef's record is wrong: a title in
capitals, a misspelled name.

Fields are written as 'name: value' lines for an editor, or given as
'name=value' on the command line.  Only the fields whose values change are
applied.

What a change touches:
  - venue (where it appeared: the journal, meeting, book series, a
    thesis's university) and abbreviation belong to the venue, so they
    change it for every entry in it; journal= is taken for venue=;
  - volume, issue and book_title identify the issue (or book), so changing
    one moves this article to the issue with those values, creating it if
    needed, and leaves the others where they are;
  - publisher, isbn and the conference's name, place and dates belong to
    the issue (or book, or proceedings volume), so they change it for every
    article in it, such as every chapter of a book.

The stored PDF is renamed when its name, made by format_filename, changes.
"""
import os
import re

from . import LOG
from . import xlibris_store as xlstore

# Not preprint or manuscript, which are versions of a paper: import those
TYPES = (xlstore.JOURNAL_ARTICLE, xlstore.BOOK_CHAPTER, xlstore.BOOK, xlstore.PROCEEDINGS_ARTICLE,
         xlstore.PROCEEDINGS, xlstore.PHD_THESIS, xlstore.MASTERS_THESIS, xlstore.REPORT,
         xlstore.ABSTRACT, xlstore.LECTURE_NOTES, xlstore.POSTER, xlstore.SLIDES, xlstore.MANUAL,
         xlstore.OTHER)

# (name, description) in the order the form shows them
FIELDS = [
    ('title', ''),
    ('authors', "'Surname, Given name; Surname, Given name'"),
    ('editors', 'as authors'),
    ('year', ''),
    ('pages', "'first-last', or one page or article number"),
    ('venue', "where it appeared: the journal, meeting, book series, or a thesis's university; "
              "changes it for all its entries"),
    ('abbreviation', "the venue's: changes it for all its entries"),
    ('volume', ''),
    ('issue', ''),
    ('book_title', 'for chapters, books and conference papers'),
    ('publisher', "the book's: changes it for all its chapters"),
    ('isbn', "the book's: changes it for all its chapters"),
    ('conference', "the proceedings volume's: changes it for all its papers"),
    ('conference_location', 'as conference'),
    ('conference_date', "as conference; ISO 8601 such as '2006-08-28/2006-08-30' for biblatex"),
    ('type', ', '.join(TYPES)),
    ('url', ''),
    ('pdf_title', 'the title printed on the stored PDF, when it differs from the title above'),
]
NAMES = [name for name, _ in FIELDS]
JOURNAL_FIELDS = ('venue', 'abbreviation')
# Older names of fields
SYNONYMS = {'journal': 'venue'}
ISSUE_KEY_FIELDS = ('volume', 'issue', 'book_title')
ISSUE_FIELDS = ('publisher', 'isbn', 'conference', 'conference_location', 'conference_date')
# Fields format_filename may use
FILENAME_FIELDS = ('authors', 'editors', 'year', 'abbreviation')


class EditError(Exception):
    pass


def format_people(people):
    return '; '.join('%s, %s' % (p.surname, p.given_name) if p.given_name else p.surname
                     for p in people)


def parse_people(text):
    people = []
    for name in text.split(';'):
        surname, _, given_name = name.partition(',')
        if surname.strip():
            people.append(xlstore.Author(given_name.strip(), surname.strip()))
        elif name.strip():
            raise EditError("'%s' has no surname" % name.strip())
    return people


def format_pages(first, last):
    if first in (None, ''):
        return ''
    if last in (None, ''):
        return str(first)
    return '%s-%s' % (first, last)


def _page(text):
    text = text.strip()
    if text == '':
        return None
    return int(text) if text.isdigit() else text


def parse_pages(text):
    """(first, last): '9-24', '9--24', '154', '75226L' or ''"""
    first, _, last = re.sub(r'\s*[-–]+\s*', '-', text.strip()).partition('-')
    return _page(first), _page(last)


def article_fields(article):
    """The article's current field values, as text"""
    issue = article.issue
    journal = issue.journal
    return {
        'title': article.title or '',
        'authors': format_people(article.authors),
        'editors': format_people(article.editors),
        'year': str(article.get_publication_year() or ''),
        'pages': format_pages(article.first_page, article.last_page),
        'venue': journal.title or '',
        'abbreviation': journal.abbreviation or '',
        'volume': issue.volume or '',
        'issue': issue.issue or '',
        'book_title': issue.title or '',
        'publisher': issue.publisher or '',
        'isbn': issue.isbn or '',
        'conference': issue.conference or '',
        'conference_location': issue.conference_location or '',
        'conference_date': issue.conference_date or '',
        'type': article.type,
        'url': article.url or '',
        'pdf_title': article.pdf_title or '',
    }


def form(article):
    """The text an editor is opened on"""
    values = article_fields(article)
    if article.doi:
        identity = '# doi: %s (to change it, remove the article and import it again)' % article.doi
    else:
        identity = '# %s of doi:%s, with no DOI of its own' % (article.type, article.version_of)
    lines = ['# Editing %s' % article.filename,
             identity,
             '# Change the values after the colons and save.  Lines starting with #',
             '# are ignored, and unchanged fields are left alone.',
             '']
    for name, description in FIELDS:
        if description:
            lines.append('# %s: %s' % (name, description))
        lines.append('%s: %s' % (name, values[name]))
    return '\n'.join(lines) + '\n'


def _field(name):
    name = name.strip().lower().replace(' ', '_')
    name = SYNONYMS.get(name, name)
    if name not in NAMES:
        raise EditError("'%s' is not a field; the fields are %s" % (name, ', '.join(NAMES)))
    return name


def parse_form(text):
    """{field: value} from an edited form"""
    values = {}
    for n, line in enumerate(text.splitlines(), 1):
        if line.strip() == '' or line.lstrip().startswith('#'):
            continue
        name, sep, value = line.partition(':')
        if not sep:
            raise EditError("line %d, '%s', is not 'field: value'" % (n, line.strip()))
        values[_field(name)] = value.strip()
    return values


def parse_assignments(assignments):
    """{field: value} from command line 'field=value' arguments"""
    values = {}
    for assignment in assignments:
        name, sep, value = assignment.partition('=')
        if not sep:
            raise EditError("'%s' is not 'field=value'" % assignment)
        values[_field(name)] = value.strip()
    return values


def changes(article, values):
    """
    The fields whose values differ from the article's, checked: {field:
    value}.  Raises EditError for a value that can't be used.
    """
    current = article_fields(article)
    changed = {name: value for name, value in values.items() if value != current[name]}
    if 'title' in changed and changed['title'] == '':
        raise EditError('the title cannot be empty')
    if 'year' in changed and not re.fullmatch(r'\d{4}', changed['year']):
        raise EditError("year '%s' is not a four digit year" % changed['year'])
    if 'type' in changed and article.type in (xlstore.PREPRINT, xlstore.MANUSCRIPT):
        raise EditError("a %s keeps its type; import the published paper as its own entry"
                        % article.type)
    if 'type' in changed and changed['type'] not in TYPES:
        raise EditError("type '%s' is not one of %s" % (changed['type'], ', '.join(TYPES)))
    if 'venue' in changed and changed['venue'] == '':
        raise EditError('the venue cannot be empty')
    for name in ('authors', 'editors'):
        if name in changed:
            parse_people(changed[name])
    return changed


def apply(store, settings, article, changed):
    """
    Applies checked changes from changes() and renames the PDFs whose names
    change.  Returns messages saying what was done.
    """
    messages = []
    if 'title' in changed:
        article.title = changed['title']
    if 'url' in changed:
        article.url = changed['url']
    if 'pdf_title' in changed:
        article.pdf_title = changed['pdf_title'] or None
    if 'type' in changed:
        article.type = changed['type']
    if 'pages' in changed:
        article.first_page, article.last_page = parse_pages(changed['pages'])
    # Load both lists, so that both are written back
    authors, editors = list(article.authors), list(article.editors)
    article._authors = parse_people(changed['authors']) if 'authors' in changed else authors
    article._editors = parse_people(changed['editors']) if 'editors' in changed else editors
    if 'year' in changed:
        set_year(article, changed['year'])

    journal = article.issue.journal
    with store.db.transaction():
        _store_changes(store, article, changed, messages)
    messages.append('Changed %s' % ', '.join(n for n in NAMES if n in changed))

    # Names come from authors, year and the journal's abbreviation
    if any(f in changed for f in JOURNAL_FIELDS):
        renamed = [a for i in store.get_issue_from_journal(journal) for a in store.get_article_from_issue(i)]
    elif any(f in changed for f in FILENAME_FIELDS):
        renamed = [article]
    else:
        renamed = []
    for a in renamed:
        message = rename(store, settings, a)
        if message:
            messages.append(message)
    return messages


def _store_changes(store, article, changed, messages):
    """Saves the changes: all of them, or, if any fails, none"""
    old_issue = article.issue
    journal = old_issue.journal
    if any(f in changed for f in JOURNAL_FIELDS):
        journal.title = changed.get('venue', journal.title)
        journal.abbreviation = changed.get('abbreviation', journal.abbreviation)
        store.store_journal(journal)
        messages.append("Changed the venue '%s' for all its entries" % journal.title)
    if any(f in changed for f in ISSUE_KEY_FIELDS):
        article.issue = moved_issue(old_issue, changed)
    elif any(f in changed for f in ISSUE_FIELDS):
        for name in ISSUE_FIELDS:
            setattr(old_issue, name, changed.get(name, getattr(old_issue, name)))
        if len(store.get_article_from_issue(old_issue)) > 1:
            messages.append('Changed %s for every article in the same book or volume'
                            % ', '.join(f for f in ISSUE_FIELDS if f in changed))
    store.store_article(article)
    # The old issue may now be empty, and edited people unused
    store.db.del_orphan_issue()
    store.db.del_orphan_author()


def set_year(article, year):
    """Sets the year of each of the article's own publication dates"""
    publications = article.publications
    if 'print' not in publications:
        # The print year is the one used, from the article or its issue
        publications['print'] = xlstore.Publication('print', year, '', '')
    for publication in publications.values():
        publication.year = year
    article._publications = dict(publications)


def moved_issue(old, changed):
    """The issue an article moves to: the old one with the changed values"""
    issue = xlstore.Issue(changed.get('volume', old.volume), changed.get('issue', old.issue),
                          title=changed.get('book_title', old.title),
                          **{name: changed.get(name, getattr(old, name)) for name in ISSUE_FIELDS})
    issue.journal = old.journal
    for p in old.publications.values():
        issue.add_publication(xlstore.Publication(p.media_type, p.year, p.month, p.day))
    return issue


def rename(store, settings, article):
    """Renames an article's PDF to the name format_filename now gives it"""
    old = article.filename
    if xlstore.NO_DOI + '-' in (old or '') and not article.doi:
        # An entry without a DOI keeps the name it was given at import
        return None
    new = settings.format_filename(xlstore.FilenameView(article)) + os.path.splitext(old)[1]
    if new == old:
        return None
    src = os.path.join(settings.doc_dir, old)
    dst = os.path.join(settings.doc_dir, new)
    if os.path.exists(dst):
        LOG.warning('Not renaming %s: %s exists', old, new)
        return "Not renamed %s, as %s already exists" % (old, new)
    os.rename(src, dst)
    article.filename = new
    store.store_article(article)
    return 'Renamed %s to %s' % (old, new)
