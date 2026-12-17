"""
Running the mount as a service: started at login, kept running, and
restarted when xlibris is reinstalled.  Linux only for now, with systemd
user units; docs/macos.md has notes for macOS.

Three units, in the user's systemd folder:

- xlibris-mount.service runs 'xlibris mount --foreground'.
- xlibris-update.path watches the file a reinstall rewrites, uv's receipt
  for a uv tool install, and starts
- xlibris-update.service, which waits until the new xlibris runs, then
  restarts the mount.  A reinstall triggers the watch twice, once as the
  old copy is deleted and once as the new one is written; the second is
  ignored while the first is still waiting.
"""
import os
import shlex
import shutil
import subprocess
import sys

MOUNT_UNIT = 'xlibris-mount.service'
WATCH_UNIT = 'xlibris-update.path'
UPDATE_UNIT = 'xlibris-update.service'
UNITS = (MOUNT_UNIT, WATCH_UNIT, UPDATE_UNIT)
MACOS_NOTES = 'https://github.com/geodynamics-liberation-front/xlibris/blob/master/docs/macos.md'
DOCS = 'https://github.com/geodynamics-liberation-front/xlibris'
# How long the update waits for the new xlibris to run, in seconds
UPDATE_WAIT = 300


class ServiceError(Exception):
    pass


def check_supported():
    """Raises ServiceError on systems without systemd user services"""
    if sys.platform == 'darwin':
        raise ServiceError("The service isn't available on macOS yet; see %s" % MACOS_NOTES)
    if not sys.platform.startswith('linux') or shutil.which('systemctl') is None:
        raise ServiceError("The service needs Linux with systemd.  Use 'xlibris mount' instead.")


def unit_dir():
    config = os.environ.get('XDG_CONFIG_HOME') or os.path.expanduser('~/.config')
    return os.path.join(config, 'systemd', 'user')


def installed():
    """Whether the mount service has been installed for this user"""
    return os.path.exists(os.path.join(unit_dir(), MOUNT_UNIT))


def xlibris_command(argv0=None):
    """
    The xlibris command to run, as it was run now.  A symlink such as
    ~/.local/bin/xlibris is kept, so that it still works after a reinstall.
    """
    argv0 = argv0 or sys.argv[0]
    if os.sep not in argv0:
        argv0 = shutil.which(argv0) or argv0
    return os.path.abspath(argv0)


def reinstall_marker(prefix=None):
    """The file a reinstall rewrites: uv's receipt, or failing that the installed package"""
    prefix = prefix or sys.prefix
    receipt = os.path.join(prefix, 'uv-receipt.toml')
    if os.path.exists(receipt):
        return receipt
    import xlibris
    return os.path.dirname(os.path.abspath(xlibris.__file__))


def _quote(arg):
    """
    One word of a systemd command line.  systemd expands % and $ itself,
    so they are doubled, and it unquotes double quotes C-style.
    """
    escaped = arg.replace('%', '%%').replace('$', '$$')
    if escaped and not any(c in escaped for c in ' \t"\'\\;'):
        return escaped
    return '"%s"' % escaped.replace('\\', '\\\\').replace('"', '\\"')


def units(command, rc=None, marker=None, systemctl=None):
    """The unit files' contents, by name"""
    marker = marker or reinstall_marker()
    systemctl = systemctl or shutil.which('systemctl') or '/usr/bin/systemctl'
    base = [command] + (['--rc', rc] if rc else [])
    run = lambda *args: ' '.join(_quote(a) for a in base + list(args))
    # A shell script, quoted for the shell inside and for systemd outside
    sh = lambda *args: ' '.join(shlex.quote(a) for a in args)
    # A broken install leaves the running mount alone, and fails visibly
    wait = ('for i in $(seq %d); do if [ -e %s ] && %s >/dev/null 2>&1; then sleep 2; '
            'exec %s --user try-restart %s; fi; sleep 1; done; '
            'echo "The reinstalled xlibris does not run, so the mount was left as it was" >&2; exit 1'
            ) % (UPDATE_WAIT, sh(marker), sh(*base, '--version'), sh(systemctl), MOUNT_UNIT)
    return {
        MOUNT_UNIT: '\n'.join([
            '[Unit]',
            'Description=xlibris: mount the paper library',
            'Documentation=%s' % DOCS,
            '',
            '[Service]',
            'Type=simple',
            '# Take over from a mount started by hand, even one in use, or clear',
            '# one left by a crash',
            'ExecStartPre=-%s' % run('unmount', '--lazy'),
            'ExecStart=%s' % run('mount', '--foreground'),
            'Restart=on-failure',
            'RestartSec=10',
            '',
            '[Install]',
            'WantedBy=default.target',
            '']),
        WATCH_UNIT: '\n'.join([
            '[Unit]',
            'Description=xlibris: notice when xlibris is reinstalled',
            'Documentation=%s' % DOCS,
            '',
            '[Path]',
            'PathChanged=%s' % marker.replace('%', '%%'),
            'Unit=%s' % UPDATE_UNIT,
            '',
            '[Install]',
            'WantedBy=default.target',
            '']),
        UPDATE_UNIT: '\n'.join([
            '[Unit]',
            'Description=xlibris: restart the mount after a reinstall',
            'Documentation=%s' % DOCS,
            '',
            '[Service]',
            'Type=oneshot',
            'ExecStart=/bin/sh -c %s' % _quote(wait),
            '']),
    }


def show(command, rc=None):
    check_supported()
    return ''.join('# %s\n%s\n' % (os.path.join(unit_dir(), name), text)
                   for name, text in units(command, rc).items())


def _systemctl(*args, check=True):
    return subprocess.run(['systemctl', '--user'] + list(args), check=check,
                          capture_output=True, text=True)


def install(command, rc=None):
    """
    Writes the units, or updates them, then enables and starts them.  A
    mount already running is replaced by the service's.  Returns what was
    done, one line each.
    """
    check_supported()
    directory = unit_dir()
    os.makedirs(directory, exist_ok=True)
    done = []
    changed = False
    for name, text in units(command, rc).items():
        path = os.path.join(directory, name)
        old = None
        if os.path.exists(path):
            with open(path, encoding='utf-8') as f:
                old = f.read()
        if old == text:
            done.append('Unchanged %s' % path)
            continue
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text)
        changed = True
        done.append('%s %s' % ('Updated' if old is not None else 'Wrote', path))
    try:
        _systemctl('daemon-reload')
        _systemctl('enable', '--now', WATCH_UNIT, MOUNT_UNIT)
        if changed:
            # A mount already running under the old units picks up the new ones
            _systemctl('try-restart', MOUNT_UNIT)
    except subprocess.CalledProcessError as e:
        raise ServiceError('systemctl %s failed: %s' % (' '.join(e.cmd[2:]), (e.stderr or '').strip()))
    done.append('Enabled and started %s and %s' % (MOUNT_UNIT, WATCH_UNIT))
    return done


def status():
    check_supported()
    return _systemctl('status', '--no-pager', MOUNT_UNIT, WATCH_UNIT, check=False).stdout


def remove():
    """Stops and disables the units and deletes them; the library is unmounted"""
    check_supported()
    _systemctl('disable', '--now', WATCH_UNIT, MOUNT_UNIT, check=False)
    done = []
    for name in UNITS:
        path = os.path.join(unit_dir(), name)
        if os.path.exists(path):
            os.remove(path)
            done.append('Removed %s' % path)
    _systemctl('daemon-reload', check=False)
    done.append("Stopped the service; 'xlibris mount' mounts the library by hand")
    return done
