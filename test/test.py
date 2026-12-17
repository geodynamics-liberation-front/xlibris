#!/usr/bin/env python3
"""
Runs the test suite, offline.  From anywhere: python3 test/test.py

CrossRef, doi.org and DataCite are answered from the responses captured in
fixtures/, and any attempt to reach the network fails the test.  To also
check that live CrossRef still matches that format, set XLIBRIS_LIVE_TESTS=1.
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))

if __name__ == '__main__':
    suite = unittest.defaultTestLoader.discover(os.path.join(HERE, 'cases'), top_level_dir=HERE)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
