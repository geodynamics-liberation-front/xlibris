"""The private folder for PDFs xlibris downloads itself"""
import os
import stat
import subprocess
import sys
import tempfile
import unittest

import xlibris.scratch as scratch
import xlibris.default_settings as default_settings


class ScratchTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(scratch.remove)

    def test_a_private_folder_in_the_systems_temporary_folder(self):
        d = scratch.directory()
        self.assertEqual(os.path.dirname(d), tempfile.gettempdir())
        self.assertEqual(stat.S_IMODE(os.stat(d).st_mode), 0o700)
        self.assertEqual(scratch.directory(), d)

    def test_made_again_if_removed(self):
        d = scratch.directory()
        os.rmdir(d)
        self.assertTrue(os.path.isdir(scratch.directory()))

    def test_remove_takes_what_is_in_it(self):
        d = scratch.directory()
        open(os.path.join(d, 'tmp.pdf'), 'w').close()
        scratch.remove()
        self.assertFalse(os.path.exists(d))
        scratch.remove()

    def test_removed_when_xlibris_exits(self):
        env = dict(os.environ, PYTHONPATH=os.path.join(os.path.dirname(os.path.dirname(
            os.path.dirname(os.path.abspath(__file__)))), 'src'))
        code = ('import os, xlibris.scratch as s; d = s.directory(); '
                'open(os.path.join(d, "x.pdf"), "w").close(); print(d)')
        d = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, env=env).stdout.strip()
        self.assertTrue(d)
        self.assertFalse(os.path.exists(d))

    def test_new_settings_have_no_download_folder(self):
        self.assertFalse(hasattr(default_settings, 'download_dir'))
