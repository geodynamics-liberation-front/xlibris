"""The table BibTeX output is made ASCII with"""
import importlib.util
import json
import os
import unittest

from . import fixtures
from .test_import import LibraryTest
import xlibris.command as cmd
import xlibris.tex as tex

UNICODE_DIR = os.path.join(os.path.dirname(fixtures.TEST_DIR), 'tex', 'unicode')
UNDERSCORE_DOI = '10.1007/978-3-031-19502-0_8'


def builder():
    spec = importlib.util.spec_from_file_location(
        'make_translation_table', os.path.join(UNICODE_DIR, 'make_translation_table.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TableTests(unittest.TestCase):
    def test_packaged_table_is_what_the_builder_makes(self):
        with open(os.path.join(fixtures.SRC_DIR, 'xlibris', 'utl.json'), encoding='utf-8') as f:
            packaged = {ord(k): v for k, v in json.load(f).items()}
        self.assertEqual(packaged, builder().build())

    def test_accents(self):
        self.assertEqual("Mühlhaus, été".translate(tex.U_T_L), 'M\\"u{}hlhaus, \\\'e{}t\\\'e{}')

    def test_ascii_is_left_alone(self):
        text = 'a_b~c^d|e\\f https://example.org/~user/x_y'
        self.assertEqual(text.translate(tex.U_T_L), text)

    def test_no_doubled_backslashes(self):
        doubled = {chr(c): v for c, v in builder().build().items() if '\\\\' in v}
        self.assertEqual(doubled, {})

    def test_every_translation_is_ascii(self):
        self.assertTrue(all(v.isascii() for v in tex.U_T_L.values()))


class UnderscoreTests(LibraryTest):
    def test_doi_with_an_underscore_is_exported_as_it_is(self):
        filenames = self.import_dois([UNDERSCORE_DOI])
        entry = cmd.bibtex(list(filenames.values()), tex.BIBTEX_KEY)
        self.assertIn('  doi={%s}\n' % UNDERSCORE_DOI, entry)
