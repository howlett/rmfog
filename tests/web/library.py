"""Documents: the list, a folder, the reader (the PDF through the document service), search
over names and over the indexed text, a new folder and its delete, Recent with the folders,
a rename, the phone layout.
With DOCS_URL unset, the reader and the text search are skipped."""
import http.cookiejar
import json
import os
import sys
import time
import urllib.parse
import urllib.request
import uuid
from common import *

DOCS_URL = os.environ.get('DOCS_URL', '')
jar = http.cookiejar.CookieJar()
web = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))


def api(method, path, data=None, ctype='application/json'):
    req = urllib.request.Request(BASE + '/ui/api' + path, data=data, method=method,
                                 headers={'Content-Type': ctype} if data is not None else {})
    with web.open(req, timeout=120) as r:
        return r.read()


def make_pdf(text):
    """A one-page PDF with a line of text."""
    stream = 'BT /F1 24 Tf 72 700 Td (%s) Tj ET' % text
    objs = ['<< /Type /Catalog /Pages 2 0 R >>', '<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
            '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>',
            '<< /Length %d >>\nstream\n%s\nendstream' % (len(stream), stream),
            '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>']
    out, offsets = b'%PDF-1.4\n', []
    for n, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += ('%d 0 obj\n%s\nendobj\n' % (n, o)).encode()
    x = len(out)
    out += ('xref\n0 %d\n0000000000 65535 f \n' % (len(objs) + 1)).encode()
    out += b''.join(b'%010d 00000 n \n' % o for o in offsets)
    out += ('trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n' % (len(objs) + 1, x)).encode()
    return out


def upload(parent, name, pdf):
    bnd = uuid.uuid4().hex
    body = (('--%s\r\nContent-Disposition: form-data; name="parent"\r\n\r\n%s\r\n' % (bnd, parent)).encode() +
            ('--%s\r\nContent-Disposition: form-data; name="file"; filename="%s"\r\nContent-Type: application/pdf\r\n\r\n' % (bnd, name)).encode() +
            pdf + ('\r\n--%s--\r\n' % bnd).encode())
    return json.loads(api('POST', '/documents/upload', body, 'multipart/form-data; boundary=' + bnd))


def names():
    return b.js("[...document.querySelectorAll('.list .item .name')].map((e) => e.textContent)")


api('POST', '/login', json.dumps({'email': USER, 'password': PASSWORD}).encode())
folder = json.loads(api('POST', '/folders', json.dumps({'name': 'Lib Work', 'parentId': 'root'}).encode()))['ID']
shopping = upload('root', 'Lib Shopping.pdf', make_pdf('milk eggs bread'))[0]['ID']
meeting = upload(folder, 'Lib Meeting.pdf', make_pdf('Call Bob about the car'))[0]['ID']

ok = True
b = browser()
go(b, '/documents')
b.wait_for("[...document.querySelectorAll('.list .item .name')].some((e) => e.textContent === 'Lib Shopping')")
ok &= check('list shows the folder and the PDF', {'Lib Work', 'Lib Shopping'} <= set(names()), names())

go(b, '/documents/' + folder)
b.wait_for("document.querySelector('.list-title h2')?.textContent === 'Lib Work'")
ok &= check('folder lists its document', names() == ['Lib Meeting'], names())
ok &= check('sidebar marks the folder', b.js("document.querySelector('.sidebar .side-item.active .name')?.textContent") == 'Lib Work')

