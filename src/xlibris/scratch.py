"""
A private folder for the PDFs xlibris downloads itself, from Unpaywall or
a link given to import, until they are imported.  It is made in the
system's temporary folder, readable only by its owner, the first time it
is needed, and removed with what is in it when xlibris exits.  Keeping
these files out of any folder the user sees keeps them away from xlibris
watch and fetch, which import what arrives in the browser's downloads.
"""
import atexit
import os
import shutil
import tempfile

_dir = None


def directory():
    """The folder, made if need be"""
    global _dir
    if _dir is None or not os.path.isdir(_dir):
        _dir = tempfile.mkdtemp(prefix='xlibris-')
        atexit.register(shutil.rmtree, _dir, True)
    return _dir


def remove():
    """Removes the folder and what is in it, if it was made"""
    global _dir
    if _dir is not None:
        shutil.rmtree(_dir, True)
        _dir = None
