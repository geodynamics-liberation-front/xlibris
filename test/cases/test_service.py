"""xlibris service: the systemd units for the mount, without touching the real systemd"""
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import xlibris.service as xlservice

COMMAND = '/home/user/.local/bin/xlibris'
RECEIPT = '/home/user/.local/share/uv/tools/xlibris/uv-receipt.toml'


def exec_lines(text, key):
    return [line[len(key) + 1:] for line in text.splitlines() if line.startswith(key + '=')]


class QuoteTests(unittest.TestCase):
    def test_plain_words_are_left_alone(self):
        self.assertEqual(xlservice._quote(COMMAND), COMMAND)

    def test_spaces_and_quotes(self):
        self.assertEqual(xlservice._quote('/a b/x"y'), '"/a b/x\\"y"')

    def test_systemd_specifiers_and_variables_are_escaped(self):
        self.assertEqual(xlservice._quote('/a%b$c'), '/a%%b$$c')


class UnitTests(unittest.TestCase):
    def units(self, rc=None):
        return xlservice.units(COMMAND, rc=rc, marker=RECEIPT, systemctl='/usr/bin/systemctl')

    def test_the_mount_runs_in_the_foreground_after_clearing_any_other(self):
        unit = self.units()[xlservice.MOUNT_UNIT]
        self.assertEqual(exec_lines(unit, 'ExecStart'), [COMMAND + ' mount --foreground'])
        # '-': a failed unmount, as when nothing is mounted, doesn't stop the start
        # --lazy: a mount still in use, say by a shell inside it, is detached anyway
        self.assertEqual(exec_lines(unit, 'ExecStartPre'), ['-' + COMMAND + ' unmount --lazy'])
        self.assertIn('Restart=on-failure', unit)
        self.assertIn('WantedBy=default.target', unit)

    def test_a_settings_file_is_passed_on(self):
        unit = self.units(rc='/home/user/my settings.py')[xlservice.MOUNT_UNIT]
        self.assertEqual(exec_lines(unit, 'ExecStart'),
                         [COMMAND + ' --rc "/home/user/my settings.py" mount --foreground'])

    def test_the_watch_starts_the_update(self):
        unit = self.units()[xlservice.WATCH_UNIT]
        self.assertEqual(exec_lines(unit, 'PathChanged'), [RECEIPT])
        self.assertEqual(exec_lines(unit, 'Unit'), [xlservice.UPDATE_UNIT])

    def test_the_update_waits_for_the_new_xlibris_then_restarts_the_mount(self):
        unit = self.units()[xlservice.UPDATE_UNIT]
        self.assertIn('Type=oneshot', unit)
        command = exec_lines(unit, 'ExecStart')[0]
        self.assertIn('[ -e %s ]' % RECEIPT, command)
        self.assertIn('%s --version' % COMMAND, command)
        self.assertIn('exec /usr/bin/systemctl --user try-restart xlibris-mount.service', command)
        # $( is systemd's, so it is doubled
        self.assertIn('$$(seq', command)

    @unittest.skipUnless(shutil.which('systemd-analyze'), 'needs systemd-analyze')
    def test_systemd_accepts_the_units(self):
        directory = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, directory)
        # systemd checks that the command exists
        command = os.path.join(directory, 'xlibris')
        with open(command, 'w') as f:
            f.write('#!/bin/sh\n')
        os.chmod(command, 0o755)
        units = xlservice.units(command, rc='/tmp/a b/x"y%z.py', marker=RECEIPT, systemctl='/usr/bin/systemctl')
        for name, text in units.items():
            with open(os.path.join(directory, name), 'w') as f:
                f.write(text)
        result = subprocess.run(['systemd-analyze', '--user', 'verify'] + list(xlservice.UNITS),
                                cwd=directory, capture_output=True, text=True)
        problems = [l for l in result.stderr.splitlines() if 'xlibris' in l]
        self.assertEqual(problems, [])
        self.assertEqual(result.returncode, 0)


class UpdateScriptTests(unittest.TestCase):
    """The update unit's shell script, run directly with a fake systemctl"""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.log = os.path.join(self.dir, 'log')
        self.receipt = os.path.join(self.dir, 'receipt.toml')
        self.xlibris = self.script('xlibris', 'exit 0')
        self.systemctl = self.script('systemctl', 'echo "$@" >> %s' % self.log)

    def script(self, name, body):
        path = os.path.join(self.dir, name)
        with open(path, 'w') as f:
            f.write('#!/bin/sh\n%s\n' % body)
        os.chmod(path, 0o755)
        return path

    def run_update(self, wait=3):
        unit = xlservice.units(self.xlibris, marker=self.receipt, systemctl=self.systemctl)
        command = exec_lines(unit[xlservice.UPDATE_UNIT], 'ExecStart')[0]
        # Undo systemd's quoting for /bin/sh -c "...": the one word, $$ back to $
        script = command[len('/bin/sh -c "'):-1].replace('\\"', '"').replace('\\\\', '\\').replace('$$', '$')
        script = script.replace('seq %d' % xlservice.UPDATE_WAIT, 'seq %d' % wait).replace('sleep 2', 'sleep 0')
        self.status = subprocess.run(['/bin/sh', '-c', script], timeout=30, capture_output=True,
                                     text=True)
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return f.read().splitlines()

    def test_restarts_the_mount_once_the_new_xlibris_runs(self):
        open(self.receipt, 'w').close()
        self.assertEqual(self.run_update(), ['--user try-restart xlibris-mount.service'])
        self.assertEqual(self.status.returncode, 0)

    def test_waits_while_the_reinstall_is_under_way(self):
        # The receipt appears part way through
        # The fake systemctl notes whether the new install was there yet
        self.systemctl = self.script('systemctl', 'if [ -e %s ]; then echo after >> %s; '
                                     'else echo before >> %s; fi' % (self.receipt, self.log, self.log))
        later = subprocess.Popen(['/bin/sh', '-c', 'sleep 1; touch %s' % self.receipt])
        restarted = self.run_update(wait=5)
        later.wait()
        self.assertEqual(restarted, ['after'])

    def test_a_broken_install_leaves_the_mount_alone(self):
        open(self.receipt, 'w').close()
        self.script('xlibris', 'exit 1')
        self.assertEqual(self.run_update(wait=2), [])
        self.assertEqual(self.status.returncode, 1)
        self.assertIn('left as it was', self.status.stderr)


