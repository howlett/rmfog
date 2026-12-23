#!/usr/bin/env python3
"""rmfog's fetch service, beside the server: given an address, it answers with a document
for the tablet.  A PDF or an EPUB is fetched as it is; any other page is printed to PDF by
a headless Firefox, on paper the size of the tablet's screen, so the text comes out at a
size to read there.

A browser loading whatever address it is given is the riskiest program in rmfog, so it
runs here: in a container that holds no documents, as a new Firefox with an empty profile
for each page, killed after RUN_SECONDS.  Every request the page makes is checked before
it leaves (BiDi's network intercept): http and https only, and only to public addresses
unless FETCH_LOCAL is set, so a page cannot read the house's own services into its PDF.
The check resolves a name a moment before the fetch does; a name that changes its answer
in between gets through.  Python's standard library and Firefox only.

    POST /fetch     {"url": "https://..."}: the document.  Content-Type says which
                    (application/pdf, application/epub+zip); X-Name is its name,
                    percent-encoded: the page's title, or the file's name
                    422 with the reason when it cannot be fetched or is refused
    GET  /health

Environment: PORT (8300); FIREFOX (firefox-esr); PAGE_WIDTH, PAGE_HEIGHT and PAGE_MARGIN,
the paper in cm (17.97 x 23.96, the Paper Pro's screen: 1620 x 2160 at 229 to the inch;
margin 1); LOAD_SECONDS (30), how long a page may load before it is printed as it is;
RUN_SECONDS (120), a page's limit in all; MAX_BYTES (200 MiB), the largest document;
FETCH_LOCAL=1 allows private and loopback addresses.
"""
import base64
import email.message
import ipaddress
import json
import os
import select
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, unquote, urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from websocket import WebSocket  # noqa: E402 - beside this file

PORT = int(os.environ.get('PORT', '8300'))
FIREFOX = os.environ.get('FIREFOX', 'firefox-esr')
PAGE_WIDTH = float(os.environ.get('PAGE_WIDTH', '17.97'))
PAGE_HEIGHT = float(os.environ.get('PAGE_HEIGHT', '23.96'))
PAGE_MARGIN = float(os.environ.get('PAGE_MARGIN', '1'))
LOAD_SECONDS = int(os.environ.get('LOAD_SECONDS', '30'))
RUN_SECONDS = int(os.environ.get('RUN_SECONDS', '120'))
MAX_BYTES = int(os.environ.get('MAX_BYTES', str(200 << 20)))
LOCAL = os.environ.get('FETCH_LOCAL', '') not in ('', '0')
START_SECONDS = 60              # for Firefox to start listening
SETTLE_SECONDS = 1              # after the load, for what the page fetches late
# some sites refuse a client that does not look like a browser
AGENT = 'Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0'
# what a page may load without the network; anything else but http and https is refused
INTERNAL = ('data', 'blob', 'about')
KINDS = {'pdf': 'application/pdf', 'epub': 'application/epub+zip'}

printing = threading.Lock()     # one Firefox at a time


class Refused(Exception):
    """An address this service will not fetch, or could not; the message says why."""


def log(*words):
    print(time.strftime('%Y-%m-%d %H:%M:%S'), *words, file=sys.stderr, flush=True)


# --- which addresses ---------------------------------------------------------------------

def check(url, seen=None):
    """Refuse an address that is not http or https, or (unless FETCH_LOCAL) whose host is
    not a public one.  seen keeps the hosts already checked for this page."""
    parts = urlparse(url)
    if parts.scheme not in ('http', 'https') or not parts.hostname:
        raise Refused('only http and https addresses are fetched')
    host = parts.hostname
    if LOCAL or (seen is not None and host in seen):
        return
    try:
        found = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError:
        raise Refused('no such host: %s' % host)
    for entry in found:
        if not ipaddress.ip_address(entry[4][0].split('%')[0]).is_global:
            raise Refused('%s is not a public address' % host)
    if seen is not None:
        seen.add(host)


class CheckedRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


# --- a file fetched as it is -------------------------------------------------------------

def kind_of(head, ctype):
    """'pdf' or 'epub' for a file to fetch as it is, by how it starts; None for a page."""
    if head.startswith(b'%PDF-'):
        return 'pdf'
    if head.startswith(b'PK') and ctype == KINDS['epub']:
        return 'epub'
    return None


