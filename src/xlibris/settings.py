#!/usr/bin/env python3
# vim: set fileencoding=utf-8 :
import importlib.util
from importlib import resources
import os
import shutil
from . import pdf as xpdf
from . import LOG

class Bunch:
    def __init__(self, *args, **kwargs):
        self.__dict__.update(kwargs)

class SettingsException(Exception):
    def __init__(self, value, problems):
        self.value = value
        self.problems = problems

    def __str__(self):
        return repr(self.value)

def get_default():
    return resources.files(__package__).joinpath("default_settings.py").read_text(encoding='utf-8')

def write_default(dotrc):
    if os.path.exists(dotrc):
        LOG.debug("Backing up existing file")
        shutil.copy(dotrc,dotrc+".orig")
    LOG.debug("Creating default settings file at %s"%dotrc)
    rcfile=open(dotrc,'w')
    rcfile.write(get_default())
    rcfile.flush()
    rcfile.close()

def create_dirs(settings):
    if type(settings) == str:
        settings=read_settings(settings)
    elif isinstance(settings, Bunch):
        settings = settings.__dict__
    elif type(settings) != dict:
        raise ValueError("Argument must be a str, xlibris.settings.Bunch or dict")

    # Make sure the directories exist
    for dir_key in [k for k in list(settings.keys()) if k.endswith('dir')]:
        d=settings[dir_key]
        if not os.path.exists(d):
            LOG.debug("Creating %s at %s"%(dir_key,d))
            os.makedirs(d)
        elif not os.path.isdir(d):
            LOG.debug("%s exists but is not a directory"%d)
            raise IOError("%s exists but is not a directory"%d)

def check(dotrc):
    import tempfile
    import traceback
    problems=[]
    defaulted=[]
    LOG.debug('Checking if setup file %s exists', dotrc)
    if not os.path.exists(dotrc):
        problems.append("Settings file '%s' not found." % dotrc)
    else:
        # Settings added since the file was written fall back to their
        # defaults, but the library's folders and files must be set
        settings=read_settings(dotrc)
        LOG.debug('Checking if setup file has the necessary variables set')
        for key in missing_settings(settings):
            if _is_path(key):
                problems.append("Setting file missing '%s'"%key)
            else:
                defaulted.append(key)

        # Make sure the directories exist and are not regular file
        LOG.debug('Checking if the directories exist as directories')
        for dir_key in [k for k in list(settings.keys()) if k.endswith('dir')]:
            d=settings[dir_key]
            if not os.path.exists(d):
                problems.append("%s set to '%s' does not exist"%(dir_key,d))
            elif os.path.isfile(d):
                problems.append("%s set to '%s' is a regular file"%(dir_key,d))

        # Check the pdf to text function
        LOG.debug('Checking the pdf to text')
        with tempfile.NamedTemporaryFile(mode='w+b',delete=False,suffix='.pdf') as tmp_file:
            tmp_name=tmp_file.name
            LOG.debug('Created temporary file %s',tmp_name)
            tmp_file.write(resources.files(__package__).joinpath("hello_world.pdf").read_bytes())
        try:
            contents=xpdf.pdf_to_text(tmp_name)
            if contents.strip() != 'hello world':
                problems.append("pdf_to_text function ran but did not result in the expected output")
        except:
            problems.append("pdf_to_text function failed to run correctly:\n%s" % traceback.format_exc())
        if os.path.exists(tmp_name): os.unlink(tmp_name)

    # Check that we can import the necessary modules
    LOG.debug('Checking installed modules %s' % REQUIRED_MODULES)
    for module in REQUIRED_MODULES.values():
        if importlib.util.find_spec(module) is None:
            problems.append("Required module '%s' is not installed"%module)

    if len(problems)>0:
        raise SettingsException(dotrc,problems)
    return defaulted

def _defaults():
    defaults={}
    exec(get_default(), {},defaults)
    return defaults

def _is_path(key):
    return key.endswith('_dir') or key.endswith('_file')

def missing_settings(settings):
    """The default settings a settings file doesn't set"""
    return sorted(k for k in _defaults() if k not in settings)

# The modules of the packages in pyproject.toml's dependencies
REQUIRED_MODULES={'beautifulsoup4':'bs4','lxml':'lxml','mfusepy':'mfusepy','unidecode':'unidecode'}

settings = None
def get_settings(dotrc=None):
    global settings
    if dotrc != None:
        settings = Bunch(**with_defaults(read_settings(dotrc)))
    #check(dotrc)
    # Check if the dotrc file exists
    return settings

def with_defaults(user_settings):
    """
    Fill in settings added since a settings file was written, such as
    bibtex_key, from the defaults.  Folders and files are left alone:
    their defaults are built from the default xlibris_dir, not the user's.
    """
    merged={k:v for k,v in _defaults().items() if not _is_path(k)}
    merged.update(user_settings)
    return merged

def read_settings(dotrc):
    with open(dotrc,encoding='utf-8') as rcfile:
        source=rcfile.read()
    settings={}
    exec(compile(source,dotrc,'exec'), {},settings)
    return settings