if DOCS_URL:
    # nothing in the folder's header lies on top of anything else, nor sticks out of it, and
    # the name has room (the switch was under "+ Folder")
    header = """(() => {
      const head = document.querySelector('.list-title'), all = head.getBoundingClientRect();
      const parts = [...head.querySelectorAll('h2, .index-switch, .btn')].map((e) => [e.textContent, e.getBoundingClientRect()]);
      const bad = parts.filter(([, r]) => r.left < all.left - 1 || r.right > all.right + 1).map(([t]) => t + ' sticks out');
      parts.forEach(([t, a], i) => parts.slice(i + 1).forEach(([u, b]) => {
        if (a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1) bad.push(t + ' on ' + u);
      }));
      if (parts[0][1].width < 150) bad.push('the name has ' + parts[0][1].width + ' px');
      return { parts: parts.length, bad };
    })()"""
    for width in (1280, 390):
        b.size(width, 860)
        time.sleep(0.3)
        got = val(b, header)
        ok &= check('folder header, %d wide: nothing overlaps' % width, got['parts'] == 6 and not got['bad'], got)
    b.size(1280, 860)

    # the folder switches: all on to start; a folder flips its subfolders with it, and a
    # subfolder can be flipped back by itself
    sub = json.loads(api('POST', '/folders', json.dumps({'name': 'Lib Sub', 'parentId': folder}).encode()))['ID']
    # the page fetches the folder list when it loads: load it again for the new subfolder
    b.go(BASE + '/documents/' + folder)
    b.wait_for("[...document.querySelectorAll('.sidebar .side-row .name')].some((e) => e.textContent === 'Lib Sub')")
    skipped = lambda: set(json.loads(api('GET', '/indexing'))['skipped'])
    row = "[...document.querySelectorAll('.sidebar .side-row')].find((r) => r.querySelector('.name').textContent === %s).querySelector('.toggle')"
    ok &= check('all on to start', b.js("document.querySelector('.list-title .index-switch input').checked") is True and not skipped())
    b.js("(() => { document.querySelector('.list-title .index-switch input').click(); return true; })()")
    b.wait_for(("!(%s).checked" % (row % json.dumps('Lib Sub'))))
    ok &= check('a folder off flips its subfolder', skipped() == {folder, sub}, skipped())
    b.shot(SHOTS + 'library-switches.png')
    b.js("(() => { (%s).click(); return true; })()" % (row % json.dumps('Lib Sub')))
    b.wait_for("(%s).checked" % (row % json.dumps('Lib Sub')))
    ok &= check('a subfolder back on by itself', skipped() == {folder}, skipped())
    b.js("(() => { (%s).click(); return true; })()" % (row % json.dumps('Lib Work')))
    b.wait_for("document.querySelector('.list-title .index-switch input').checked")
    ok &= check('all on again', not skipped(), skipped())
    api('DELETE', '/documents/' + sub)

go(b, '/documents/' + meeting)
b.wait_for("document.querySelector('.reader h1')?.textContent === 'Lib Meeting'")
ok &= check('reader shows the path', b.js("document.querySelector('.reader .path').textContent") == 'My Files / Lib Work')
if DOCS_URL:
    b.wait_for("!!document.querySelector('.reader iframe') && !document.querySelector('.reader .empty')", 30)
    time.sleep(0.5)
    ok &= check('reader holds the PDF', b.js("document.querySelector('.reader iframe').src").endswith('/ui/api/documents/' + meeting))
    b.shot(SHOTS + 'library-reader.png')

b.js("(() => { const i = document.querySelector('.list input[type=search]'); i.value = 'lib shop'; i.dispatchEvent(new Event('input')); return true; })()")
b.wait_for("[...document.querySelectorAll('.list .group-label')].some((e) => e.textContent === 'Names')")
ok &= check('search finds a name', 'Lib Shopping' in names(), names())

if DOCS_URL:
    # the document service indexes what the server's pass sends it; here, sent at once
    rmdoc = api('GET', '/documents/%s?type=rmdoc' % shopping)
    q = urllib.parse.urlencode({'user': USER, 'doc': shopping, 'version': 'test', 'name': 'Lib Shopping'})
    urllib.request.urlopen(urllib.request.Request(DOCS_URL + '/doc?' + q, data=rmdoc, method='POST'), timeout=60)
    for _ in range(60):
        if shopping in json.load(urllib.request.urlopen(DOCS_URL + '/known?user=' + USER)):
            break
        time.sleep(0.5)
    b.js("(() => { const i = document.querySelector('.list input[type=search]'); i.value = 'eggs'; i.dispatchEvent(new Event('input')); return true; })()")
    b.wait_for("[...document.querySelectorAll('.list .group-label')].some((e) => e.textContent.startsWith('In the writing'))", 15)
    hit = b.js("document.querySelector('.list .item .snippet')?.textContent")
    ok &= check('search finds the text, with the match', hit and 'eggs' in hit, hit)
    b.shot(SHOTS + 'library-search.png')
b.js("(() => { const i = document.querySelector('.list input[type=search]'); i.value = ''; i.dispatchEvent(new Event('input')); return true; })()")

