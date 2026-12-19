"""
Authors as people.  An author row is a person, or a spelling of one
(alias_to names the person).  Two people may share a name; a person is
named canonically by '#id', the id of their row, or by their ORCID.

ORCIDs come from the records of a person's own papers, never from a
search by name: CrossRef's and DataCite's, or OpenAlex's, whose links
between papers and people are its own inference, so a publisher's or
DataCite's ORCID is preferred to it (ORCID_SOURCES).

Each paper's author is placed with a person (see
XLibrisStore.place_author), and how is kept (PLACED_BY), so that what was
guessed can be listed and what the operator decided is never undone.
"""
import re
import unicodedata

# Where an ORCID came from, most trusted first: orcid.org's own word that
# a deprecated ORCID is now another (xlibris orcid --check --fix)
ORCID_SOURCES = ('orcid.org', 'crossref', 'datacite', 'doi.org', 'openalex')

# How a paper's author was placed with a person
PLACED_BY = {
    'orcid': "the record gives the person's ORCID",
    'name': 'the only person of that name',
    'new': 'nobody of that name was in the library',
    'coauthors': 'of the people of that name, the one who has published with its other authors',
    'guess': 'of the people of that name, the one with most papers: a guess',
    'operator': 'the operator assigned it',
    'similar': 'a typed name: the only person whose name may be it (the same surname, given names that agree)',
}

_ORCID = re.compile(r'(\d{4})-?(\d{4})-?(\d{4})-?(\d{3}[\dXx])')


def normalize_orcid(value):
    """An ORCID as '0000-0002-1825-0097', from that or its URL; None if it isn't one"""
    m = _ORCID.search(value or '')
    if not m:
        return None
    orcid = '-'.join(m.groups()).upper()
    return orcid if _checksum_ok(orcid) else None


def _checksum_ok(orcid):
    """ISO 7064 11,2, as ORCID's last character is"""
    digits = orcid.replace('-', '')
    total = 0
    for c in digits[:-1]:
        total = (total + int(c)) * 2
    check = (12 - total % 11) % 11
    return digits[-1] == ('X' if check == 10 else str(check))


def source_rank(source):
    """Lower is more trusted; an unknown source least"""
    return ORCID_SOURCES.index(source) if source in ORCID_SOURCES else len(ORCID_SOURCES)


# Umlauts as German writes them out: Müller and Mueller are one name
_SPELLED_OUT = str.maketrans({'ä': 'ae', 'ö': 'oe', 'ü': 'ue', 'Ä': 'Ae', 'Ö': 'Oe', 'Ü': 'Ue', 'ß': 'ss'})


def fold(text):
    """Lower case, without accents or anything but letters and spaces"""
    text = unicodedata.normalize('NFKD', text or '')
    text = ''.join(c for c in text if not unicodedata.combining(c)).lower()
    return re.sub(r'[^a-z ]+', ' ', text)


def surname_keys(surname):
    """
    A surname as it is compared: folded (fold) and run together, with its
    umlauts dropped to their letter (Rupke) and written out (Ruepke), so
    that Rüpke is either, and Ruepke and Rupke aren't one
    """
    return {''.join(fold(surname).split()), ''.join(fold((surname or '').translate(_SPELLED_OUT)).split())}


def given_parts(given_name, spelled_out=False):
    """
    A given name's parts, as words or initials: 'Dave A.' -> ['dave', 'a'].
    Capitals run together, as some records give initials ('PJ'), are
    initials each.  spelled_out: umlauts written out (Jörg as joerg).
    """
    parts = []
    given_name = (given_name or '').translate(_SPELLED_OUT) if spelled_out else given_name
    text = unicodedata.normalize('NFKD', given_name or '')
    text = ''.join(c for c in text if not unicodedata.combining(c))
    for word in re.findall(r'[A-Za-z]+', text):
        if word.isupper() and 2 <= len(word) <= 3:
            parts.extend(word.lower())
        else:
            parts.append(word.lower())
    return parts


def given_names_agree(a, b):
    """
    Whether two given names may be one person's: each part of the shorter
    agrees with the other's in turn, a word with the same word, an initial
    with a word starting with it.  'Dave A.' and 'D. A.' agree, 'Paul J.'
    and 'P.' agree, 'Paul' and 'Peter' don't.  An empty given name agrees
    with none, as it says too little.  Umlauts may be written out: Jörg and
    Joerg agree.
    """
    return any(_parts_agree(given_parts(a, s), given_parts(b, s)) for s in (False, True))


