#!/usr/bin/env python3
"""rmfog's document service, beside the server: it renders documents to PDF, reads their
handwriting with a vision model, and indexes their text for the web page's search, so
that no parser of what tablets and users send runs inside the server.

The server hands it a document as an .rmdoc archive, the document's raw files.  rmrender
(render/ in this tree) turns that into a PDF, run as a child process with a time, memory
and CPU limit, so a page that crashes or runs away costs that run.  reader.py reads the
pages with writing on them and lays the text over them, invisible, where a PDF viewer
finds and selects it.  Debian's tools and Python's standard library only.

    POST /render?user=&doc=     an .rmdoc: the PDF, the searchable copy if this version
                                was read, else a plain rendering (quick: no model)
    POST /doc?user=&doc=&version=&name=
                                an .rmdoc to read: rendered, read and indexed in the
                                background, one at a time; 202
    GET  /known?user=           {doc: version} of the user's documents read to the end
    POST /prune?user=           a JSON list of the user's documents: any other leaves the index
    GET  /search?user=&q=       [{doc, name, page, snippet}], best first; page 0 for a match in
                                the name; the matched words in a snippet are between \\x02 and \\x03
    GET  /status, /health

Environment: OLLAMA_URL and OLLAMA_MODEL for the reader, CACHE_DIR (/cache), PORT (8200),
RMRENDER (the rmrender program), TEMPLATES_DIR (the server's page templates, if any),
RENDER_SECONDS (300) and RENDER_MEMORY (bytes, 4 GiB): each rendering's limits.
"""
import contextlib
import hashlib
import io
import json
import os
import re
import resource
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

CACHE = Path(os.environ.get('CACHE_DIR', '/cache'))
DONE = CACHE / 'pdf'            # searchable copies, by key
PLAIN = CACHE / 'plain'         # plain renderings for viewing, by key
WORK = CACHE / 'work'
INDEX = CACHE / 'index.db'
PORT = int(os.environ.get('PORT', '8200'))
RMRENDER = os.environ.get('RMRENDER', 'rmrender')
TEMPLATES_DIR = os.environ.get('TEMPLATES_DIR', '')
RENDER_SECONDS = int(os.environ.get('RENDER_SECONDS', '300'))
RENDER_MEMORY = int(os.environ.get('RENDER_MEMORY', str(4 << 30)))
KEEP_PLAIN = 200                # plain renderings kept for viewing
RESULTS = 50

# the reader's cache of pages read, in the cache volume unless set
os.environ.setdefault('VLM_CACHE_DIR', str(CACHE / 'pages'))
import reader  # noqa: E402 - reads VLM_CACHE_DIR when loaded

lock = threading.Condition()
queue = []              # documents waiting to be read
running = None          # the one being read


def log(*words):
    print(time.strftime('%Y-%m-%d %H:%M:%S'), *words, file=sys.stderr, flush=True)


# --- rendering ---------------------------------------------------------------------------

def key_of(archive):
    """A document's key: its files but the ones that change without the pages changing
    (the metadata, with its name and when it was last opened), so a rename or an opening
    on the tablet finds the copy made before."""
    h = hashlib.sha256()
    with zipfile.ZipFile(io.BytesIO(archive)) as z:
        for info in sorted(z.infolist(), key=lambda i: i.filename):
            if info.filename.endswith(('.metadata', '.local')) or info.is_dir():
                continue
            h.update(info.filename.encode() + b'\0' + hashlib.sha256(z.read(info)).digest())
    return h.hexdigest()[:32]


def _limits():
    """For rmrender's process: at most RENDER_MEMORY of memory, RENDER_SECONDS of CPU.

    The memory limit counts what the process can write (RLIMIT_DATA), not its address
    space: Go and cairo reserve far more address space than they use, and a 4 GiB cap on
    it stopped a 136 MB book with 720 MB in use; the book needs 1.2 GB."""
    resource.setrlimit(resource.RLIMIT_DATA, (RENDER_MEMORY, RENDER_MEMORY))
    resource.setrlimit(resource.RLIMIT_CPU, (RENDER_SECONDS, RENDER_SECONDS + 5))


def _why(stderr):
    """The line of rmrender's error output that says what went wrong: its own message,
    or Go's for a panic or a fatal error, not the stack trace after it."""
    lines = stderr.decode(errors='replace').strip().splitlines()
    for line in lines:
        if re.match(r'(rmrender:|panic:|fatal error:|runtime: )', line):
            return line
    return lines[-1] if lines else 'no message'


