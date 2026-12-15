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
