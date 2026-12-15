"""
Legal open-access copies of articles, from Unpaywall (https://unpaywall.org).
Unpaywall requires an email with each request, so nothing is asked without
the user_email setting.
"""
import json
import os
import shutil
import tempfile
import urllib.parse

from . import LOG
from . import client

UNPAYWALL_URL = 'https://api.unpaywall.org/v2/%s?%s'


def fetch(doi):
    """Unpaywall's JSON record for a DOI, or None"""
    if not client.user_email:
        LOG.debug('No user_email set, so Unpaywall is not asked')
        return None
    url = UNPAYWALL_URL % (urllib.parse.quote(doi, safe='/'),
                           urllib.parse.urlencode({'email': client.user_email}))
    try:
        return client.get(url)
    except client.ServiceError as e:
        LOG.warning('Asking Unpaywall about %s: %s', doi, e)
        return None


def pdf_urls(doi):
    """The URLs of open-access PDFs of a DOI, Unpaywall's best first"""
    text = fetch(doi)
    if not text:
        return []
    try:
        record = json.loads(text)
    except ValueError:
        LOG.warning('Unpaywall sent something other than JSON for %s', doi)
        return []
    if not record.get('is_oa'):
        return []
    locations = [record.get('best_oa_location')] + list(record.get('oa_locations') or [])
    urls = []
    for location in locations:
        url = (location or {}).get('url_for_pdf')
        if url and url not in urls:
            urls.append(url)
    return urls


def download_pdf(url, directory):
    """
    Downloads a PDF into directory: the file's name, or None if url gives
    something other than a PDF or can't be reached.
    """
    try:
        response = client.open_url(url)
    except client.ServiceError as e:
        LOG.info('Downloading %s: %s', url, e)
        return None
    if response is None:
        return None
    with response, tempfile.NamedTemporaryFile(suffix='.pdf', dir=directory, delete=False) as f:
        start = response.read(1024)
        if not start.startswith(b'%PDF'):
            # Often a page asking to log in or prove that you are human
            LOG.info('%s is not a PDF', url)
            name = None
        else:
            f.write(start)
            shutil.copyfileobj(response, f)
            name = f.name
    if name is None:
        os.unlink(f.name)
    return name


def get_pdf(doi, directory):
    """An open-access PDF of doi downloaded into directory, or None"""
    for url in pdf_urls(doi):
        pdf = download_pdf(url, directory)
        if pdf:
            LOG.info('Downloaded an open-access PDF from %s', url)
            return pdf
    return None
