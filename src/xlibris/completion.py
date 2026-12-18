"""
Completion for bash and zsh, worked out by xlibris itself.

The shell scripts (`xlibris completion bash` or `zsh` prints them) are
small: on Tab they run `xlibris _complete`, which reads the command line
being typed against xlibris's own argument parser, so completion always
matches the xlibris installed.  It offers the commands and options, the
choices of options that have them, and from the library: tags, the stored
names of entries, people, and journals.  Where a PDF, file or folder is
wanted, it tells the shell to complete one.

What each argument completes to is in ARGUMENTS, by command and
destination, and failing that DESTINATIONS, by destination alone; a test
checks that every argument that takes a value has a kind.
"""
import argparse
import os
import sqlite3
import sys

# Kinds of value: the shell completes files and folders itself
PDF = 'pdf'
FILE = 'file'
DIR = 'dir'
NONE = 'none'
# From the library
TAGS = 'tags'
ENTRIES = 'entries'
NODOI = 'nodoi'
PEOPLE = 'people'
JOURNALS = 'journals'
FIELDS = 'fields'

# (command, destination): kind
ARGUMENTS = {
    ('import', 'source'): PDF,
    ('import', 'container'): JOURNALS,
    ('alias', 'names'): PEOPLE,
    ('rename', 'person'): PEOPLE,
    ('different', 'names'): PEOPLE,
    ('assign', 'file'): ENTRIES,
    ('assign', 'name'): PEOPLE,
    ('assign', 'person'): PEOPLE,
    ('authors', 'query'): PEOPLE,
    ('tag', 'tag'): TAGS,
    ('untag', 'tag'): TAGS,
    ('edit', 'fields'): FIELDS,
    ('search', 'authors'): PEOPLE,
    ('search', 'journals'): JOURNALS,
    ('no-doi-expected', 'source'): NODOI,
    ('set-doi', 'source'): NODOI,
    ('merge', 'keep'): ENTRIES,
    ('merge', 'drop'): ENTRIES,
    ('mount', 'mountpoint'): DIR,
    ('unmount', 'mountpoint'): DIR,
    ('watch', 'directory'): DIR,
}
# destination: kind, for any command
DESTINATIONS = {
    'tags': TAGS,
    'source': ENTRIES,
    'rc': FILE,
    'mountpoint': DIR,
    # What is typed: nothing to offer
    'doi': NONE, 'title': NONE, 'year': NONE, 'publisher': NONE, 'place': NONE, 'date': NONE,
    'volume': NONE, 'issue': NONE, 'pages': NONE, 'ids': NONE, 'url': NONE, 'urls': NONE,
    'supplement_of': NONE, 'manuscript_of': NONE, 'pdf_title': NONE, 'title_match': NONE,
    'author_match': NONE, 'check_pages': NONE, 'authors': NONE, 'new_name': NONE, 'query': NONE,
    'limit': NONE, 'per_paper': NONE, 'find': NONE, 'note': NONE, 'bibtexkey': NONE,
    'options': NONE,
}

# The characters bash breaks a word at for completion, unless told otherwise
WORDBREAKS = '"\'><=;|&(:'


def kind_of(command, action):
    """What an argument completes to"""
    if action.choices and not isinstance(action, argparse._SubParsersAction):
        return 'choices'
    found = ARGUMENTS.get((command, action.dest))
    if found is None:
        found = DESTINATIONS.get(action.dest)
    return found


def takes_value(action):
    return action.nargs != 0


# Reading what was typed

def split(text, wordbreaks=WORDBREAKS):
    """
    The words of a command line as the shell would read them, the last
    perhaps unfinished: [(value, cut)], value without its quotes and
    escapes, and cut the length of the value before the last character
    bash breaks a word at (0 when none).  A line ending in a space has an
    empty last word.
    """
    words = []
    value, cut, started, quote = '', 0, False, None
    i = 0
    while i < len(text):
        c = text[i]
        if quote:
            if c == quote:
                quote = None
            elif c == '\\' and quote == '"' and i + 1 < len(text) and text[i + 1] in '"\\$`':
                i += 1
                value += text[i]
            else:
                value += c
        elif c == '\\':
            if i + 1 < len(text):
                i += 1
                value += text[i]
            started = True
        elif c in '\'"':
            quote = c
            started = True
        elif c.isspace():
            if started:
                words.append((value, cut))
            value, cut, started = '', 0, False
        else:
            value += c
            started = True
            if c in wordbreaks:
                cut = len(value)
        i += 1
    words.append((value, cut))
    return words