def rmrender(archive, info=False):
    """Run rmrender on an .rmdoc: its PDF, or with info its name, type and pages."""
    args = [RMRENDER] + (['-info'] if info else []) + (['-templates', TEMPLATES_DIR] if TEMPLATES_DIR else [])
    # MALLOC_ARENA_MAX: cairo's allocations share two arenas, not one a thread
    env = {'PATH': os.environ.get('PATH', '/usr/bin:/bin'), 'GOMEMLIMIT': str(RENDER_MEMORY // 2),
           'MALLOC_ARENA_MAX': '2'}
    try:
        r = subprocess.run(args, input=archive, capture_output=True, timeout=RENDER_SECONDS,
                           preexec_fn=_limits, env=env)
    except subprocess.TimeoutExpired:
        raise RuntimeError('rmrender took over %d s' % RENDER_SECONDS)
    if r.returncode != 0:
        raise RuntimeError('rmrender exited %d: %s' % (r.returncode, _why(r.stderr)))
    return json.loads(r.stdout) if info else r.stdout


def plain_copy(key, archive):
    """The document rendered without reading it: kept a while for viewing again."""
    path = PLAIN / (key + '.pdf')
    if path.exists():
        os.utime(path)
        return path.read_bytes()
    pdf = rmrender(archive)
    tmp = PLAIN / (key + '.tmp')
    tmp.write_bytes(pdf)
    tmp.replace(path)
    kept = sorted(PLAIN.glob('*.pdf'), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in kept[KEEP_PLAIN:]:
        old.unlink(missing_ok=True)
    return pdf


# --- the index ---------------------------------------------------------------------------

@contextlib.contextmanager
def db():
    c = sqlite3.connect(INDEX, timeout=30)
    try:
        with c:
            yield c
    finally:
        c.close()


def build():
    """What this document service is built of: a document that failed is tried again once
    it changes, as an update is what usually mends a failure."""
    h = hashlib.sha256()
    for f in (__file__, Path(__file__).with_name('reader.py'), shutil.which(RMRENDER)):
        with contextlib.suppress(OSError, TypeError):
            h.update(Path(f).read_bytes())
    return h.hexdigest()[:16]


BUILD = build()


def make_index():
    with db() as c:
        c.execute('PRAGMA journal_mode=WAL')
        c.execute('CREATE TABLE IF NOT EXISTS docs (user TEXT, doc TEXT, version TEXT, '
                  'name TEXT, key TEXT, read INTEGER NOT NULL DEFAULT 1, PRIMARY KEY (user, doc))')
        c.execute('CREATE VIRTUAL TABLE IF NOT EXISTS pages USING fts5(text, user UNINDEXED, '
                  'doc UNINDEXED, page UNINDEXED)')
        # failed: the build a document failed in (NULL when it was read whole).  An index
        # from before kept no failures: a document with no copy and no text may be one, so
        # it is tried once more.
        if 'failed' not in [col[1] for col in c.execute('PRAGMA table_info(docs)')]:
            c.execute('ALTER TABLE docs ADD COLUMN failed TEXT')
            c.execute("UPDATE docs SET failed = '' WHERE read = 1 AND key = '' AND NOT EXISTS "
                      '(SELECT 1 FROM pages WHERE pages.user = docs.user AND pages.doc = docs.doc)')


def page_texts(pdf, page=None):
    """Each page's text, in order: what it had and what the model read into it.  With page,
    that page's alone."""
    only = ['-f', str(page), '-l', str(page)] if page else []
    r = subprocess.run(['pdftotext', '-enc', 'UTF-8'] + only + [str(pdf), '-'],
                       capture_output=True, timeout=600)
    if r.returncode != 0:
        raise RuntimeError('pdftotext exited %d' % r.returncode)
    texts = r.stdout.decode('utf-8', 'replace').split('\f')
    return texts[:-1] if texts and not texts[-1].strip() else texts


def index(job, texts, key, failed=False):
    """Put a document's pages in the index in place of what it had there, as read; failed
    notes the build it failed in."""
    with db() as c:
        c.execute('DELETE FROM pages WHERE user = ? AND doc = ?', (job['user'], job['doc']))
        c.executemany('INSERT INTO pages (text, user, doc, page) VALUES (?, ?, ?, ?)',
                      [(t, job['user'], job['doc'], n) for n, t in enumerate(texts, 1) if t.strip()])
        c.execute('INSERT OR REPLACE INTO docs (user, doc, version, name, key, read, failed) '
                  'VALUES (?, ?, ?, ?, ?, 1, ?)',
                  (job['user'], job['doc'], job['version'], job['name'], key, BUILD if failed else None))
    prune_copies()


def index_page(job, page, text):
    """One page's text in the index while its document is read, so it is found before the
    rest is.  A document new to the index gets a row not yet read: until all of it is, the
    background pass sends it again."""
    with db() as c:
        c.execute('DELETE FROM pages WHERE user = ? AND doc = ? AND page = ?', (job['user'], job['doc'], page))
        if text.strip():
            c.execute('INSERT INTO pages (text, user, doc, page) VALUES (?, ?, ?, ?)', (text, job['user'], job['doc'], page))
        c.execute('INSERT OR IGNORE INTO docs (user, doc, version, name, key, read) VALUES (?, ?, ?, ?, ?, 0)',
                  (job['user'], job['doc'], job['version'], job['name'], ''))


def prune_copies():
    """Drop the searchable copies no document in the index has any more."""
    with db() as c:
        keep = {k for (k,) in c.execute('SELECT key FROM docs')}
    for pdf in DONE.glob('*.pdf'):
        if pdf.stem not in keep:
            pdf.unlink(missing_ok=True)


def known(user):
    """The documents read to the end, and the version read; one that failed in another
    build is left out, so the background pass sends it again."""
    with db() as c:
        return dict(c.execute('SELECT doc, version FROM docs WHERE user = ? AND read = 1 '
                              'AND (failed IS NULL OR failed = ?)', (user, BUILD)))


def prune(user, docs):
    keep = set(docs)
    with db() as c:
        gone = [d for (d,) in c.execute('SELECT doc FROM docs WHERE user = ?', (user,)) if d not in keep]
        for doc in gone:
            c.execute('DELETE FROM pages WHERE user = ? AND doc = ?', (user, doc))
            c.execute('DELETE FROM docs WHERE user = ? AND doc = ?', (user, doc))
    prune_copies()
    return len(gone)


def search(user, q):
    """The user's pages with every word of q, a word matching as a prefix; and documents
    whose name holds q."""
    words = re.findall(r'\w+', q)
    if not words:
        return []
    match = ' '.join('"%s"*' % w for w in words)
    with db() as c:
        named = c.execute('SELECT doc, name FROM docs WHERE user = ? AND name LIKE ? '
                          'ORDER BY name LIMIT ?', (user, '%' + q.strip() + '%', RESULTS)).fetchall()
        found = c.execute("SELECT pages.doc, docs.name, pages.page, "
                          "snippet(pages, 0, char(2), char(3), '…', 12) "
                          "FROM pages JOIN docs ON docs.user = pages.user AND docs.doc = pages.doc "
                          "WHERE pages MATCH ? AND pages.user = ? ORDER BY pages.rank LIMIT ?",
                          (match, user, RESULTS)).fetchall()
    return ([{'doc': d, 'name': n, 'page': 0, 'snippet': ''} for d, n in named] +
            [{'doc': d, 'name': n, 'page': p, 'snippet': ' '.join(s.split())} for d, n, p, s in found])


# --- reading, one document at a time -------------------------------------------------------

def enqueue(job, archive):
    """Queue a document to be read, unless it is queued already.  A newer version of the
    same document takes the place of one still waiting."""
    with lock:
        if (running and running['key'] == job['key']) or any(j['key'] == job['key'] for j in queue):
            return
        for old in [j for j in queue if j['doc'] == job['doc'] and j['user'] == job['user']]:
            queue.remove(old)
            (WORK / (old['key'] + '.rmdoc')).unlink(missing_ok=True)
        (WORK / (job['key'] + '.rmdoc')).write_bytes(archive)
        queue.append(job)
        log('queued %s (%d KB), %d waiting' % (job['name'] or job['doc'], len(archive) // 1024, len(queue)))
        lock.notify_all()


def read(job):
    """Render a document, read its pages with writing, and index it.  A document that
    fails is indexed with what text it has, the writing read before the failure included,
    and not tried again until it or this service changes."""
    src = WORK / (job['key'] + '.rmdoc')
    plain = WORK / (job['key'] + '.plain.pdf')
    out = WORK / (job['key'] + '.out.pdf')
    start = time.time()
    writing = {}            # page -> what the model read on it, as it is read
    try:
        done = DONE / (job['key'] + '.pdf')
        if done.exists():
            # read before, as another version (renamed, opened): only the index to update
            index(job, page_texts(done), job['key'])
            return
        archive = src.read_bytes()
        info = rmrender(archive, info=True)
        plain.write_bytes(rmrender(archive))
        if info['written']:
            def on_page(number, text):
                job['progress'] = 'page %d of %d' % (number, info['pages'])
                writing[number] = text
                index_page(job, number, page_texts(plain, number)[0] + '\n' + text)

            reader.read_pdf(plain, out, info['written'], on_page)
            out.replace(done)
            index(job, page_texts(done), job['key'])
        else:
            # nothing written on it: its own text is all there is, and no copy is needed
            index(job, page_texts(plain), '')
        log('read %s in %.0f s' % (job['name'] or job['doc'], time.time() - start))
    except reader.ModelUnavailable as e:
        # not the document's fault: left unread, so the next pass sends it again; the pages
        # read so far are kept by the reader and not read twice
        log('waiting for the model: %s stays unread (%s)' % (job['name'] or job['doc'], e))
    except Exception as e:  # noqa: BLE001 - the log says why; the document stays plain
        log('failed %s after %.0f s: %s' % (job['name'] or job['doc'], time.time() - start, e))
        with contextlib.suppress(Exception):
            texts = page_texts(plain) if plain.exists() else []
            for number, text in writing.items():
                texts += [''] * (number - len(texts))
                texts[number - 1] += '\n' + text
            index(job, texts, '', failed=True)
    finally:
        for f in (src, plain, out):
            f.unlink(missing_ok=True)


def worker():
    global running
    while True:
        with lock:
            while not queue:
                lock.wait()
            running = queue.pop(0)
        read(running)
        with lock:
            running = None
            lock.notify_all()


# --- the HTTP side -------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def answer(self, code, body, ctype='application/json'):
        if not isinstance(body, (bytes, str)):
            body = json.dumps(body, ensure_ascii=False)
        data = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def params(self):
        url = urlparse(self.path)
        q = parse_qs(url.query, keep_blank_values=True)
        return url.path, {k: v[0] for k, v in q.items()}

    def body(self):
        return self.rfile.read(int(self.headers.get('Content-Length', 0)))

    def do_GET(self):
        path, p = self.params()
        if path == '/health':
            return self.answer(200, 'ok\n', 'text/plain')
        if path == '/status':
            with lock:
                state = {'running': running, 'queue': queue}
            return self.answer(200, state)
        if path == '/known':
            return self.answer(200, known(p.get('user', '')))
        if path == '/search':
            return self.answer(200, search(p.get('user', ''), p.get('q', '')))
        self.answer(404, 'not here\n', 'text/plain')

    def do_POST(self):
        path, p = self.params()
        if path == '/prune':
            return self.answer(200, {'dropped': prune(p.get('user', ''), json.loads(self.body() or b'[]'))})
        if path not in ('/render', '/doc'):
            return self.answer(404, 'not here\n', 'text/plain')
        archive = self.body()
        try:
            key = key_of(archive)
        except (zipfile.BadZipFile, ValueError):
            return self.answer(400, 'not an .rmdoc archive\n', 'text/plain')
        if path == '/doc':
            job = {'key': key, 'user': p.get('user', ''), 'doc': p.get('doc', ''),
                   'version': p.get('version', ''), 'name': p.get('name', ''), 'since': time.time()}
            if not job['user'] or not job['doc']:
                return self.answer(400, 'user and doc, please\n', 'text/plain')
            enqueue(job, archive)
            return self.answer(202, 'queued\n', 'text/plain')
        done = DONE / (key + '.pdf')
        if done.exists():
            os.utime(done)
            return self.answer(200, done.read_bytes(), 'application/pdf')
        try:
            return self.answer(200, plain_copy(key, archive), 'application/pdf')
        except Exception as e:  # noqa: BLE001 - a document that will not render
            log('render %s: %s' % (p.get('doc', key), e))
            return self.answer(422, 'could not render it: %s\n' % e, 'text/plain')


if __name__ == '__main__':
    for d in (DONE, PLAIN, WORK):
        d.mkdir(parents=True, exist_ok=True)
    for stale in WORK.glob('*'):
        stale.unlink(missing_ok=True)
    make_index()
    threading.Thread(target=worker, daemon=True).start()
    log('documents: rendering with %s, reading with %s, on port %d'
        % (RMRENDER, os.environ.get('OLLAMA_MODEL', 'the default model'), PORT))
    ThreadingHTTPServer(('', PORT), Handler).serve_forever()
