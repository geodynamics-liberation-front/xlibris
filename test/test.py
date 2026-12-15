#!/usr/bin/env python3
"""
Runs the test suite.  Run from the test directory: python3 test.py
The import test looks articles up on CrossRef, so it needs the network.
"""
import os
import sys
import unittest

source = os.path.abspath("../src")
sys.path = [source] + sys.path

if __name__ == '__main__':
    import xlibris as xl
    xl.debug_on()

    import xlibris.settings as xlsettings
    import cases
    cases.settings = xlsettings.get_settings("settings.py")
    cases.settings.source = source

    from cases import test_lazy_collections
    from cases import test_import
    alltests = unittest.TestSuite([test_lazy_collections.get_suite(),
                                   test_import.get_suite()])
    result = unittest.TextTestRunner().run(alltests)
    sys.exit(0 if result.wasSuccessful() else 1)
