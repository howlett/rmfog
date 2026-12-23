"""Integrations page: add (a directory is refused with its lines, a webhook works), change,
change kind, browse a directory's files and download them, a broken WebDAV, delete."""
import hashlib
import json
import os
import shutil
import time
from common import *

PROFILE = os.path.join(DATA, 'users', USER, '.userprofile')
SCRATCH = os.path.join(os.path.dirname(os.path.abspath(DATA)), 'scratch-fs')
KEPT = os.path.join(os.path.dirname(os.path.abspath(DATA)), 'userprofile.bak')

# start from the profile with no integrations, kept from the first run
if 'integrations: []' in open(PROFILE).read():
    shutil.copy(PROFILE, KEPT)
else:
    shutil.copy(KEPT, PROFILE)
b = browser()
ok = True
# a cell's text without its icon's (the PDF icon draws the letters PDF)
b.js("window.cellText = (c) => { const i = c.querySelector('.icon'); return c.textContent.slice(i ? i.textContent.length : 0); }")


def rows():
    return val(b, "[...document.querySelectorAll('main.page > table, main.page .table-wrap')].length && [...document.querySelector('main.page .table-wrap').querySelectorAll('tbody tr')].map((r) => [...r.cells].slice(0, 3).map((c) => c.textContent).join('|'))")


def row_button(name, label):
    return b.js("""(() => {
      const row = [...document.querySelector('main.page .table-wrap').querySelectorAll('tbody tr')].find((r) => r.cells[0].textContent === %s);
      const button = row && [...row.querySelectorAll('button')].find((x) => x.textContent === %s);
      if (button) button.click();
      return !!button;
    })()""" % (json.dumps(name), json.dumps(label)))


def form_fields():
    return val(b, "[...document.querySelector('main.page form.card').querySelectorAll('.field label, label.check')].map((l) => l.textContent)")


def profile():
    return open(PROFILE).read()


def reload_page():
    go(b, '/documents')
    go(b, '/integrations')
    b.wait_for("document.querySelector('main.page .table-wrap, main.page .empty:not(:empty)') && !document.querySelector('main.page > .empty')")
    time.sleep(0.5)


go(b, '/integrations')
b.wait_for("!!document.querySelector('main.page h1')")
time.sleep(0.5)
ok &= check('empty list says so', 'No integrations yet.' in text(b), text(b)[:300])

# a directory: the server refuses it from the page and answers with the lines to add
click(b, '+ New integration')
ok &= check('new form, WebDAV first', form_fields() == ['Name', 'Kind', 'Server address', 'User', 'Password', 'Ignore TLS certificate errors'], form_fields())
fill(b, ['Scratch', 'localfs'])
ok &= check('directory fields', form_fields() == ['Name', 'Kind', 'Directory'], form_fields())
fill(b, [None, None, SCRATCH])
submit(b)
b.wait_for("document.querySelector('main.page form.card .form-error').textContent.length > 0")
err = text(b, 'main.page form.card .form-error')
ok &= check('directory refused with its lines', 'integrations:' in err and 'provider: localfs' in err and SCRATCH in err, err)
ok &= check('the lines keep their indent (pre-wrap)', b.js("getComputedStyle(document.querySelector('main.page form.card .form-error')).whiteSpace") == 'pre-wrap')
b.shot(SHOTS + 'integrations-localfs-refused.png')
click(b, 'Cancel')

# put the lines in the profile, as the admin would
lines = err[err.index('integrations:'):].rstrip() + '\n'
p = profile()
assert 'integrations: []' in p
open(PROFILE, 'w').write(p.replace('integrations: []\n', lines))
reload_page()
ok &= check('directory listed', rows() == ['Scratch|Directory on the server|' + SCRATCH], rows())

# browse it
ok &= check('browse button', row_button('Scratch', 'Browse'))
b.wait_for("document.querySelectorAll('main.page table.files tbody tr').length > 0")
listing = val(b, "[...document.querySelectorAll('main.page table.files tbody tr')].map((r) => [...r.cells].slice(0, 2).map((c) => cellText(c)).join('|'))")
ok &= check('root: folders then files', listing == ['Empty|', 'Papers|', 'book.pdf|27 bytes'], listing)
ok &= check('crumbs at root', text(b, 'main.page .crumbs') == 'Scratch', text(b, 'main.page .crumbs'))
b.shot(SHOTS + 'integrations-browse-root.png')

