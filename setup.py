import os
from datetime import datetime
from setuptools import setup


def most_recent_mod(directory):
    """The modification time of the newest file under directory."""
    mod = 0
    for dirpath, dirnames, filenames in os.walk(directory):
        for filename in filenames:
            mod = max(mod, os.stat(os.path.join(dirpath, filename)).st_mtime)
    return mod


# The version is the time the source was last changed
setup(version=datetime.fromtimestamp(most_recent_mod('src')).strftime('%Y.%m.%d.%H.%M'))
