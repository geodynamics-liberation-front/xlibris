"""Completion in bash and zsh: xlibris _complete, and the scripts that call it"""
import argparse
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from . import fixtures
from .test_agent_import import load_script, PROXY_DOI
from .test_duplicates import DuplicateTest
import xlibris.command as cmd
import xlibris.completion as completion
import xlibris.xlibris_store as xlstore

REPO = os.path.dirname(fixtures.TEST_DIR)


def parser():
    return load_script().build_parser()


class FakeLibrary(object):
    def tags(self, current=''):
        return [('cold_nose', '47'), ('coupling', '1'), ('imp', '178'), ('LINE:x', '1')]

    def entries(self, current=''):
        return [('Abers,etal-NatGeo-2017-10.1038\\ngeo2922.pdf', ''), ('Crameri-ETHZ-2013.pdf', '')]

    def nodoi(self, current=''):
        return [('Agnew-Notes-2009-nodoi-866aa8f8.pdf', '')]

    def people(self, current=''):
        return [('Becker, Thorsten W.', '#1')]

    def journals(self, current=''):
        return [('Geophysical Journal International', '')]


def words(found):
    return [w for w, _ in found.words]


class ArgumentTests(unittest.TestCase):
    def test_every_argument_that_takes_a_value_has_a_kind(self):
        p = parser()
        sub = completion._subparsers(p)
        missing = [('', a.dest) for a in p._actions
                   if completion.takes_value(a) and not isinstance(a, (argparse._SubParsersAction, argparse._HelpAction))
                   and completion.kind_of(None, a) is None]
        for name, subparser in sub.choices.items():
            command = completion._command_name(sub, subparser)
            missing += [(command, a.dest) for a in subparser._actions
                        if completion.takes_value(a) and completion.kind_of(command, a) is None]
        self.assertEqual(missing, [], 'add these to ARGUMENTS or DESTINATIONS in completion.py')

    def test_kinds_named_are_kinds_the_library_or_shell_knows(self):
        known = {completion.PDF, completion.FILE, completion.DIR, completion.NONE, completion.FIELDS}
        for kind in list(completion.ARGUMENTS.values()) + list(completion.DESTINATIONS.values()):
            self.assertTrue(kind in known or hasattr(completion.Library, kind), kind)


class SplitTests(unittest.TestCase):
    def test_words_quotes_and_escapes(self):
        self.assertEqual(completion.split('xlibris tag  a\\ b "c d" \'e\\f\' g'),
                         [('xlibris', 0), ('tag', 0), ('a b', 0), ('c d', 0), ('e\\f', 0), ('g', 0)])

    def test_a_trailing_space_starts_an_empty_word(self):
        self.assertEqual(completion.split('xlibris tag ')[-1], ('', 0))

    def test_escapes_in_double_quotes(self):
        self.assertEqual(completion.split('x "a\\"b\\\\c\\d"')[-1][0], 'a"b\\c\\d')

    def test_an_unfinished_quote(self):
        self.assertEqual(completion.split("xlibris tag 'Abers,et")[-1][0], 'Abers,et')

    def test_where_bash_breaks_a_word(self):
        self.assertEqual(completion.split('xlibris import --tag=co')[-1], ('--tag=co', 6))
        self.assertEqual(completion.split('xlibris tag x LINE:')[-1], ('LINE:', 5))
        # Escaped, it doesn't break
        self.assertEqual(completion.split('xlibris tag x a\\:b')[-1], ('a:b', 0))