def dequote(word):
    """A word as typed, without its quotes and escapes"""
    return split(word, '')[0][0] if word else ''


# What to offer

class Offer(object):
    """
    What to complete: kind is 'words', or PDF, FILE, DIR or NONE for the
    shell to do; words are (value, description); equals is the text
    before '=' that is already typed, as in --tag=
    """
    def __init__(self, kind, words=(), equals='', space=True):
        self.kind = kind
        self.words = list(words)
        self.equals = equals
        self.space = space


def _subparsers(parser):
    return next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))


def _options(parser):
    found = {}
    for action in parser._actions:
        for name in action.option_strings:
            found[name] = action
    return found


def _described_options(parser, used):
    words = []
    for action in parser._actions:
        if action.help == argparse.SUPPRESS:
            continue
        if any(n in used for n in action.option_strings) and not isinstance(action, argparse._AppendAction):
            continue
        for name in action.option_strings:
            words.append((name, _help(action)))
    return words


def _help(action):
    text = (action.help or '').split('.  ')[0].split('; ')[0]
    return ' '.join(text.split())[:70]


def offer(parser, words, current, library=None):
    """
    What to offer for the word being typed, current, after words: the
    words typed before it, without quotes, program name left out
    """
    library = library or Library(_rc(words))
    sub = _subparsers(parser)
    top = _options(parser)
    i = 0
    # Options before the command
    while i < len(words) and words[i].startswith('-'):
        action = top.get(words[i].partition('=')[0])
        if action is not None and takes_value(action) and '=' not in words[i]:
            if i == len(words) - 1:
                # Its value is being typed
                return _values(None, action, current, library)
            i += 2
        else:
            i += 1
    if i >= len(words):
        if current.startswith('-'):
            return Offer('words', _described_options(parser, words))
        commands = [(a.dest, a.help or '') for a in sub._choices_actions]
        return Offer('words', commands)
    command = words[i]
    subparser = sub.choices.get(command)
    if subparser is None:
        return Offer(NONE)
    command = _command_name(sub, subparser)
    rest = words[i + 1:]
    options = _options(subparser)
    positional = [a for a in subparser._actions if not a.option_strings]
    count, waiting, only_positional, used = 0, None, False, []
    for word in rest:
        if waiting is not None:
            waiting = None
            continue
        if word == '--' and not only_positional:
            only_positional = True
        elif word.startswith('-') and len(word) > 1 and not only_positional:
            name, eq, _ = word.partition('=')
            used.append(name)
            action = options.get(name)
            if action is not None and takes_value(action) and not eq:
                waiting = action
        else:
            count += 1
    if waiting is not None:
        return _values(command, waiting, current, library)
    if not only_positional and current.startswith('--') and '=' in current:
        name, _, value = current.partition('=')
        action = options.get(name)
        if action is None or not takes_value(action):
            return Offer(NONE)
        found = _values(command, action, value, library)
        found.equals = name + '='
        return found
    if not only_positional and current.startswith('-'):
        return Offer('words', _described_options(subparser, used))
    action = _positional(positional, count)
    if action is None:
        return Offer('words', _described_options(subparser, used))
    return _values(command, action, current, library)


def _command_name(sub, subparser):
    for name, parser in sub.choices.items():
        if parser is subparser:
            return name
    return None


def _positional(positional, count):
    """The positional argument the count-th (from 0) positional word is for"""
    for action in positional:
        if action.nargs in (None, '?') or isinstance(action.nargs, int):
            slots = action.nargs if isinstance(action.nargs, int) else 1
            if count < slots:
                return action
            count -= slots
        else:
            return action
    return None