def _parts_agree(pa, pb):
    if not pa or not pb:
        return False
    for x, y in zip(pa, pb):
        if len(x) > 1 and len(y) > 1:
            if x != y:
                return False
        elif x[0] != y[0]:
            return False
    return True


def written_key(given, surname):
    """
    A name as it is written, without case, accents, or anything but
    letters: 'Van Der Lee, Suzan' and 'van der Lee, Suzan', or 'D. W.' and
    'D.W.', are one name written differently
    """
    return ''.join(fold(surname).split()), ''.join(fold(given).split())


def papers_of(store, person_id, n=2):
    """(how many papers a person has, the stored names of the first n)"""
    ids = sorted({l['article_id'] for r in store.person_rows(person_id)
                  for l in store.db.get_author_links(author_id=r)})
    names = [a.filename for a in (store.get_article(i) for i in ids[:n]) if a is not None]
    return len(ids), names


def same_surname(a, b):
    return bool(surname_keys(a) & surname_keys(b))


# The operator's decisions, and what they look at first.  Each takes the
# store; names are given as 'Surname, Given', '#id', or an ORCID.

class AuthorError(Exception):
    pass


def handle(store, person_id):
    """'#412 Tackley, Paul J.': how a person is named in xlibris's messages"""
    row = store.db.get_author(person_id)
    name = '%s, %s' % (row['surname'], row['given_name']) if row['given_name'] else row['surname']
    return '#%d %s' % (person_id, name)


def rows_named(store, text):
    """
    The rows a name, '#id' or ORCID gives: an exact name first, else the
    same name in any case and without accents
    """
    text = (text or '').strip()
    # '#12', or the mount's 'Quill, Dana #12'
    m = re.fullmatch(r'(?:.*\s)?#(\d+)', text)
    if m:
        row = store.db.get_author(int(m.group(1)))
        return [row] if row is not None else []
    orcid = normalize_orcid(text) if re.search(r'\d{4}-?\d{4}', text) else None
    if orcid:
        row = store.db.get_author_by_orcid(orcid)
        return [row] if row is not None else []
    surname, _, given = text.partition(',')
    surname, given = surname.strip(), given.strip()
    rows = store.db.get_authors_by_name(given, surname)
    if rows:
        return rows
    key = (' '.join(fold(surname).split()), ' '.join(fold(given).split()))
    return [r for r in store.db.get_all_author()
            if (' '.join(fold(r['surname']).split()), ' '.join(fold(r['given_name']).split())) == key]


def people_named(store, text):
    """The people a name, '#id' or ORCID gives, as person ids, without repeats"""
    found = []
    for row in rows_named(store, text):
        pid = store.person_id(row['id'])
        if pid not in found:
            found.append(pid)
    return found


def one_person(store, text):
    """The one person a name gives; AuthorError naming the candidates if it gives none or several"""
    found = people_named(store, text)
    if not found:
        raise AuthorError('no author %s' % text)
    if len(found) > 1:
        raise AuthorError('%s is %d people: %s.  Give one by its #id.'
                          % (text, len(found), '; '.join('%s (%d papers)' % (handle(store, p), store.paper_count(p))
                                                         for p in found)))
    return found[0]


def coauthored(store, a, b):
    """Whether two people are authors of one paper, and so different people"""
    rows_a, rows_b = store.person_rows(a), store.person_rows(b)
    papers = lambda rows: {(l['article_id'], l['role']) for r in rows for l in store.db.get_author_links(r)}
    return bool(papers(rows_a) & papers(rows_b))


def why_different(store, a, b):
    """Why two people can't be one, or None"""
    ra, rb = store.db.get_author(a), store.db.get_author(b)
    if ra['orcid'] and rb['orcid'] and ra['orcid'] != rb['orcid']:
        return 'they have different ORCIDs, %s and %s' % (ra['orcid'], rb['orcid'])
    if store.db.is_distinct(a, b):
        return 'you affirmed they are different people (xlibris different --undo withdraws that)'
    if coauthored(store, a, b):
        return 'they are authors of the same paper'
    return None