class InstallTests(unittest.TestCase):
    def setUp(self):
        config = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, config)
        patches = [mock.patch.dict(os.environ, {'XDG_CONFIG_HOME': config}),
                   mock.patch.object(xlservice, 'check_supported'),
                   mock.patch.object(xlservice, 'reinstall_marker', return_value=RECEIPT)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.calls = []

        def fake_systemctl(*args, check=True):
            self.calls.append(args)
            return subprocess.CompletedProcess(args, 0, '', '')
        p = mock.patch.object(xlservice, '_systemctl', side_effect=fake_systemctl)
        p.start()
        self.addCleanup(p.stop)
        self.unit_dir = os.path.join(config, 'systemd', 'user')

    def test_install_writes_the_units_and_starts_them(self):
        done = xlservice.install(COMMAND)
        self.assertEqual(sorted(os.listdir(self.unit_dir)), sorted(xlservice.UNITS))
        self.assertIn(('daemon-reload',), self.calls)
        self.assertIn(('enable', '--now', xlservice.WATCH_UNIT, xlservice.MOUNT_UNIT), self.calls)
        self.assertTrue(any(line.startswith('Wrote') for line in done))

    def test_installing_again_changes_nothing(self):
        xlservice.install(COMMAND)
        self.calls.clear()
        done = xlservice.install(COMMAND)
        self.assertTrue(all(line.startswith('Unchanged') for line in done[:3]))
        self.assertNotIn(('try-restart', xlservice.MOUNT_UNIT), self.calls)

    def test_an_update_restarts_the_mount(self):
        xlservice.install(COMMAND)
        self.calls.clear()
        done = xlservice.install('/elsewhere/xlibris')
        self.assertTrue(any(line.startswith('Updated') for line in done))
        self.assertIn(('try-restart', xlservice.MOUNT_UNIT), self.calls)
        with open(os.path.join(self.unit_dir, xlservice.MOUNT_UNIT)) as f:
            self.assertIn('ExecStart=/elsewhere/xlibris mount --foreground', f.read())

    def test_a_systemctl_failure_is_reported(self):
        def failing(*args, check=True):
            raise subprocess.CalledProcessError(1, ['systemctl', '--user'] + list(args), '', 'no bus')
        with mock.patch.object(xlservice, '_systemctl', side_effect=failing):
            with self.assertRaises(xlservice.ServiceError) as e:
                xlservice.install(COMMAND)
        self.assertIn('no bus', str(e.exception))

    def test_installed_once_the_units_are_written(self):
        self.assertFalse(xlservice.installed())
        xlservice.install(COMMAND)
        self.assertTrue(xlservice.installed())
        xlservice.remove()
        self.assertFalse(xlservice.installed())

    def test_remove_stops_and_deletes_the_units(self):
        xlservice.install(COMMAND)
        self.calls.clear()
        xlservice.remove()
        self.assertEqual(os.listdir(self.unit_dir), [])
        self.assertIn(('disable', '--now', xlservice.WATCH_UNIT, xlservice.MOUNT_UNIT), self.calls)


class SupportTests(unittest.TestCase):
    def test_macos_points_to_the_notes(self):
        with mock.patch.object(xlservice.sys, 'platform', 'darwin'):
            with self.assertRaises(xlservice.ServiceError) as e:
                xlservice.check_supported()
        self.assertIn('docs/macos.md', str(e.exception))

    def test_needs_systemctl(self):
        with mock.patch.object(xlservice.sys, 'platform', 'linux'), \
                mock.patch.object(xlservice.shutil, 'which', return_value=None):
            with self.assertRaises(xlservice.ServiceError):
                xlservice.check_supported()

    def test_the_command_keeps_its_symlink(self):
        directory = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, directory)
        target = os.path.join(directory, 'real-xlibris')
        open(target, 'w').close()
        link = os.path.join(directory, 'xlibris')
        os.symlink(target, link)
        self.assertEqual(xlservice.xlibris_command(link), link)

    def test_the_receipt_is_watched_when_uv_installed_xlibris(self):
        directory = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, directory)
        open(os.path.join(directory, 'uv-receipt.toml'), 'w').close()
        self.assertEqual(xlservice.reinstall_marker(directory),
                         os.path.join(directory, 'uv-receipt.toml'))

    def test_otherwise_the_package_is_watched(self):
        import xlibris
        self.assertEqual(xlservice.reinstall_marker(tempfile.gettempdir()),
                         os.path.dirname(os.path.abspath(xlibris.__file__)))


if __name__ == '__main__':
    unittest.main()