def _values(command, action, current, library):
    kind = kind_of(command, action)
    if kind == 'choices':
        return Offer('words', [(str(c), '') for c in action.choices])
    if kind in (PDF, FILE, DIR, NONE) or kind is None:
        return Offer(kind or NONE)
    if kind in (ENTRIES, NODOI) and (current.startswith(('/', '.', '~')) or '/' in current):
        # A path, as to a file in the mount
        return Offer(PDF)
    if kind == FIELDS:
        return _fields(current)
    if kind == PEOPLE and command == 'assign' and action.dest == 'person':
        return Offer('words', [('new', 'a new person of that name')] + library.people(current))
    return Offer('words', getattr(library, kind)(current))


def _fields(current):
    from . import edit as xedit
    name, eq, _ = current.partition('=')
    if eq:
        if name == 'type':
            return Offer('words', [(t, '') for t in xedit.TYPES], equals='type=')
        return Offer(NONE)
    return Offer('words', [(n + '=', d[:70]) for n, d in xedit.FIELDS], space=False)


def _rc(words):
    for i, word in enumerate(words):
        if word == '--rc' and i + 1 < len(words):
            return os.path.expanduser(words[i + 1])
        if word.startswith('--rc='):
            return os.path.expanduser(word[5:])
    return os.path.expanduser(os.path.join('~', '.xlibrisrc.py'))


class Library(object):
    """The values the library holds, read from its database without changing it"""
    def __init__(self, rc, db_file=None):
        self.rc = rc
        self.db_file = db_file
        self._db = None

    def _rows(self, sql):
        try:
            if self._db is None:
                if self.db_file is None:
                    from . import settings as xsettings
                    self.db_file = xsettings.get_settings(self.rc).db_file
                self._db = sqlite3.connect('file:%s?mode=ro' % self.db_file, uri=True)
            return self._db.execute(sql).fetchall()
        except Exception:
            return []

    def tags(self, current=''):
        return [(name, '%d' % n) for name, n in self._rows(
            'SELECT t.name, count(a.article_id) FROM tag t LEFT JOIN article_tag a ON a.tag_id=t.id '
            'GROUP BY t.id ORDER BY t.name')]

    def entries(self, current=''):
        return [(f, '') for (f,) in self._rows(
            'SELECT filename FROM article WHERE filename IS NOT NULL ORDER BY filename')]

    def nodoi(self, current=''):
        return [(f, '') for (f,) in self._rows(
            'SELECT filename FROM article WHERE filename IS NOT NULL AND doi IS NULL ORDER BY filename')]

    def journals(self, current=''):
        return [(t, '') for (t,) in self._rows('SELECT title FROM journal WHERE title IS NOT NULL ORDER BY title')]

    def people(self, current=''):
        rows = self._rows('SELECT id, surname, given_name FROM author WHERE alias_to IS NULL '
                          'ORDER BY surname, given_name')
        if current.startswith('#'):
            return [('#%d' % i, _name(s, g)) for i, s, g in rows]
        names = {}
        for i, s, g in rows:
            names.setdefault(_name(s, g), []).append(i)
        return [(n, ', '.join('#%d' % i for i in ids)) for n, ids in names.items()]


def _name(surname, given):
    return '%s, %s' % (surname, given) if given else (surname or '')


# Answering the shell

def for_bash(parser, line, point, wordbreaks=WORDBREAKS, library=None):
    """
    Lines for the bash script: the kind, then, for words, each word that
    starts with what is typed, without the part before the last character
    bash breaks a word at, which bash keeps
    """
    try:
        point = int(point)
    except ValueError:
        point = len(line)
    words = split(line[:point], wordbreaks)
    typed = [w for w, _ in words[1:-1]]
    current, cut = words[-1]
    found = offer(parser, typed, current, library)
    kind = found.kind if found.space else 'words-nospace'
    if found.kind != 'words':
        return [found.kind]
    if found.equals:
        # --tag=x: bash breaks the word at '='
        current = current[len(found.equals):]
        cut = max(0, cut - len(found.equals))
    return [kind] + [w[cut:] for w, _ in found.words if w.startswith(current)]