def alias(store, sources, dest):
    """
    Makes each source a spelling of dest, a person.  Their papers stay
    linked to the source's row, so alias_undo separates it again exactly.
    An ORCID moves to dest.  Returns what was done, as lines.
    """
    target = one_person(store, dest)
    done = []
    for source in sources:
        pid = one_person(store, source)
        if pid == target:
            done.append('%s is already %s' % (source, handle(store, target)))
            continue
        why = why_different(store, pid, target)
        if why:
            raise AuthorError('%s and %s were not joined: %s' % (handle(store, pid), handle(store, target), why))
        row, trow = store.db.get_author(pid), store.db.get_author(target)
        if row['orcid'] and not trow['orcid']:
            store.db.set_author_orcid(pid, None, None)
            store.db.set_author_orcid(target, row['orcid'], row['orcid_source'])
        elif row['orcid']:
            store.db.set_author_orcid(pid, None, None)
        name = handle(store, pid)
        store.db.alias_author(pid, target)
        done.append('%s is now a spelling of %s' % (name, handle(store, target)))
    return done


def alias_undo(store, names):
    """
    Makes spellings their own people again, with the papers filed under
    them.  An xlibris before schema 6 moved a spelling's papers to the
    person when it was joined: those stay with the person.
    """
    done = []
    for text in names:
        rows = [r for r in rows_named(store, text) if r['alias_to'] not in (None, '')]
        if not rows:
            raise AuthorError('%s is not a spelling of anyone' % text)
        if len(rows) > 1:
            raise AuthorError('%s is a spelling of %d people: %s.  Give one by its #id.'
                              % (text, len(rows), '; '.join('#%d, of %s' % (r['id'], handle(store, r['alias_to']))
                                                            for r in rows)))
        row = rows[0]
        person = handle(store, row['alias_to'])
        store.db.unalias_author(row['id'])
        n = store.db.count_author_articles(row['id'])
        done.append('%s is its own person again, with %d paper%s%s' % (
            handle(store, row['id']), n, '' if n == 1 else 's',
            '' if n else ': an older xlibris moved its papers to %s when it was joined' % person))
    return done


def different(store, names, when):
    """Affirms that the people named are different, pairwise"""
    people = [one_person(store, n) for n in names]
    if len(set(people)) < len(people):
        raise AuthorError('two of the names are the same person')
    done = []
    for i, a in enumerate(people):
        for b in people[i + 1:]:
            store.db.add_distinct(a, b, when)
            done.append('%s and %s are different people' % (handle(store, a), handle(store, b)))
    return done


def different_undo(store, names):
    people = [one_person(store, n) for n in names]
    done = []
    for i, a in enumerate(people):
        for b in people[i + 1:]:
            if store.db.is_distinct(a, b):
                store.db.del_distinct(a, b)
                done.append('%s and %s may be one person again' % (handle(store, a), handle(store, b)))
    if not done:
        raise AuthorError('those were not affirmed different')
    return done


def assign(store, article, name, target):
    """
    Moves one of a paper's authors or editors, named as listed for the
    paper or by #id, to person target, '#id', or 'new' for a new person of
    the same name.  Recorded as the operator's, so nothing undoes it.
    """
    links = store.db.get_article_links(article.id)
    wanted = set(people_named(store, name))
    matching = [l for l in links if store.person_id(l['author_id']) in wanted]
    if not matching:
        raise AuthorError('%s is not an author of %s' % (name, article.filename))
    if len(matching) > 1:
        raise AuthorError('%s is more than one author of %s: give one by its #id' % (name, article.filename))
    link = matching[0]
    row = store.db.get_author(link['author_id'])
    if target.strip().lower() in ('new', '#new'):
        new_id = store.db.add_author(row['given_name'], row['surname'])
        person = new_id
    else:
        person = one_person(store, target)
        on_paper = {store.person_id(l['author_id']) for l in links if l['role'] == link['role']}
        if person in on_paper and person != store.person_id(link['author_id']):
            raise AuthorError('%s is already an author of %s' % (handle(store, person), article.filename))
        new_id = store.row_for_spelling(person, row['given_name'], row['surname'])
    before = handle(store, store.person_id(link['author_id']))
    store.db.set_link_author(article.id, link['role'], link['author_position'], new_id, 'operator')
    store.db.del_orphan_author()
    return ['%s of %s is now %s (was %s)' % (link['role'], article.filename, handle(store, person), before)]