go(b, '/documents')
b.wait_for("document.querySelector('.list-title h2')?.textContent === 'My Files'")
b.js("(() => { window.prompt = () => 'Lib New'; [...document.querySelectorAll('.list-title button')].find((x) => x.textContent.includes('Folder')).click(); return true; })()")
b.wait_for("[...document.querySelectorAll('.list .item .name')].some((e) => e.textContent === 'Lib New')")
ok &= check('new folder', 'Lib New' in names())
if DATA:
    # stored at the top level: an empty parent, which the tablet knows, never 'root'
    sync = os.path.join(DATA, 'users', USER, 'sync')
    meta = [open(os.path.join(sync, f), 'rb').read() for f in os.listdir(sync)]
    meta = [json.loads(m) for m in meta if m.startswith(b'{') and b'"Lib New"' in m]
    ok &= check('new folder at the top level', [m.get('parent') for m in meta] == [''], [m.get('parent') for m in meta])
b.js("(() => { window.confirm = () => true; [...document.querySelectorAll('.list .item')].find((a) => a.textContent.includes('Lib New')).click(); return true; })()")
b.wait_for("document.querySelector('.list-title h2')?.textContent === 'Lib New'")
b.js("(() => { document.querySelector('.list-title .menu button').click(); [...document.querySelectorAll('.list-title .menu-items button')].find((x) => x.textContent.includes('Delete this folder')).click(); return true; })()")
b.wait_for("document.querySelector('.list-title h2')?.textContent === 'My Files' && ![...document.querySelectorAll('.list .item .name')].some((e) => e.textContent === 'Lib New')")
ok &= check('folder deleted', 'Lib New' not in names())

go(b, '/recent')
b.wait_for("document.querySelector('.list-title h2')?.textContent === 'Recent'")
ok &= check('Recent lists both documents', {'Lib Meeting', 'Lib Shopping'} <= set(names()), names())

where = lambda name: b.js("[...document.querySelectorAll('.list .item')].find((e) => e.querySelector('.name').textContent === %s)?.querySelector('.meta').textContent" % json.dumps(name))
ok &= check('Recent shows the folder', where('Lib Meeting').startswith('My Files / Lib Work · ')
            and where('Lib Shopping').startswith('My Files · '), (where('Lib Meeting'), where('Lib Shopping')))
b.shot(SHOTS + 'library-recent.png')

# rename, from the reader's menu: the document stays in its folder
RENAME = ("(() => { window.prompt = (q, old) => { window.offered = old; return %s; };"
          " [...document.querySelectorAll('.reader .menu-items button')].find((x) => x.textContent.startsWith('Rename')).click(); return true; })()")
go(b, '/documents/' + meeting)
b.wait_for("document.querySelector('.reader h1')?.textContent === 'Lib Meeting'")
b.js(RENAME % 'null')
b.js(RENAME % json.dumps('  Lib Réunion & "car"  '))
b.wait_for("document.querySelector('.reader h1')?.textContent === 'Lib Réunion & \"car\"'")
ok &= check('rename offers the old name', b.js('window.offered') == 'Lib Meeting', b.js('window.offered'))
ok &= check('renamed in Recent, in the same folder', (where('Lib Réunion & "car"') or '').startswith('My Files / Lib Work · ')
            and 'Lib Meeting' not in names(), names())
b.js(RENAME % json.dumps('Lib Meeting'))
b.wait_for("document.querySelector('.reader h1')?.textContent === 'Lib Meeting'")
ok &= check('a second rename offers the new name', b.js('window.offered') == 'Lib Réunion & "car"', b.js('window.offered'))

b.size(400, 800)
b.go(BASE + '/documents')
b.wait_for("document.querySelectorAll('.list .item').length > 0")
ok &= check('phone: the list alone', b.js("getComputedStyle(document.querySelector('.reader')).display") == 'none')
go(b, '/documents/' + shopping)
b.wait_for("getComputedStyle(document.querySelector('.reader')).display !== 'none'")
ok &= check('phone: the reader alone', b.js("getComputedStyle(document.querySelector('.list')).display") == 'none')
b.size(1280, 860)

errors = [l for l in b.logs if 'nimbus' not in l.lower()]
ok &= check('no console errors', not errors, errors)

for doc in (shopping, meeting, folder):
    api('DELETE', '/documents/' + doc)
print('ALL PASS' if ok else 'SOME FAILED')
sys.exit(0 if ok else 1)
