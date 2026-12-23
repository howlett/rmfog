"""+ Link: a web page added by its address comes out as a PDF named by its title, on the
tablet's paper, in the folder shown; a PDF's address adds the PDF as it is; an address the
fetch service refuses says why.  The pages come from a site run.sh serves on this machine
(SITE_URL)."""
import http.cookiejar
import json
import os
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from common import *

SITE = os.environ.get('SITE_URL', '')
if not SITE:
    print('SKIP link: no SITE_URL')
    sys.exit(0)
jar = http.cookiejar.CookieJar()
web = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))


def api(method, path, data=None):
    req = urllib.request.Request(BASE + '/ui/api' + path, data=data, method=method,
                                 headers={'Content-Type': 'application/json'} if data is not None else {})
    with web.open(req, timeout=180) as r:
        return r.read()


def link(url, parent='root'):
    return json.loads(api('POST', '/documents/link', json.dumps({'url': url, 'parent': parent}).encode()))


def names():
    return b.js("[...document.querySelectorAll('.list .item .name')].map((e) => e.textContent)")


def pdf_tool(tool, pdf):
    with tempfile.NamedTemporaryFile(suffix='.pdf') as f:
        f.write(pdf)
        f.flush()
        return subprocess.run([tool, f.name] + (['-'] if tool == 'pdftotext' else []),
                              capture_output=True).stdout.decode()


api('POST', '/login', json.dumps({'email': USER, 'password': PASSWORD}).encode())
folder = json.loads(api('POST', '/folders', json.dumps({'name': 'Link Work', 'parentId': 'root'}).encode()))['ID']

ok = True
b = browser()
b.go(BASE + '/documents/' + folder)
b.wait_for("document.querySelector('.list-title h2')?.textContent === 'Link Work'")
b.js("(() => { window.prompt = () => %s; [...document.querySelectorAll('.list-title button')].find((x) => x.textContent === '+ Link').click(); return true; })()"
     % json.dumps(SITE + '/pages/page.html'))
b.wait_for("[...document.querySelectorAll('.list .item .name')].some((e) => e.textContent === 'Fog on the marsh')", 90)
ok &= check('the page is in the folder, named by its title', names() == ['Fog on the marsh'], names())
ok &= check('a notice says so', any('Added' in n and 'Fog on the marsh' in n for n in notices(b)), notices(b))
b.shot(SHOTS + 'link.png')

tree = json.loads(api('GET', '/documents'))
page = next(e for e in tree['Entries'] if e['id'] == folder)['children'][0]['id']
if os.environ.get('DOCS_URL'):
    pdf = api('GET', '/documents/' + page)
    ok &= check('it is a PDF of the page', 'heron waits among the reeds' in pdf_tool('pdftotext', pdf))
    size = [l for l in pdf_tool('pdfinfo', pdf).splitlines() if l.startswith('Page size')]
    ok &= check("on the tablet's paper", size and ' 5' in size[0] and ' x 6' in size[0], size)

book = link(SITE + '/scratch-fs/book.pdf', folder)
ok &= check('a PDF is added as it is, by its name', book['Name'] == 'book', book)
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fixtures/scratch-fs/book.pdf'), 'rb') as f:
    original = f.read()
if DATA:
    blobs = os.path.join(DATA, 'users', USER, 'sync')
    stored = any(open(os.path.join(blobs, n), 'rb').read() == original for n in os.listdir(blobs))
    ok &= check('the same bytes are stored', stored)

for url, why in (('file:///etc/passwd', 'only http and https'), (SITE + '/pages/missing.html', 'answered 404')):
    try:
        link(url)
        ok &= check('refused: ' + url, False, 'it was added')
    except urllib.error.HTTPError as e:
        message = json.loads(e.read()).get('error', '')
        ok &= check('refused: ' + url, e.code == 422 and why in message, (e.code, message))

errors = [l for l in b.logs if 'nimbus' not in l.lower()]
ok &= check('no console errors', not errors, errors)

for doc in (page, book['ID'], folder):
    api('DELETE', '/documents/' + doc)
print('ALL PASS' if ok else 'SOME FAILED')
sys.exit(0 if ok else 1)
