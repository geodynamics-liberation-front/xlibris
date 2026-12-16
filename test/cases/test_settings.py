"""The settings check"""
import os
import re
import unittest

from . import fixtures
import xlibris.settings as xlsettings

PYPROJECT = os.path.join(os.path.dirname(fixtures.TEST_DIR), 'pyproject.toml')


class SettingsTests(unittest.TestCase):
    def test_required_modules_are_the_dependencies(self):
        # The check once demanded fuse-python after it had been replaced
        with open(PYPROJECT) as f:
            text = f.read()
        block = re.search(r'^dependencies = \[(.*?)\]', text, re.S | re.M).group(1)
        packages = {re.split(r'[<>=!~ ]', p)[0] for p in re.findall(r'"([^"]+)"', block)}
        self.assertEqual(set(xlsettings.REQUIRED_MODULES), packages)


OLD_SETTINGS = """
import os
xlibris_dir = {dir!r}
download_dir = os.path.join(xlibris_dir, 'downloads')
doc_dir = os.path.join(xlibris_dir, '.docs')
db_dir = os.path.join(xlibris_dir, 'db')
db_file = os.path.join(db_dir, 'xlibris.sql3')
mountpoint_dir = os.path.join(xlibris_dir, 'docs')
log_dir = os.path.join(xlibris_dir, 'log')
prompt_doi = True
move_file = False
{extra}
"""


class OldSettingsFileTests(unittest.TestCase):
    """A settings file written before bibtex_key existed, like the 2013 one"""

    def write(self, extra=''):
        import tempfile
        self.dir = tempfile.mkdtemp()
        self.addCleanup(__import__('shutil').rmtree, self.dir)
        rc = os.path.join(self.dir, 'rc.py')
        with open(rc, 'w') as f:
            f.write(OLD_SETTINGS.format(dir=self.dir, extra=extra))
        for d in ('downloads', '.docs', 'db', 'docs', 'log'):
            os.makedirs(os.path.join(self.dir, d))
        return rc

    def test_missing_newer_settings_use_the_defaults(self):
        rc = self.write()
        settings = xlsettings.get_settings(rc)
        self.assertEqual(settings.bibtex_key, xlsettings._defaults()['bibtex_key'])
        self.assertTrue(callable(settings.format_filename))

    def test_the_file_still_wins(self):
        rc = self.write("bibtex_key = '{iter}mine'\nmove_file = True")
        settings = xlsettings.get_settings(rc)
        self.assertEqual(settings.bibtex_key, '{iter}mine')
        self.assertTrue(settings.move_file)

    def test_folders_are_not_taken_from_the_defaults(self):
        rc = self.write()
        settings = xlsettings.get_settings(rc)
        self.assertTrue(settings.doc_dir.startswith(self.dir))
        self.assertNotIn('pdf_cache_dir', settings.__dict__)  # no such default

    def test_check_passes_and_reports_the_defaults_used(self):
        rc = self.write()
        defaulted = xlsettings.check(rc)
        self.assertIn('bibtex_key', defaulted)
        self.assertNotIn('doc_dir', defaulted)

    def test_check_still_needs_the_folders(self):
        rc = self.write()
        with open(rc) as f:
            text = f.read()
        with open(rc, 'w') as f:
            f.write(text.replace("doc_dir = os.path.join(xlibris_dir, '.docs')\n", ''))
        with self.assertRaises(xlsettings.SettingsException) as e:
            xlsettings.check(rc)
        self.assertIn("Setting file missing 'doc_dir'", e.exception.problems)
