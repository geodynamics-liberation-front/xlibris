"""
What orcid.org says of an ORCID, from its public API
(https://pub.orcid.org), for xlibris orcid --check: whether the record is
there, whether it was deprecated in favour of another, and the name on it.
One request an ORCID, paced (client.HOST_INTERVALS).
"""
import json
import re

from . import LOG
from . import authors as xauthors
from . import client

PERSON_URL = 'https://pub.orcid.org/v3.0/%s/person'

_ORCID_IN = re.compile(r'\d{4}-\d{4}-\d{4}-\d{3}[\dX]')

# What lookup returns: (status, detail)
OK = 'ok'                    # detail: (given names, family name), either None when not public
MOVED = 'moved'              # detail: the ORCID it was deprecated in favour of
MISSING = 'missing'          # no such record
DEACTIVATED = 'deactivated'  # its owner closed it
ERROR = 'error'              # detail: what went wrong


def _other_orcid(text, orcid):
    for found in _ORCID_IN.findall(text or ''):
        if found != orcid:
            return found
    return None


def from_answer(orcid, body, final_url=None):
    """
    (status, detail) from orcid.org's answer for an ORCID: its JSON, and
    the URL it was finally given from, when a redirect was followed
    """
    moved = _other_orcid(final_url, orcid) if final_url else None
    if moved:
        return MOVED, moved
    try:
        data = json.loads(body or '')
    except ValueError:
        return ERROR, 'orcid.org sent something other than JSON'
    if not isinstance(data, dict):
        return ERROR, 'orcid.org sent something unexpected'
    if 'error-code' in data or 'response-code' in data:
        message = ' '.join(str(data.get(k) or '') for k in ('user-message', 'developer-message'))
        if 'deprecated' in message.lower():
            moved = _other_orcid(message, orcid)
            return (MOVED, moved) if moved else (ERROR, 'deprecated, for no ORCID given: %s'
                                                 % data.get('user-message'))
        if 'deactivated' in message.lower():
            return DEACTIVATED, None
        if str(data.get('response-code')) == '404':
            return MISSING, None
        return ERROR, (data.get('user-message') or data.get('developer-message') or 'an error').strip()
    name = data.get('name') or {}
    value = lambda key: ((name.get(key) or {}).get('value') or '').strip() or None
    return OK, (value('given-names'), value('family-name'))


def lookup(orcid):
    """(status, detail): what orcid.org says of an ORCID"""
    try:
        response = client.open_url(PERSON_URL % orcid, accept='application/json')
    except client.ServiceError as e:
        if e.body:
            status, detail = from_answer(orcid, e.body)
            if status != ERROR:
                return status, detail
        return ERROR, str(e)
    if response is None:
        return MISSING, None
    with response:
        body = response.read().decode('utf-8', 'replace')
        final_url = response.geturl() if hasattr(response, 'geturl') else None
    LOG.debug('orcid.org on %s: %s', orcid, body[:200])
    return from_answer(orcid, body, final_url)


def _name(given, family):
    return '%s, %s' % (family, given) if given else family


def check(store, out, lookup=None, fix=False):
    """
    Asks orcid.org about each person's ORCID.  Reported: an ORCID
    deprecated in favour of another, one with no record or a deactivated
    one, a record whose name can't be the person's (authors.
    record_names_person), and a record that names the person otherwise
    than the library does.  With fix, a deprecated ORCID is replaced by the
    one it was deprecated for, unless another person has that one, and a
    person is given the name their record gives (authors.rename): the
    record is theirs.  Returns the findings, as lines, and how many were
    fixed.
    """
    lookup = lookup or globals()['lookup']
    people = [r for r in store.db.get_all_author() if r['orcid'] and r['alias_to'] in (None, '')]
    found, fixed = [], 0
    for n, row in enumerate(people, 1):
        out.write('\r%d of %d people' % (n, len(people)))
        out.flush()
        pid, orcid = row['id'], row['orcid']
        who = xauthors.handle(store, pid)
        status, detail = lookup(orcid)
        if status == MOVED:
            holder = store.db.get_author_by_orcid(detail)
            if holder is not None and store.person_id(holder['id']) != pid:
                found.append('%s: %s is deprecated in favour of %s, which is %s\'s: one person '
                             '(xlibris alias)?' % (who, orcid, detail, xauthors.handle(store, holder['id'])))
            elif fix:
                store.db.set_author_orcid(pid, detail, 'orcid.org')
                fixed += 1
                found.append('%s: %s is deprecated in favour of %s, now theirs' % (who, orcid, detail))
            else:
                found.append('%s: %s is deprecated in favour of %s (--fix gives them it)' % (who, orcid, detail))
        elif status == MISSING:
            found.append('%s: orcid.org has no record %s' % (who, orcid))
        elif status == DEACTIVATED:
            found.append('%s: the record %s is deactivated' % (who, orcid))
        elif status == ERROR:
            found.append('%s: %s not checked: %s' % (who, orcid, detail))
        else:
            given, family = detail
            if family is None:
                continue
            spellings = [(store.db.get_author(r)['given_name'] or '', store.db.get_author(r)['surname'] or '')
                         for r in store.person_rows(pid)]
            if not xauthors.record_names_person(given, family, spellings):
                found.append('%s: the record %s is %s: not this person\'s name, so a mistake in a '
                             'paper\'s record, or a changed name' % (who, orcid, _name(given, family)))
                continue
            given, family = xauthors.record_name(given, family, spellings)
            if not given or (given, family) == spellings[0]:
                continue
            if fix:
                # Each person renamed as one change
                with store.db.transaction():
                    xauthors.rename(store, '#%d' % pid, _name(given, family))
                fixed += 1
                found.append('%s is now %s, as their ORCID record names them' % (who, _name(given, family)))
            else:
                found.append('%s: their ORCID record names them %s (--fix names them so)'
                             % (who, _name(given, family)))
    out.write('\n')
    return found, fixed
