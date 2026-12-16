"""The campus proxy setting: requests go through it for http and https."""
import base64
import http.server
import os
import re
import tempfile
import threading
import unittest
import urllib.error
from unittest import mock

import xlibris.default_settings
import xlibris.settings as xlsettings
import xlibris.www as www


class RecordingProxy(http.server.BaseHTTPRequestHandler):
    """Records each request line and its proxy credentials, then refuses it"""
    requests = []

    def refuse(self):
        auth = self.headers.get('Proxy-Authorization', '')
        if auth.startswith('Basic '):
            auth = base64.b64decode(auth[6:]).decode()
        self.requests.append((self.requestline, auth))
        self.send_response(502)
        self.send_header('Content-Length', '0')
        self.end_headers()

    do_GET = do_CONNECT = refuse

    def log_message(self, *args):
        pass


class ProxyTests(unittest.TestCase):
    def setUp(self):
        RecordingProxy.requests = []
        self.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), RecordingProxy)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        # Settings change module globals in www: put them back afterwards
        for name in ('proxy_user', 'proxy_password', 'proxy_address', 'proxy_port'):
            self.addCleanup(setattr, www, name, getattr(www, name))

    def use_proxy(self, user=None, password=None):
        www.proxy_address, www.proxy_port = self.server.server_address
        www.proxy_user, www.proxy_password = user, password

    def fetch(self, url):
        with self.assertRaises(urllib.error.URLError) as raised:
            www.get_response(url, 'xlibris-test')
        if hasattr(raised.exception, 'close'):
            raised.exception.close()
        return RecordingProxy.requests[-1]

    def test_http_goes_through_the_proxy(self):
        self.use_proxy()
        self.assertEqual(self.fetch('http://journal.example.org/a'),
                         ('GET http://journal.example.org/a HTTP/1.1', ''))

    def test_https_is_tunnelled_through_the_proxy(self):
        self.use_proxy()
        self.assertEqual(self.fetch('https://journal.example.org/a'),
                         ('CONNECT journal.example.org:443 HTTP/1.1', ''))

    def test_credentials_are_sent(self):
        self.use_proxy('student', 'p@ss:word/1')
        self.assertEqual(self.fetch('https://journal.example.org/a')[1], 'student:p@ss:word/1')

    def test_no_proxy_by_default(self):
        self.assertIsNone(www.proxy_handler())

    def test_settings_template_example_works_when_uncommented(self):
        with open(xlibris.default_settings.__file__, encoding='utf-8') as f:
            template = f.read()
        block = template[template.index('#import xlibris.www as www'):template.index('#www.proxy_port = 8080')]
        source = re.sub(r'(?m)^#(?=import |www\.)', '', block + '#www.proxy_port = 8080\n')
        with tempfile.NamedTemporaryFile('w', suffix='.py', delete=False) as rc:
            rc.write(source)
        self.addCleanup(os.unlink, rc.name)
        with mock.patch.object(www, 'proxy_address', None):
            xlsettings.read_settings(rc.name)
            self.assertEqual(www.proxy_handler().proxies,
                             {'http': 'http://your_user_name:your_password@proxy.example.com:8080',
                              'https': 'http://your_user_name:your_password@proxy.example.com:8080'})
