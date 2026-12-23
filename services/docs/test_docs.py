"""Tests of the document service's own code; run: cd services/docs && python3 -m unittest"""
import http.server
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
from unittest import mock

os.environ['CACHE_DIR'] = tempfile.mkdtemp(prefix='docs-test-')   # before docs reads it
import docs  # noqa: E402
import reader  # noqa: E402

# A child that reserves address space it never uses, as Go and cairo do, writes a little,
# then asks for more writable memory than the limit allows.
# Private mappings, as Go's and glibc's are (Python's default is shared, which the limit
# does not count).
CHILD = '''
import mmap
private = mmap.MAP_PRIVATE | mmap.MAP_ANONYMOUS
reserved = mmap.mmap(-1, 2 << 30, private, prot=0)
used = mmap.mmap(-1, 64 << 20, private)
used.write(b'x' * (64 << 20))
print('reserved and used')
try:
    mmap.mmap(-1, 1 << 30, private)
    print('over the limit')
except OSError:
    print('stopped at the limit')
'''


class Limits(unittest.TestCase):
    def test_reserved_address_space_is_not_memory(self):
        old = docs.RENDER_MEMORY
        docs.RENDER_MEMORY = 512 << 20
        try:
            r = subprocess.run([sys.executable, '-I', '-c', CHILD], capture_output=True,
                               preexec_fn=docs._limits, timeout=60)
        finally:
            docs.RENDER_MEMORY = old
        self.assertEqual(r.stdout.decode().split('\n')[:2], ['reserved and used', 'stopped at the limit'],
                         r.stderr.decode()[-500:])


class Failures(unittest.TestCase):
    def setUp(self):
        docs.INDEX.unlink(missing_ok=True)
        docs.make_index()

    def job(self, doc):
        return {'user': 'u', 'doc': doc, 'version': '1', 'name': doc}

    def test_failed_is_tried_again_after_an_update(self):
        docs.index(self.job('good'), ['text'], '')
        docs.index(self.job('bad'), [], '', failed=True)
        self.assertEqual(docs.known('u'), {'good': '1', 'bad': '1'}, 'not again in the same build')
        old = docs.BUILD
        docs.BUILD = 'another build'
        try:
            self.assertEqual(docs.known('u'), {'good': '1'}, 'again after an update')
        finally:
            docs.BUILD = old

    def test_an_index_from_before(self):
        # the table as it was: no failed column; one document read with text, one failed
        # (no copy, no text), one written on and read (a copy)
        docs.INDEX.unlink()
        c = sqlite3.connect(docs.INDEX)
        c.execute('CREATE TABLE docs (user TEXT, doc TEXT, version TEXT, name TEXT, key TEXT, '
                  'read INTEGER NOT NULL DEFAULT 1, PRIMARY KEY (user, doc))')
        c.execute('CREATE VIRTUAL TABLE pages USING fts5(text, user UNINDEXED, doc UNINDEXED, page UNINDEXED)')
        c.executemany('INSERT INTO docs VALUES (?, ?, ?, ?, ?, 1)',
                      [('u', 'book', '1', 'book', ''), ('u', 'broken', '1', 'broken', ''), ('u', 'notes', '1', 'notes', 'k')])
        c.execute("INSERT INTO pages VALUES ('some text', 'u', 'book', 1)")
        c.commit()
        c.close()
        docs.make_index()
        self.assertEqual(docs.known('u'), {'book': '1', 'notes': '1'})


class ModelDown(unittest.TestCase):
    """Ollama down, without the model or failing: not the document's fault."""

    def setUp(self):
        reader._down_until = 0.0
        docs.INDEX.unlink(missing_ok=True)
        docs.make_index()
        for d in (docs.DONE, docs.PLAIN, docs.WORK):
            d.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        reader._down_until = 0.0

    def test_unreachable(self):
        with mock.patch.object(reader, 'OLLAMA', 'http://127.0.0.1:9'):
            with self.assertRaises(reader.ModelUnavailable):
                reader.ask(b'png')
            # for a while after, at once and without asking
            with mock.patch('urllib.request.urlopen', side_effect=AssertionError('asked again')):
                with self.assertRaises(reader.ModelUnavailable):
                    reader.ask(b'png')

    def test_answers(self):
        statuses = [404, 500, 400]      # no such model, Ollama's trouble, this request's fault

        class Answer(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers['Content-Length']))
                self.send_response(statuses.pop(0))
                self.end_headers()
                self.wfile.write(b'no')

            def log_message(self, *args):
                pass

        server = http.server.HTTPServer(('127.0.0.1', 0), Answer)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with mock.patch.object(reader, 'OLLAMA', 'http://127.0.0.1:%d' % server.server_port):
                for code in (404, 500):
                    reader._down_until = 0.0
                    with self.assertRaises(reader.ModelUnavailable, msg=code):
                        reader.ask(b'png')
                reader._down_until = 0.0
                with self.assertRaises(urllib.error.HTTPError):
                    reader.ask(b'png')
                self.assertEqual(reader._down_until, 0.0, 'a bad request is not the model down')
        finally:
            server.shutdown()
            server.server_close()

    def test_document_left_unread(self):
        job = {'key': 'k', 'user': 'u', 'doc': 'd', 'version': '1', 'name': 'd'}

        def render(archive, info=False):
            return {'name': 'd', 'type': 'notebook', 'pages': 1, 'written': [1]} if info else b'%PDF-1.4'

        with mock.patch.object(docs, 'rmrender', render), mock.patch.object(docs, 'log'), \
             mock.patch.object(docs, 'page_texts', lambda pdf, page=None: ['']):
            for error, known in ((reader.ModelUnavailable('down'), {}), (RuntimeError('a bad page'), {'d': '1'})):
                (docs.WORK / 'k.rmdoc').write_bytes(b'archive')
                with mock.patch.object(reader, 'read_pdf', side_effect=error):
                    docs.read(job)
                self.assertEqual(docs.known('u'), known, repr(error))


class Why(unittest.TestCase):
    def test_go_out_of_memory(self):
        err = (b'time="2026-12-10T16:33:23Z" level=info msg=template\n'
               b'runtime: out of memory: cannot allocate 117440512-byte block (720207872 in use)\n'
               b'fatal error: out of memory\n\ngoroutine 1 gp=0xc000002380 m=22 [running]:\n'
               b'runtime.throw({0x9a06fe?, 0x3700?})\n\truntime/mgc.go:1373 +0x105\n')
        self.assertEqual(docs._why(err), 'runtime: out of memory: cannot allocate 117440512-byte block (720207872 in use)')

    def test_panic_and_own_message(self):
        self.assertEqual(docs._why(b'panic: runtime error: index out of range\n\ngoroutine 1\n\tmain.go:3\n'),
                         'panic: runtime error: index out of range')
        self.assertEqual(docs._why(b'time="x" level=warning msg="page 1 blank"\nrmrender: not an .rmdoc archive\n'),
                         'rmrender: not an .rmdoc archive')

    def test_other_output(self):
        self.assertEqual(docs._why(b'first\nlast\n'), 'last')
        self.assertEqual(docs._why(b''), 'no message')


if __name__ == '__main__':
    unittest.main()