def rename(store, name, new_name):
    """
    Names a person new_name, 'Surname, Given'.  Their papers keep the name
    they printed: those linked to the person's own row move to a spelling
    of the old name, and a spelling of the new name, if there is one,
    becomes the person's own row again.  Renaming back undoes it.
    Returns what was done, as lines.
    """
    pid = one_person(store, name)
    surname, _, given = (new_name or '').partition(',')
    surname, given = surname.strip(), given.strip()
    if not surname:
        raise AuthorError("%r has no surname: give it as 'Surname, Given'" % new_name)
    row = store.db.get_author(pid)
    old = (row['given_name'] or '', row['surname'] or '')
    if (given, surname) == old:
        return ['%s is already named so' % handle(store, pid)]
    was = handle(store, pid)
    spellings = store.db.get_spellings(pid)
    named = lambda g, s: [r for r in spellings if ((r['given_name'] or ''), (r['surname'] or '')) == (g, s)]
    if store.db.count_author_articles(pid):
        keep = named(*old)
        keep_id = keep[0]['id'] if keep else store.db.add_author(old[0], old[1], alias_to=pid)
        store.db.move_author_links(pid, keep_id)
    store.db.set_author_name(pid, given, surname)
    for r in named(given, surname):
        store.db.move_author_links(r['id'], pid)
        store.db.del_author(r['id'])
    back = '%s, %s' % (old[1], old[0]) if old[0] else old[1]
    return ['%s is now %s; their papers keep the names they printed (xlibris rename #%d %s '
            'names them back)' % (was, handle(store, pid), pid, _quote(back))]


def _quote(text):
    import shlex
    return shlex.quote(text)


# Comparing a name an ORCID record gives with the library's



def _words(text, spelled_out):
    """A name's words, folded; umlauts written out (ü as ue) if spelled_out"""
    text = (text or '').translate(_SPELLED_OUT) if spelled_out else text
    return set(fold(text).split())


def _surname_like(a, b):
    """Whether two surnames' words may be one: one has all the other's"""
    return bool(a) and bool(b) and (a <= b or b <= a)


def record_name(given, family, spellings):
    """
    How an ORCID record names a person, (given, family), with the two
    read the other way round when its owner put them in each other's
    fields: its given name is one of the person's surnames, and its
    family name is none of them.  spellings: [(given, surname)].
    """
    for spelled_out in (False, True):
        surnames = [_words(s, spelled_out) for _, s in spellings]
        f = _words(family, spelled_out)
        if any(_surname_like(f, s) for s in surnames):
            return given, family
    for spelled_out in (False, True):
        surnames = [_words(s, spelled_out) for _, s in spellings]
        if any(_surname_like(_words(given, spelled_out), s) for s in surnames):
            return family, given
    return given, family


def record_names_person(given, family, spellings):
    """
    Whether an ORCID record's name may be the person's, of their
    spellings [(given, surname)]: one surname has all the other's words
    (Godoy Rubio and Rubio, Head III and Head, so Jr and III need nothing
    of their own), ignoring case, accents and
    umlauts written out (Mueller and Müller); or the person's surname is
    in the record's whole name, as when the record's fields are swapped.
    """
    for spelled_out in (False, True):
        f = _words(family, spelled_out)
        whole = f | _words(given, spelled_out)
        for sg, ss in spellings:
            s = _words(ss, spelled_out)
            if _surname_like(f, s) or (s and s <= whole) or (f and f <= s | _words(sg, spelled_out)):
                return True
    return False