b.js("[...document.querySelectorAll('main.page table.files button.link')].find((x) => x.textContent === 'Papers').click()")
b.wait_for("[...document.querySelectorAll('main.page table.files td')].some((c) => c.textContent.includes('paper.epub'))")
listing = val(b, "[...document.querySelectorAll('main.page table.files tbody tr')].map((r) => [...r.cells].slice(0, 2).map((c) => cellText(c)).join('|'))")
ok &= check('Papers: PDF and EPUB, no .txt', listing == ['A report.pdf|24 bytes', 'paper.epub|2.9 KB'], listing)
ok &= check('crumbs in Papers', text(b, 'main.page .crumbs') == 'Scratch / Papers', text(b, 'main.page .crumbs'))
b.shot(SHOTS + 'integrations-browse-papers.png')

# download through it: catch the save, read what it holds
b.js("""(() => {
  window.saved = [];
  const click = HTMLAnchorElement.prototype.click;
  HTMLAnchorElement.prototype.click = function () {
    if (this.hasAttribute('download')) { window.saved.push({ name: this.download, href: this.href }); return; }
    return click.call(this);
  };
})()""")
for name in ['paper.epub', 'A report.pdf']:
    b.js("""[...document.querySelectorAll('main.page table.files tbody tr')].find((r) => cellText(r.cells[0]) === %s).querySelector('button').click()""" % json.dumps(name))
    b.wait_for("window.saved.some((s) => s.name === %s)" % json.dumps(name))
    got = val(b, """(async () => {
      const s = window.saved.find((x) => x.name === %s);
      const bytes = await (await fetch(s.href)).arrayBuffer();
      const hash = await crypto.subtle.digest('SHA-256', bytes);
      return [...new Uint8Array(hash)].map((x) => x.toString(16).padStart(2, '0')).join('');
    })()""" % json.dumps(name))
    want = hashlib.sha256(open(os.path.join(SCRATCH, 'Papers', name), 'rb').read()).hexdigest()
    ok &= check('download ' + name + ' matches the file', got == want, got[:16] + ' vs ' + want[:16])

# back up the crumbs, then into the empty folder
b.js("[...document.querySelectorAll('main.page .crumbs button')].find((x) => x.textContent === 'Scratch').click()")
b.wait_for("[...document.querySelectorAll('main.page table.files td')].some((c) => c.textContent.includes('book.pdf'))")
ok &= check('crumb back to root', text(b, 'main.page .crumbs') == 'Scratch')
b.js("[...document.querySelectorAll('main.page table.files button.link')].find((x) => x.textContent === 'Empty').click()")
b.wait_for("(document.querySelector('main.page section .empty') || {}).textContent === 'No folders, PDFs or EPUBs here.'")
ok &= check('empty folder says so', True)
b.js("[...document.querySelectorAll('main.page .crumbs button')].find((x) => x.textContent === 'Scratch').click()")
b.wait_for("[...document.querySelectorAll('main.page table.files td')].some((c) => c.textContent.includes('book.pdf'))")
b.js("""[...document.querySelectorAll('main.page table.files tbody tr')].find((r) => cellText(r.cells[0]) === 'book.pdf').querySelector('button').click()""")
b.wait_for("window.saved.some((s) => s.name === 'book.pdf')")
got = val(b, "(async () => await (await fetch(window.saved.find((x) => x.name === 'book.pdf').href)).text())()")
ok &= check('download book.pdf from the root', got == open(SCRATCH + '/book.pdf').read(), repr(got))

# changing a directory is refused too, with its lines
row_button('Scratch', 'Edit')
b.wait_for("!!document.querySelector('main.page form.card')")
ok &= check('edit form shows the id', b.js("document.querySelector('main.page form.card input[disabled]').value.length") == 36)
fill(b, ['Scratch 2'])
submit(b)
b.wait_for("document.querySelector('main.page form.card .form-error').textContent.length > 0")
err = text(b, 'main.page form.card .form-error')
ok &= check('directory change refused with its lines', 'name: Scratch 2' in err, err)
click(b, 'Cancel')