def for_zsh(parser, current_index, words, library=None):
    """
    Lines for the zsh script: the kind, ' eq' after it when the text to
    '=' is typed already, then each word and its description, by a tab
    """
    words = [dequote(w) for w in words]
    try:
        n = int(current_index) - 1
    except ValueError:
        n = len(words) - 1
    typed, current = words[1:n], words[n] if n < len(words) else ''
    found = offer(parser, typed, current, library)
    kind = found.kind if found.space else 'words-nospace'
    head = kind + (' eq' if found.equals else '')
    if found.kind != 'words':
        return [head]
    return [head] + ['%s\t%s' % (w, d) if d else w for w, d in found.words]


def main(parser, argv, out=None):
    """xlibris _complete bash LINE POINT [WORDBREAKS], or zsh CURRENT WORD..."""
    out = out or sys.stdout
    if argv[:1] == ['bash'] and len(argv) >= 3:
        lines = for_bash(parser, argv[1], argv[2], argv[3] if len(argv) > 3 else WORDBREAKS)
    elif argv[:1] == ['zsh'] and len(argv) >= 2:
        lines = for_zsh(parser, argv[1], argv[2:])
    else:
        return 2
    out.write('\n'.join(lines) + '\n')
    return 0


BASH = r'''# bash completion for xlibris: the candidates come from xlibris itself
# (xlibris completion bash prints this), so they follow the version installed.
_xlibris() {
    local IFS=$'\n' kind cur=${COMP_WORDS[COMP_CWORD]}
    local -a found
    found=($(xlibris _complete bash "$COMP_LINE" "$COMP_POINT" "$COMP_WORDBREAKS" 2>/dev/null)) || return 0
    kind=${found[0]}
    case $kind in
        pdf)
            compopt -o filenames 2>/dev/null
            COMPREPLY=($(compgen -d -- "$cur") $(compgen -f -X '!*.[pP][dD][fF]' -- "$cur")) ;;
        file)
            compopt -o filenames 2>/dev/null
            COMPREPLY=($(compgen -f -- "$cur")) ;;
        dir)
            compopt -o filenames 2>/dev/null
            COMPREPLY=($(compgen -d -- "$cur")) ;;
        words)
            # Quoted by readline, as file names are
            compopt -o filenames 2>/dev/null
            COMPREPLY=("${found[@]:1}") ;;
        words-nospace)
            # name= for edit: plain words, the '=' left unquoted
            compopt -o nospace 2>/dev/null
            COMPREPLY=("${found[@]:1}") ;;
        *)
            COMPREPLY=() ;;
    esac
}
complete -F _xlibris xlibris
'''

ZSH = r'''#compdef xlibris
# zsh completion for xlibris: the candidates come from xlibris itself
# (xlibris completion zsh prints this), so they follow the version installed.
_xlibris() {
    local -a found values shown
    local kind line
    found=("${(@f)$(xlibris _complete zsh $CURRENT "${words[@]}" 2>/dev/null)}")
    kind=${found[1]}
    found=("${(@)found[2,-1]}")
    if [[ $kind == *' eq' ]]; then
        compset -P '*='
        kind=${kind% eq}
    fi
    case $kind in
        pdf) _files -g '*.(pdf|PDF)' ;;
        file) _files ;;
        dir) _files -/ ;;
        words|words-nospace)
            for line in "${found[@]}"; do
                [[ -z $line ]] && continue
                values+=("${line%%$'\t'*}")
                if [[ $line == *$'\t'* ]]; then
                    shown+=("${line%%$'\t'*}  -- ${line#*$'\t'}")
                else
                    shown+=("$line")
                fi
            done
            (( ${#values} )) || return 1
            if [[ $kind == words-nospace ]]; then
                compadd -S '' -l -d shown -a values
            else
                compadd -l -d shown -a values
            fi ;;
        *) return 1 ;;
    esac
}
if [[ ${zsh_eval_context[-1]} == loadautofunc ]]; then
    _xlibris "$@"
else
    compdef _xlibris xlibris
fi
'''

SCRIPTS = {'bash': BASH, 'zsh': ZSH}