def file_name(url, headers):
    """A fetched file's name without its extension: the one the site gives it, else the
    end of its address, else the host."""
    m = email.message.Message()
    m['Content-Disposition'] = headers.get('Content-Disposition', '')
    name = m.get_filename() or unquote(urlparse(url).path.rstrip('/').rsplit('/', 1)[-1])
    name = name.replace('\\', '/').rsplit('/', 1)[-1]
    if name.lower().endswith(('.pdf', '.epub')):
        name = name.rsplit('.', 1)[0]
    return name or urlparse(url).hostname


def direct(url):
    """Fetch the address if it is a PDF or an EPUB: (kind, name, bytes).  None when it is
    something else, or cannot be fetched this way: the browser tries it then."""
    opener = urllib.request.build_opener(CheckedRedirects)
    req = urllib.request.Request(url, headers={'User-Agent': AGENT, 'Accept': '*/*'})
    try:
        with opener.open(req, timeout=LOAD_SECONDS) as r:
            head = r.read(5)
            kind = kind_of(head, r.headers.get_content_type())
            if not kind:
                return None
            data = head + r.read(MAX_BYTES)
            if len(data) > MAX_BYTES:
                raise Refused('larger than %d MB' % (MAX_BYTES >> 20))
            return kind, file_name(r.url, r.headers), data
    except (urllib.error.URLError, OSError, ValueError) as e:
        log('fetching it directly: %s; trying the browser' % e)
        return None


# --- a page, printed ---------------------------------------------------------------------

class Firefox:
    """A headless Firefox with an empty profile, spoken to over WebDriver BiDi, that
    checks every request its page makes.  Use it in a with: leaving kills it and removes
    its profile."""

    def __enter__(self):
        self.home = tempfile.mkdtemp(prefix='fetch-')
        os.mkdir(os.path.join(self.home, 'profile'))    # Firefox does not make it
        self.deadline = time.time() + RUN_SECONDS
        self.seq = 0
        self.seen = set()
        self.refused = 0
        self.status = 0             # the site's answer for the page itself
        self.ws = None
        self.ctx = None
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            port = s.getsockname()[1]
        self.out = open(os.path.join(self.home, 'log'), 'wb')
        env = dict(os.environ, HOME=self.home, MOZ_HEADLESS='1')
        self.child = subprocess.Popen(
            [FIREFOX, '--headless', '--no-remote', '--profile', os.path.join(self.home, 'profile'),
             '--remote-debugging-port', str(port), 'about:blank'],
            stdout=self.out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env,
            start_new_session=True)
        try:
            self._connect(port)
        except BaseException:
            self.__exit__()
            raise
        return self

    def __exit__(self, *exc):
        # its whole process group: the content processes with it
        try:
            os.killpg(self.child.pid, 9)
        except OSError:
            pass
        self.child.wait()
        if self.ws:
            self.ws.sock.close()
        self.out.close()
        shutil.rmtree(self.home, ignore_errors=True)

    def _connect(self, port):
        end = time.time() + START_SECONDS
        while True:
            try:
                self.ws = WebSocket('127.0.0.1', port, '/session')
                break
            except OSError:
                if self.child.poll() is not None or time.time() > end:
                    raise Refused('the browser did not start')
                time.sleep(0.2)
        self.cmd('session.new', {'capabilities': {}})
        self.cmd('session.subscribe', {'events': ['network.beforeRequestSent',
                                                 'network.responseCompleted']})
        self.cmd('network.addIntercept', {'phases': ['beforeRequestSent']})
        self.ctx = self.cmd('browsingContext.getTree', {})['contexts'][0]['context']

    def _send(self, method, params):
        self.seq += 1
        self.ws.send(json.dumps({'id': self.seq, 'method': method, 'params': params}))
        return self.seq

    def _next(self, until):
        """The next message from Firefox, or None when none came by until.  A request the
        page wants to make is answered here: let through, or failed."""
        if not self.ws.rest:
            wait = min(until, self.deadline) - time.time()
            if wait <= 0 or not select.select([self.ws.sock], [], [], wait)[0]:
                if time.time() >= self.deadline:
                    raise Refused('took over %d s' % RUN_SECONDS)
                return None
        m = json.loads(self.ws.recv())
        if m.get('method') == 'network.beforeRequestSent' and m['params'].get('isBlocked'):
            request = m['params']['request']
            try:
                if urlparse(request['url']).scheme not in INTERNAL:
                    check(request['url'], self.seen)
                self._send('network.continueRequest', {'request': request['request']})
            except Refused:
                self.refused += 1
                self._send('network.failRequest', {'request': request['request']})
        elif m.get('method') == 'network.responseCompleted' and m['params'].get('navigation') \
                and m['params'].get('context') == self.ctx:
            self.status = m['params']['response'].get('status', 0)
        return m

    def cmd(self, method, params, seconds=RUN_SECONDS):
        """Send a command and wait for its answer; TimeoutError after seconds."""
        mine = self._send(method, params)
        until = time.time() + seconds
        while True:
            m = self._next(until)
            if m is None:
                raise TimeoutError(method)
            if m.get('id') == mine:
                if m.get('type') == 'error':
                    raise Refused('%s: %s' % (m.get('error'), m.get('message')))
                return m.get('result')

    def settle(self, seconds):
        """Answer the page's requests for a while."""
        until = time.time() + seconds
        while self._next(until) is not None or time.time() < until:
            pass

    def js(self, expression):
        r = self.cmd('script.evaluate', {'expression': expression, 'target': {'context': self.ctx},
                                         'awaitPromise': True, 'resultOwnership': 'none'}, 10)
        return r.get('result', {}).get('value')