def describe(store, person_id, out):
    """Writes what xlibris knows of a person: spellings, ORCID, papers, affirmations"""
    row = store.db.get_author(person_id)
    orcid = ', ORCID %s (from %s)' % (row['orcid'], row['orcid_source']) if row['orcid'] else ''
    out.write('%s%s, %d paper%s\n' % (handle(store, person_id), orcid, store.paper_count(person_id),
                                      '' if store.paper_count(person_id) == 1 else 's'))
    for s in store.db.get_spellings(person_id):
        n = store.db.count_author_articles(s['id'])
        out.write('  spelling %s, %d paper%s\n' % (handle(store, s['id']), n, '' if n == 1 else 's'))
    for d in store.db.get_distinct():
        other = d['second_id'] if d['first_id'] == person_id else d['first_id'] if d['second_id'] == person_id else None
        if other is not None:
            out.write('  different from %s (affirmed %s)\n' % (handle(store, other), d['affirmed_at'][:10]))
    guessed = [l for r in store.person_rows(person_id) for l in store.db.get_author_links(r)
               if l['placed_by'] == 'guess']
    if guessed:
        out.write('  %d paper%s placed by a guess (xlibris lint lists them)\n'
                  % (len(guessed), '' if len(guessed) == 1 else 's'))


def people_with_surname(store, surname):
    keys = surname_keys(surname)
    return sorted({store.person_id(r['id']) for r in store.db.get_all_author()
                   if surname_keys(r['surname']) & keys})


# What lint reports of authors

def similar(store, ignore_affirmed=False):
    """
    Pairs of people who may be one: the same surname, ignoring case and
    accents, with umlauts written out or not (surname_keys), and given
    names that agree (given_names_agree), in any of their spellings.  Left
    out: pairs with different ORCIDs, authors of one paper, and, unless
    ignore_affirmed, pairs affirmed different.  Returns [(a, b, affirmed)].
    """
    by_surname = {}
    for row in store.db.get_all_author():
        pid = row['id'] if row['alias_to'] in (None, '') else row['alias_to']
        for key in surname_keys(row['surname']):
            by_surname.setdefault(key, {}).setdefault(pid, set()).add(row['given_name'] or '')
    pairs = []
    seen = set()
    for people in by_surname.values():
        ids = sorted(people)
        for i, a in enumerate(ids):
            for b in ids[i + 1:]:
                # A pair may share both keys
                if (a, b) in seen:
                    continue
                seen.add((a, b))
                if not any(given_names_agree(x, y) for x in people[a] for y in people[b]):
                    continue
                ra, rb = store.db.get_author(a), store.db.get_author(b)
                if ra['orcid'] and rb['orcid'] and ra['orcid'] != rb['orcid']:
                    continue
                affirmed = store.db.is_distinct(a, b)
                if affirmed and not ignore_affirmed:
                    continue
                if coauthored(store, a, b):
                    continue
                pairs.append((a, b, affirmed))
    return pairs


def similar_person(store, given, surname, used=()):
    """
    The one person a typed name, such as an import without a DOI is given,
    may be, when nobody in the library has exactly that name: the same
    surname, ignoring case and accents (surname_keys), and given names that agree
    (given_names_agree) with one of their spellings.  None when there is no
    such person or several.  used: people already on the paper.
    """
    if not given or store.db.get_authors_by_name(given, surname):
        return None
    keys = surname_keys(surname)
    found = set()
    for row in store.db.get_all_author():
        if surname_keys(row['surname']) & keys and given_names_agree(given, row['given_name'] or ''):
            found.add(store.person_id(row['id']))
    found -= set(used)
    return found.pop() if len(found) == 1 else None


def _fullness(store, person_id):
    """How fully a person's name is written: the name an alias of a group joins them under"""
    row = store.db.get_author(person_id)
    given = row['given_name'] or ''
    return (len(re.sub(r'[^A-Za-z]', '', unicodedata.normalize('NFKD', given))),
            any(unicodedata.combining(c) for c in unicodedata.normalize('NFKD', row['surname'] or '')),
            not (row['surname'] or '').isupper(), given.count('.'), store.paper_count(person_id), -person_id)


def mount_name(store, person_id):
    """'Quill, Dana #12': a person's name and #id, as the alias command takes it"""
    row = store.db.get_author(person_id)
    name = '%s, %s' % (row['surname'], row['given_name']) if row['given_name'] else row['surname']
    return '%s #%d' % (name, person_id)