class OfferTests(unittest.TestCase):
    def offer(self, line):
        *typed, current = [w for w, _ in completion.split(line)][1:]
        return completion.offer(parser(), typed, current, FakeLibrary())

    def test_commands_with_their_help(self):
        found = self.offer('xlibris ')
        self.assertEqual(found.kind, 'words')
        self.assertIn(('tag', parser()._subparsers._group_actions[0].choices['tag'].description or
                       dict(found.words)['tag']), found.words)
        self.assertIn('wanted', words(found))
        self.assertNotIn('umount', words(found))
        self.assertNotIn('_complete', words(found))

    def test_options_before_the_command(self):
        self.assertIn('--rc', words(self.offer('xlibris -')))
        # Hidden
        self.assertNotIn('--test', words(self.offer('xlibris -')))
        self.assertEqual(self.offer('xlibris --rc ').kind, completion.FILE)
        self.assertIn('tag', words(self.offer('xlibris --rc x ')))
        self.assertIn('imp', words(self.offer('xlibris --rc x tag a ')))

    def test_entries_then_tags(self):
        self.assertEqual(words(self.offer('xlibris tag ')), words(completion.Offer('words', FakeLibrary().entries())))
        self.assertIn('cold_nose', words(self.offer('xlibris tag Abers ')))
        self.assertIn('imp', words(self.offer('xlibris tag Abers cold_nose ')))

    def test_an_option_value(self):
        self.assertEqual(words(self.offer('xlibris wanted --format ')), ['markdown', 'text'])
        self.assertIn('imp', words(self.offer('xlibris import --tag ')))
        self.assertIn('thesis', words(self.offer('xlibris import --no-doi ')))
        self.assertEqual(self.offer('xlibris import --doi ').kind, completion.NONE)
        self.assertIn('Geophysical Journal International', words(self.offer('xlibris search --journal ')))

    def test_an_option_value_after_equals(self):
        found = self.offer('xlibris import --tag=co')
        self.assertEqual(found.equals, '--tag=')
        self.assertIn('cold_nose', words(found))
        self.assertEqual(self.offer('xlibris import --move=x').kind, completion.NONE)

    def test_options_are_offered_once_unless_given_more_than_once(self):
        found = words(self.offer('xlibris import --move --tag a -'))
        self.assertNotIn('--move', found)
        self.assertIn('--tag', found)

    def test_after_double_dash_only_arguments(self):
        self.assertEqual(self.offer('xlibris tag -- -').words, completion.Offer('words', FakeLibrary().entries()).words)

    def test_files(self):
        self.assertEqual(self.offer('xlibris import ').kind, completion.PDF)
        self.assertEqual(self.offer('xlibris mount ').kind, completion.DIR)
        self.assertEqual(self.offer('xlibris umount ').kind, completion.DIR)
        self.assertEqual(self.offer('xlibris watch ').kind, completion.DIR)
        # A path to an entry, as in the mount
        self.assertEqual(self.offer('xlibris tag ~/Documents/xlibris/docs/al').kind, completion.PDF)
        self.assertEqual(self.offer('xlibris set-doi ./A').kind, completion.PDF)

    def test_entries_without_a_doi(self):
        self.assertEqual(words(self.offer('xlibris set-doi ')), ['Agnew-Notes-2009-nodoi-866aa8f8.pdf'])
        self.assertEqual(words(self.offer('xlibris no-doi-expected ')), ['Agnew-Notes-2009-nodoi-866aa8f8.pdf'])

    def test_people(self):
        self.assertEqual(words(self.offer('xlibris authors ')), ['Becker, Thorsten W.'])
        self.assertEqual(words(self.offer('xlibris alias a ')), ['Becker, Thorsten W.'])
        self.assertEqual(words(self.offer('xlibris assign f n ')), ['new', 'Becker, Thorsten W.'])

    def test_edit_fields_and_types(self):
        found = self.offer('xlibris edit Abers ')
        self.assertFalse(found.space)
        self.assertIn('type=', words(found))
        self.assertIn('title=', words(found))
        found = self.offer('xlibris edit Abers type=')
        self.assertEqual(found.equals, 'type=')
        self.assertIn('journal-article', words(found))
        self.assertEqual(self.offer('xlibris edit Abers title=').kind, completion.NONE)

    def test_choices_of_arguments(self):
        self.assertEqual(words(self.offer('xlibris completion ')), ['bash', 'zsh'])
        self.assertIn('install', words(self.offer('xlibris service ')))
        self.assertIn('8', words(self.offer('xlibris downgrade ')))

    def test_nothing_after_the_last_argument(self):
        found = self.offer('xlibris set-doi a b ')
        self.assertTrue(all(w.startswith('-') for w in words(found)))

    def test_an_unknown_command(self):
        self.assertEqual(self.offer('xlibris nosuch ').kind, completion.NONE)


