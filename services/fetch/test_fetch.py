"""Tests for the fetch service:  cd services/fetch && python3 -m unittest

Which addresses are refused, a PDF fetched as it is, and (with a Firefox on this machine,
FIREFOX or firefox-esr or firefox; skipped without one) a page printed on the tablet's
paper, with the requests the page is not allowed left out.  The pages come from a server
on 127.0.0.1, started here; nothing is fetched from outside."""
import functools
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

import fetch

FIREFOX = next((f for f in (fetch.FIREFOX, 'firefox-esr', 'firefox') if shutil.which(f)), None)
PDF = b'%PDF-1.4\n% not much of one\n'
PAGE = b'''<!doctype html><title> Fog: a page </title><h1>heron reeds lantern</h1>
<iframe src="secret.html"></iframe><img src="file:///etc/hostname">'''


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


class Site(unittest.TestCase):
    """A folder of files served on 127.0.0.1, local addresses allowed."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        for name, data in (('page.html', PAGE), ('secret.html', b'<p>contraband</p>'),
                           ('paper.pdf', PDF), ('plain.txt', b'%PD not a PDF')):
            with open(os.path.join(cls.dir, name), 'wb') as f:
                f.write(data)
        cls.httpd = ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Quiet, directory=cls.dir))
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.base = 'http://127.0.0.1:%d/' % cls.httpd.server_port
        cls.patches = [mock.patch.object(fetch, 'LOCAL', True), mock.patch.object(fetch, 'log', lambda *a: None)]
        for p in cls.patches:
            p.start()

    @classmethod
    def tearDownClass(cls):
        for p in cls.patches:
            p.stop()
        cls.httpd.shutdown()
        cls.httpd.server_close()
        shutil.rmtree(cls.dir)


class Addresses(unittest.TestCase):
    def test_public_only(self):
        fetch.check('https://8.8.8.8/x')
        for url in ('http://127.0.0.1/', 'http://172.16.0.1/', 'http://10.0.0.8:8200/search',
                    'http://[::1]/', 'http://169.254.169.254/latest', 'http://0.0.0.0/',
                    'file:///etc/passwd', 'ftp://8.8.8.8/', 'about:config', 'http:///x', ''):
            with self.assertRaises(fetch.Refused, msg=url):
                fetch.check(url)

    def test_local_allowed_when_set(self):
        with mock.patch.object(fetch, 'LOCAL', True):
            fetch.check('http://127.0.0.1/')
            with self.assertRaises(fetch.Refused):
                fetch.check('file:///etc/passwd')

    def test_names(self):
        self.assertEqual(fetch.file_name('https://a.example/p/My%20Paper.PDF', {}), 'My Paper')
        self.assertEqual(fetch.file_name('https://a.example/get?id=3',
                                         {'Content-Disposition': 'attachment; filename="../up/x.pdf"'}), 'x')
        self.assertEqual(fetch.file_name('https://a.example/', {}), 'a.example')


class Files(Site):
    def test_pdf_as_it_is(self):
        self.assertEqual(fetch.fetch(self.base + 'paper.pdf'), ('pdf', 'paper', PDF))

    def test_not_a_file(self):
        self.assertIsNone(fetch.direct(self.base + 'plain.txt'))
        self.assertIsNone(fetch.direct(self.base + 'missing.pdf'))

    def test_too_large(self):
        with mock.patch.object(fetch, 'MAX_BYTES', 10), self.assertRaises(fetch.Refused):
            fetch.direct(self.base + 'paper.pdf')


@unittest.skipUnless(FIREFOX and shutil.which('pdftotext'), 'needs Firefox and poppler-utils')
class Pages(Site):
    def printed(self, name):
        with mock.patch.object(fetch, 'FIREFOX', FIREFOX):
            kind, title, pdf = fetch.fetch(self.base + name)
        self.assertEqual(kind, 'pdf')
        with tempfile.NamedTemporaryFile(suffix='.pdf') as f:
            f.write(pdf)
            f.flush()
            text = subprocess.run(['pdftotext', f.name, '-'], capture_output=True, check=True).stdout.decode()
            info = subprocess.run(['pdfinfo', f.name], capture_output=True, check=True).stdout.decode()
        return title, text, info

    def test_page_on_the_tablets_paper(self):
        title, text, info = self.printed('page.html')
        self.assertEqual(title, 'Fog: a page')
        self.assertIn('heron reeds lantern', text)
        self.assertIn('contraband', text)           # the frame, allowed here
        self.assertRegex(info, r'Page size:\s+5(09|10)(\.\d+)? x 6(79|80)')     # 17.97 x 23.96 cm

    def test_refused_requests_left_out(self):
        real = fetch.check

        def no_secrets(url, seen=None):
            if 'secret' in url:
                raise fetch.Refused('not this one')
            real(url, seen)

        with mock.patch.object(fetch, 'check', no_secrets):
            title, text, info = self.printed('page.html')
        self.assertIn('heron reeds lantern', text)
        self.assertNotIn('contraband', text)

    def test_no_page(self):
        with mock.patch.object(fetch, 'FIREFOX', FIREFOX), self.assertRaises(fetch.Refused):
            fetch.fetch(self.base + 'missing.html')
        self.assertFalse([d for d in os.listdir(tempfile.gettempdir()) if d.startswith('fetch-')])


if __name__ == '__main__':
    unittest.main()