def alias_command(store, group):
    """
    The command that joins a group of people who may be one, under the
    name of the one with an ORCID, if only one has, or else the most fully
    written name; or None and why not, when two of them can't be one
    person
    """
    import shlex
    for i, a in enumerate(group):
        for b in group[i + 1:]:
            why = why_different(store, a, b)
            if why:
                return None, '%s and %s are not one person: %s' % (handle(store, a), handle(store, b), why)
    # The one with an ORCID, whose record is their own word on their name
    with_orcid = [p for p in group if store.db.get_author(p)['orcid']]
    dest = with_orcid[0] if len(with_orcid) == 1 else max(group, key=lambda p: _fullness(store, p))
    names = [mount_name(store, p) for p in group if p != dest] + [mount_name(store, dest)]
    return 'xlibris alias ' + ' '.join(shlex.quote(n) for n in names), None


def groups(pairs):
    """
    The pairs from similar joined into groups of people who may all be one,
    in order of their first id: [[id, ...]]
    """
    group_of = {}
    for a, b, _ in pairs:
        ga, gb = group_of.get(a, {a}), group_of.get(b, {b})
        if ga is not gb:
            ga |= gb
            for p in ga:
                group_of[p] = ga
    found = []
    for g in group_of.values():
        if g not in found:
            found.append(g)
    return sorted((sorted(g) for g in found), key=lambda g: g[0])


def guesses(store):
    """[(article, person id)] of papers placed with a person by a guess"""
    found = []
    for link in store.db.get_author_links(placed_by='guess'):
        article = store.get_article(link['article_id'])
        if article is not None:
            found.append((article, store.person_id(link['author_id'])))
    return found


# Filling in ORCIDs for the papers already in the library

class _Named(object):
    """A paper's author as OpenAlex is asked about them"""
    def __init__(self, surname):
        self.surname, self.orcid, self.orcid_source = surname, None, None

def backfill(store, record_for, works_for, out):
    """
    Gives the library's people the ORCIDs the records of their papers have:
    record_for(doi) gives a paper's record as an Article (one request each,
    to CrossRef, DataCite or doi.org), then works_for(dois) OpenAlex's works
    for the papers with authors still without one.  A record's author is
    matched to the paper's in the library by position and surname.  Only
    sets an ORCID where none is, or one from a less trusted source; what
    disagrees is reported, not changed.  Returns (given, conflicts).
    """
    from . import openalex
    papers = [a for a in store.get_all_article() if a.doi]
    given, conflicts = 0, []

    def offer(article, links, authors):
        nonlocal given
        for link, author in zip(links, authors):
            orcid = normalize_orcid(getattr(author, 'orcid', None))
            row = store.db.get_author(link['author_id'])
            if not orcid or not same_surname(row['surname'], author.surname):
                continue
            pid = store.person_id(row['id'])
            before = store.db.get_author(pid)['orcid']
            if store.give_orcid(pid, orcid, author.orcid_source):
                if before != orcid:
                    given += 1
                continue
            holder = store.db.get_author_by_orcid(orcid)
            if holder is not None and holder['id'] != pid:
                conflicts.append('%s: the record gives %s the ORCID %s, which is %s\'s: '
                                 'one person (xlibris alias), or a mistake in a record'
                                 % (article.filename, handle(store, pid), orcid, handle(store, holder['id'])))
            else:
                conflicts.append('%s: the record gives %s the ORCID %s, not %s'
                                 % (article.filename, handle(store, pid), orcid, before))

    def authors_of(article):
        return sorted([l for l in store.db.get_article_links(article.id) if l['role'] == 'author'],
                      key=lambda l: l['author_position'])

    for n, article in enumerate(papers, 1):
        out.write('\r%d of %d papers' % (n, len(papers)))
        out.flush()
        record = record_for(article.doi)
        if record is not None:
            # Each paper saved as it is done, so the library isn't held for the lookups
            with store.db.transaction():
                offer(article, authors_of(article), list(record.authors))
    out.write('\n')
    missing = [a for a in papers
               if any(not store.db.get_author(store.person_id(l['author_id']))['orcid'] for l in authors_of(a))]
    works = works_for([a.doi.lower() for a in missing]) if missing else {}
    for article in missing:
        work = works.get(article.doi.lower())
        if work is None:
            continue
        links = authors_of(article)
        people = [_Named(store.db.get_author(l['author_id'])['surname']) for l in links]
        openalex.orcids_from(people, work)
        with store.db.transaction():
            offer(article, links, people)
    return given, conflicts