class ShellAnswerTests(unittest.TestCase):
    def bash(self, line, point=None):
        return completion.for_bash(parser(), line, len(line) if point is None else point, library=FakeLibrary())

    def zsh(self, *typed):
        return completion.for_zsh(parser(), len(typed), list(typed), library=FakeLibrary())

    def test_bash_gets_the_words_that_match(self):
        self.assertEqual(self.bash('xlibris tag x co'), ['words', 'cold_nose', 'coupling'])
        self.assertEqual(self.bash('xlibris import '), ['pdf'])

    def test_bash_gets_what_follows_where_it_breaks_the_word(self):
        self.assertEqual(self.bash('xlibris import --tag=co'), ['words', 'cold_nose', 'coupling'])
        self.assertEqual(self.bash('xlibris tag x LINE:'), ['words', 'x'])
        self.assertEqual(self.bash('xlibris edit x type=b'), ['words', 'book-chapter', 'book'])

    def test_bash_at_the_cursor(self):
        self.assertEqual(self.bash('xlibris tag x co and more', 16), ['words', 'cold_nose', 'coupling'])

    def test_bash_field_names_take_no_space(self):
        self.assertEqual(self.bash('xlibris edit x ty'), ['words-nospace', 'type='])

    def test_zsh_gets_every_word_and_its_description(self):
        found = self.zsh('xlibris', 'tag', 'x', 'co')
        self.assertEqual(found[0], 'words')
        self.assertIn('cold_nose\t47', found)
        self.assertIn('imp\t178', found)

    def test_zsh_words_are_unquoted(self):
        self.assertIn('imp\t178', self.zsh('xlibris', 'tag', "'Abers,et\\ngeo'", ''))
        self.assertEqual(self.zsh('xlibris', 'import', '--tag=co')[0], 'words eq')
        self.assertEqual(self.zsh('xlibris', 'edit', 'x', 'ty')[0], 'words-nospace')
        self.assertEqual(self.zsh('xlibris', "'wanted'", '--format', ''), ['words', 'markdown', 'text'])

    def test_main(self):
        out = io.StringIO()
        self.assertEqual(completion.main(parser(), ['bash', 'xlibris wanted --format ', '24'], out), 0)
        self.assertEqual(out.getvalue(), 'words\nmarkdown\ntext\n')
        self.assertEqual(completion.main(parser(), ['fish'], io.StringIO()), 2)


