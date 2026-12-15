"""
Requests to the web services xlibris uses, CrossRef and Unpaywall, made as
their etiquette asks: each names xlibris, its version, its page and the
user's email; they go one at a time; and when a service is busy, xlibris
waits as long as it is told to before trying again.
"""
import email.utils
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from . import LOG, PROJECT_URL, __version__

# The user's email, from the user_email setting, or None
user_email = None
# Seconds between requests
MIN_INTERVAL = 0.25
# Times a request is retried when a service is busy, and the longest wait
MAX_RETRIES = 3
MAX_WAIT = 60
TIMEOUT = 60
_last_request = None

EMAIL = re.compile(r'^[^@\s;()<>]+@[^@\s;()<>]+\.[^@\s;()<>]+$')


class ServiceError(Exception):
    pass


def set_user_email(address):
    """
    Sets the email sent with requests, or clears it for None or ''.
    Returns False, and sends none, for something that isn't an email.
    """
    global user_email
    address = (address or '').strip()
    if address and not EMAIL.match(address):
        user_email = None
        return False
    user_email = address or None
    return True


def user_agent():
    """In the form CrossRef asks for: Name/Version (URL; mailto:email)"""
    contact = '; mailto:%s' % user_email if user_email else ''
    return 'xlibris/%s (%s%s)' % (__version__, PROJECT_URL, contact)


def _pace():
    global _last_request
    if _last_request is not None:
        wait = MIN_INTERVAL - (time.monotonic() - _last_request)
        if wait > 0:
            time.sleep(wait)
    _last_request = time.monotonic()


def _retry_after(value, attempt):
    """Seconds to wait: from a Retry-After header if there is one"""
    wait = None
    if value:
        value = value.strip()
        if value.isdigit():
            wait = int(value)
        else:
            try:
                wait = email.utils.parsedate_to_datetime(value).timestamp() - time.time()
            except (TypeError, ValueError):
                wait = None
    if wait is None or wait < 0:
        wait = 2 ** (attempt + 1)
    return min(wait, MAX_WAIT)


def open_url(url):
    """
    The response for url, or None if there is nothing there (404).  Raises
    ServiceError if it can't be reached or stays busy.
    """
    request = urllib.request.Request(url, headers={'User-Agent': user_agent()})
    for attempt in range(MAX_RETRIES + 1):
        _pace()
        LOG.debug("Fetching %s", url)
        try:
            return urllib.request.urlopen(request, timeout=TIMEOUT)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if e.code in (429, 503) and attempt < MAX_RETRIES:
                wait = _retry_after(e.headers.get('Retry-After'), attempt)
                LOG.warning('%s is busy (%s); trying again in %d seconds',
                            urllib.parse.urlsplit(url).netloc, e.code, wait)
                time.sleep(wait)
                continue
            raise ServiceError('%s answered %s %s' % (urllib.parse.urlsplit(url).netloc, e.code, e.reason))
        except (urllib.error.URLError, OSError) as e:
            raise ServiceError('%s could not be reached: %s'
                               % (urllib.parse.urlsplit(url).netloc, getattr(e, 'reason', e)))


def get(url):
    """The text at url, or None if there is nothing there"""
    response = open_url(url)
    if response is None:
        return None
    with response:
        return response.read().decode('utf-8')