def printed(url):
    """Print the page at url to PDF: (name, bytes).  A page still loading after
    LOAD_SECONDS is printed as it stands."""
    with printing, Firefox() as fox:
        try:
            fox.cmd('browsingContext.navigate', {'context': fox.ctx, 'url': url, 'wait': 'complete'},
                    LOAD_SECONDS)
        except TimeoutError:
            log('still loading after %d s, printed as it is: %s' % (LOAD_SECONDS, url))
        except Refused as e:
            raise Refused('the page did not load (%s)' % e)
        if fox.js('location.href') in (None, 'about:blank'):
            raise Refused('the page did not load')
        if fox.status >= 400:
            raise Refused('the site answered %d' % fox.status)
        try:
            # pictures that wait to be scrolled to
            fox.js('window.scrollTo(0, document.documentElement.scrollHeight)')
            fox.settle(SETTLE_SECONDS)
            name = fox.js('document.title')
        except TimeoutError:
            name = None
        r = fox.cmd('browsingContext.print', {
            'context': fox.ctx, 'background': True, 'shrinkToFit': True,
            'page': {'width': PAGE_WIDTH, 'height': PAGE_HEIGHT},
            'margin': dict.fromkeys(('top', 'bottom', 'left', 'right'), PAGE_MARGIN)})
        if fox.refused:
            log('refused %d of the page\'s requests: %s' % (fox.refused, url))
    pdf = base64.b64decode(r['data'])
    if len(pdf) > MAX_BYTES:
        raise Refused('larger than %d MB' % (MAX_BYTES >> 20))
    return (name or '').strip() or urlparse(url).hostname, pdf


def fetch(url):
    """The document for an address: (kind, name, bytes)."""
    check(url)
    got = direct(url)
    if got:
        return got
    name, pdf = printed(url)
    return 'pdf', name, pdf


# --- the HTTP side -----------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def answer(self, code, data, ctype='text/plain; charset=utf-8', name=None):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        if name:
            self.send_header('X-Name', quote(name))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == '/health':
            return self.answer(200, b'ok\n')
        self.answer(404, b'not here\n')

    def do_POST(self):
        if self.path != '/fetch':
            return self.answer(404, b'not here\n')
        try:
            url = json.loads(self.rfile.read(int(self.headers.get('Content-Length', 0))))['url']
            if not isinstance(url, str):
                raise ValueError
        except (ValueError, KeyError, TypeError):
            return self.answer(400, b'a JSON body with a url, please\n')
        start = time.time()
        try:
            kind, name, data = fetch(url)
        except Refused as e:
            log('refused %s: %s' % (url, e))
            return self.answer(422, (str(e) + '\n').encode())
        except Exception as e:  # noqa: BLE001 - the log says why; the service carries on
            log('failed %s: %r' % (url, e))
            return self.answer(422, b'could not fetch it\n')
        log('fetched %s: %s, %d bytes in %.0f s' % (url, kind, len(data), time.time() - start))
        self.answer(200, data, KINDS[kind], name)


if __name__ == '__main__':
    log('fetch: printing with %s on %g x %g cm, on port %d%s'
        % (FIREFOX, PAGE_WIDTH, PAGE_HEIGHT, PORT, ', local addresses allowed' if LOCAL else ''))
    ThreadingHTTPServer(('', PORT), Handler).serve_forever()