# a webhook: add, change, then turn it into a calendar
click(b, '+ New integration')
fill(b, ['Hook', 'webhook'])
ok &= check('webhook fields', form_fields() == ['Name', 'Kind', 'Endpoint'], form_fields())
fill(b, [None, None, 'http://127.0.0.1:9/hook-one'])
submit(b)
b.wait_for("[...document.querySelectorAll('main.page tbody td')].some((c) => c.textContent === 'Hook')")
ok &= check('webhook listed', 'Hook|Messaging webhook|http://127.0.0.1:9/hook-one' in rows(), rows())
ok &= check('no browse for a webhook', not b.js("[...[...document.querySelector('main.page .table-wrap').querySelectorAll('tbody tr')].find((r) => r.cells[0].textContent === 'Hook').querySelectorAll('button')].some((x) => x.textContent === 'Browse')"))
ok &= check('in the profile', 'endpoint: http://127.0.0.1:9/hook-one' in profile())

row_button('Hook', 'Edit')
b.wait_for("!!document.querySelector('main.page form.card')")
vals = val(b, "[...document.querySelector('main.page form.card').querySelectorAll('input:not([disabled]), select')].map((x) => x.value)")
ok &= check('edit form filled in', vals == ['Hook', 'webhook', 'http://127.0.0.1:9/hook-one'], vals)
fill(b, ['Hook 2', None, 'http://127.0.0.1:9/hook-two'])
submit(b)
b.wait_for("[...document.querySelectorAll('main.page tbody td')].some((c) => c.textContent === 'Hook 2')")
ok &= check('webhook changed', 'Hook 2|Messaging webhook|http://127.0.0.1:9/hook-two' in rows(), rows())

row_button('Hook 2', 'Edit')
b.wait_for("!!document.querySelector('main.page form.card')")
fill(b, ['Calendar', 'ics'])
ok &= check('calendar fields', form_fields() == ['Id', 'Name', 'Kind', 'Calendar address', 'Ignore TLS certificate errors'], form_fields())
fill(b, [None, None, 'https://127.0.0.1:9/cal.ics', True])
b.shot(SHOTS + 'integrations-edit-ics.png')
submit(b)
b.wait_for("[...document.querySelectorAll('main.page tbody td')].some((c) => c.textContent === 'Calendar')")
ok &= check('now a calendar', 'Calendar|ICS calendar|https://127.0.0.1:9/cal.ics' in rows(), rows())
p = profile()
ok &= check('profile: ics, insecure, no endpoint left', 'provider: ics' in p and 'insecure: true' in p and 'hook-two' not in p, p[p.index('integrations:'):])

# a WebDAV with no server behind it: browsing fails cleanly
click(b, '+ New integration')
fill(b, ['Dav', 'webdav', 'http://127.0.0.1:9/dav', 'me', 'dav-pass-1'])
submit(b)
b.wait_for("[...document.querySelectorAll('main.page tbody td')].some((c) => c.textContent === 'Dav')")
p = profile()
ok &= check('webdav saved with its user', 'username: me' in p and 'address: http://127.0.0.1:9/dav' in p)
row_button('Dav', 'Browse')
b.wait_for("!!document.querySelector('main.page section .form-error')", 20)
ok &= check('browse error shown', 'Could not list the files' in text(b, 'main.page section .form-error'), text(b, 'main.page section .form-error'))
b.shot(SHOTS + 'integrations-list.png')

# delete them all; deleting the one browsed closes its files
answer_confirms(b, True)
for name in ['Dav', 'Calendar', 'Scratch']:
    row_button(name, 'Delete')
    b.wait_for("![...document.querySelectorAll('main.page tbody td')].some((c) => c.textContent === %s)" % json.dumps(name))
    if name == 'Dav':
        ok &= check('files of a deleted integration close', not b.js("!!document.querySelector('main.page section h2')"))
b.wait_for("(document.querySelector('main.page .empty') || {}).textContent === 'No integrations yet.'")
ok &= check('all deleted', 'integrations: []' in profile(), profile()[profile().index('integrations'):])
ok &= check('asked each time', len(val(b, 'window.asked')) == 3, val(b, 'window.asked'))
ok &= check('no console errors', not b.logs, b.logs)
print('ALL PASS' if ok else 'SOME FAILED')
