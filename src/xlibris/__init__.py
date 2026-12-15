# vim: set fileencoding=utf-8 :
import logging

# Semantic versioning (https://semver.org/): MAJOR.MINOR.PATCH
__version__ = '1.0.0'

# Where xlibris lives; sent to CrossRef with each request
PROJECT_URL = 'https://github.com/geodynamics-liberation-front/xlibris'

LOG=logging.getLogger(__name__)

def debug_on():
	formatter = logging.Formatter("%(asctime)s - %(name)s (%(process)d) - %(levelname)s - %(message)s")
	screen_handler=logging.StreamHandler()
	screen_handler.setFormatter(formatter)
	screen_handler.setLevel(logging.DEBUG)
	LOG.addHandler(screen_handler)
	LOG.setLevel(logging.DEBUG)