class LibraryTests(DuplicateTest):
    def test_values_from_the_library(self):
        cmd.import_tags = ('imp',)
        cmd.import_file(self.copy(), PROXY_DOI)
        self.settings.store.store_tag(xlstore.Tag('empty-one'))
        library = completion.Library(None, self.settings.db_file)
        self.assertEqual(library.tags(), [('empty-one', '0'), ('imp', '1')])
        [entry] = library.entries()
        self.assertTrue(entry[0].endswith('.pdf') and PROXY_DOI.split('/')[1] in entry[0])
        self.assertEqual(library.nodoi(), [])
        people = library.people()
        self.assertTrue(people and all(d.startswith('#') for _, d in people))
        self.assertTrue(all(w.startswith('#') for w, _ in library.people('#')))
        self.assertTrue(library.journals())

    def test_no_library_is_no_values(self):
        library = completion.Library(os.path.join(self.settings.doc_dir, 'no-such-rc.py'))
        self.assertEqual(library.tags(), [])
        # Read only: no database is made
        missing = os.path.join(self.settings.doc_dir, 'none.sql3')
        self.assertEqual(completion.Library(None, missing).tags(), [])
        self.assertFalse(os.path.exists(missing))

    def test_a_person_joined_to_another_is_not_offered(self):
        import sqlite3
        cmd.import_file(self.copy(), PROXY_DOI)
        library = completion.Library(None, self.settings.db_file)
        first, *others = library.people('#')
        self.assertTrue(others)
        db = sqlite3.connect(self.settings.db_file)
        db.execute('UPDATE author SET alias_to=? WHERE id=?', (int(first[0][1:]), int(others[0][0][1:])))
        db.commit()
        db.close()
        self.assertEqual(len(completion.Library(None, self.settings.db_file).people('#')), len(others))

    def test_the_rc_given(self):
        self.assertEqual(completion._rc(['--rc', '/x/rc.py', 'tag']), '/x/rc.py')
        self.assertEqual(completion._rc(['--rc=/y/rc.py']), '/y/rc.py')
        self.assertEqual(completion._rc(['tag']), os.path.expanduser('~/.xlibrisrc.py'))


class ScriptTests(unittest.TestCase):
    def test_the_shell_folder_holds_the_scripts_xlibris_prints(self):
        for shell, path in (('bash', 'shell/bash/xlibris_completion'), ('zsh', 'shell/zsh/_xlibris')):
            with open(os.path.join(REPO, path)) as f:
                self.assertEqual(f.read(), completion.SCRIPTS[shell], path)

    def test_the_scripts_parse(self):
        for shell in ('bash', 'zsh'):
            if shutil.which(shell) is None:
                continue
            r = subprocess.run([shell, '-n'], input=completion.SCRIPTS[shell], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)

    @unittest.skipIf(shutil.which('bash') is None, 'needs bash')
    def test_bash_puts_what_xlibris_answers_in_compreply(self):
        with tempfile.TemporaryDirectory() as d:
            fake = os.path.join(d, 'xlibris')
            with open(fake, 'w') as f:
                f.write('#!/bin/sh\nprintf "%s\\n" "$KIND" "cold nose" "imp"\n')
            os.chmod(fake, 0o755)
            script = completion.SCRIPTS['bash'] + (
                'COMP_LINE="xlibris tag x "; COMP_POINT=${#COMP_LINE}; COMP_WORDS=(xlibris tag x ""); COMP_CWORD=3\n'
                '_xlibris; printf "[%s]" "${COMPREPLY[@]}"\n')
            for kind, expect in (('words', '[cold nose][imp]'), ('none', '[]')):
                r = subprocess.run(['bash', '-c', script], capture_output=True, text=True,
                                   env=dict(os.environ, PATH=d + os.pathsep + os.environ['PATH'], KIND=kind))
                self.assertEqual(r.stdout, expect, r.stderr)

    def test_the_command_prints_them(self):
        env = dict(os.environ, PYTHONPATH=os.path.join(REPO, 'src'))
        script = os.path.join(REPO, 'src', 'scripts', 'xlibris')
        for shell in ('bash', 'zsh'):
            r = subprocess.run([sys.executable, script, 'completion', shell], capture_output=True, text=True, env=env)
            self.assertEqual(r.stdout, completion.SCRIPTS[shell])
        with tempfile.TemporaryDirectory() as home:
            # No settings there: commands and choices still complete
            r = subprocess.run([sys.executable, script, '_complete', 'bash', 'xlibris wanted --format m', '25'],
                               capture_output=True, text=True, env=dict(env, HOME=home))
            self.assertEqual((r.returncode, r.stdout), (0, 'words\nmarkdown\n'))
            r = subprocess.run([sys.executable, script, '_complete', 'bash', 'xlibris tag x ', '14'],
                               capture_output=True, text=True, env=dict(env, HOME=home))
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, 'words\n', ''))
