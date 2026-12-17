"""
Requests to the web services xlibris uses (CrossRef, DataCite, doi.org,
OpenAlex, arXiv and Unpaywall) made as their etiquette asks: each names
xlibris, its version, its page and the user's email; they go one at a
time, spaced as each service asks; and when a service is busy, xlibris
waits as long as it is told to before trying again.

Only if a service refuses xlibris's own header (HTTP 403) is it asked once
more with the browser header, the browser_user_agent setting; that
service is then sent the browser header from the start.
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
# Seconds between requests to the same service
MIN_INTERVAL = 0.25
# Services that ask for more: arXiv's API terms ask for 3 seconds
HOST_INTERVALS = {
    'export.arxiv.org': 3.0,
    'arxiv.org': 3.0,
    # ORCID's public API allows far more; a check of every person needn't hurry
    'pub.orcid.org': 0.5,
}
# Times a request is retried when a service is busy, and the longest wait
MAX_RETRIES = 3
MAX_WAIT = 60
TIMEOUT = 60
# When each service was last asked: {host: time.monotonic()}
_last_request = {}
# Services that refused xlibris's header and are sent the browser's
_browser_hosts = set()

# The header sent when a service refuses xlibris's own: an academic who
# never updates their browser.  browser_user_agent in the settings
# replaces it, and None there turns the second try off.
BROWSER_USER_AGENT = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10.8; rv:24.0) Gecko/20100101 Firefox/24.0'

EMAIL = re.compile(r'^[^@\s;()<>]+@[^@\s;()<>]+\.[^@\s;()<>]+$')


class ServiceError(Exception):
    """A service couldn't be reached or refused: code and body, its answer's, if it gave one"""
    def __init__(self, message, code=None, body=None):
        Exception.__init__(self, message)
        self.code = code
        self.body = body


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


def browser_user_agent():
    """The header for the second try, or None when it is turned off"""
    from . import settings as xlsettings
    return getattr(getattr(xlsettings, 'settings', None), 'browser_user_agent', BROWSER_USER_AGENT)


def host_of(url):
    return urllib.parse.urlsplit(url).netloc.lower()


def _pace(host):
    last = _last_request.get(host)
    if last is not None:
        wait = HOST_INTERVALS.get(host, MIN_INTERVAL) - (time.monotonic() - last)
        if wait > 0:
            time.sleep(wait)
    _last_request[host] = time.monotonic()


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


def open_url(url, accept=None):
    """
    The response for url, or None if there is nothing there (404).  accept
    is the Accept header, for services such as doi.org that answer in the
    format asked for.  Raises ServiceError if it can't be reached, refuses
    or stays busy.
    """
    host = host_of(url)
    browser = browser_user_agent()
    agent = browser if browser and host in _browser_hosts else user_agent()
    attempt = 0
    while True:
        headers = {'User-Agent': agent}
        if accept:
            headers['Accept'] = accept
        request = urllib.request.Request(url, headers=headers)
        _pace(host)
        LOG.debug("Fetching %s", url)
        try:
            return urllib.request.urlopen(request, timeout=TIMEOUT)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if e.code == 403 and browser and agent != browser:
                LOG.info('%s refused xlibris, trying again as a browser', host)
                agent = browser
                _browser_hosts.add(host)
                continue
            if e.code in (429, 503) and attempt < MAX_RETRIES:
                wait = _retry_after(e.headers.get('Retry-After'), attempt)
                LOG.warning('%s is busy (%s); trying again in %d seconds',
                            urllib.parse.urlsplit(url).netloc, e.code, wait)
                time.sleep(wait)
                attempt += 1
                continue
            try:
                body = e.read().decode('utf-8', 'replace')
            except Exception:
                body = None
            raise ServiceError('%s answered %s %s' % (urllib.parse.urlsplit(url).netloc, e.code, e.reason),
                               e.code, body)
        except (urllib.error.URLError, OSError) as e:
            raise ServiceError('%s could not be reached: %s'
                               % (urllib.parse.urlsplit(url).netloc, getattr(e, 'reason', e)))


def get(url, accept=None):
    """The text at url, or None if there is nothing there"""
    response = open_url(url, accept)
    if response is None:
        return None
    with response:
        return response.read().decode('utf-8')



