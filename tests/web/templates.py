"""Admin page, templates: add one, add two at once, refuse a bad one, remove one."""
import json
import os
import sys
import time
from common import *

DOTS = open(os.path.join(os.path.dirname(__file__), 'dots.template')).read()
DIR = os.path.join(DATA, 'templates') + '/'


def pick(b, files):
    """Hand files [(name, text)] to the page's template picker, as a file dialog would."""
    b.js("""(() => {
      const dt = new DataTransfer();
      for (const [name, body] of %s) dt.items.add(new File([body], name));
      const input = document.querySelector('main.page input[type=file]');
      input.files = dt.files;
      input.dispatchEvent(new Event('change', {bubbles: true}));
    })()""" % json.dumps(files))


def names(b):
    return val(b, "[...document.querySelectorAll('main.page section:nth-of-type(2) tbody tr')].map((r) => r.cells[0].textContent)")


b = browser()
go(b, '/admin')
b.wait_for("document.querySelector('main.page section:nth-of-type(2) table, main.page section:nth-of-type(2) .empty')")
if 'keeps no page templates' in text(b):
    print('SKIP: this server has no template routes, and the page says so')
    sys.exit(0)
ok = True
for n in os.listdir(DIR) if os.path.isdir(DIR) else []:
    os.remove(DIR + n)

pick(b, [['Test Dots.template', DOTS]])
b.wait_for("[...document.querySelectorAll('main.page tbody td')].some((c) => c.textContent === 'Test Dots')")
ok &= check('one template added', names(b) == ['Test Dots'], names(b))
ok &= check('notice names it', any('Added Test Dots' in n for n in notices(b)), notices(b))
ok &= check('file on the server', os.path.exists(DIR + 'Test Dots.template'))

pick(b, [['Grid A.template', DOTS], ['Grid B.template', DOTS]])
b.wait_for("[...document.querySelectorAll('main.page tbody td')].some((c) => c.textContent === 'Grid B')")
ok &= check('two at once', names(b) == ['Grid A', 'Grid B', 'Test Dots'], names(b))

pick(b, [['Broken.template', '{"name": "x"}']])
time.sleep(1)
errs = [n for n in notices(b) if 'error' in n]
ok &= check('a template that draws nothing is refused', any('draws nothing' in n for n in errs), errs)
ok &= check('not listed', 'Broken' not in names(b))
b.shot(SHOTS + 'admin-templates.png')

answer_confirms(b, True)
b.js("""[...document.querySelectorAll('main.page tbody tr')].find((r) => r.cells[0].textContent === 'Grid A').querySelector('.danger').click()""")
b.wait_for("![...document.querySelectorAll('main.page tbody td')].some((c) => c.textContent === 'Grid A')")
ok &= check('removed', names(b) == ['Grid B', 'Test Dots'], names(b))
ok &= check('file gone', not os.path.exists(DIR + 'Grid A.template'))
ok &= check('asked first', val(b, 'window.asked'), val(b, 'window.asked'))

# leave one, to see the list with a template in it
for name in ['Grid B', 'Test Dots']:
    b.js("""[...document.querySelectorAll('main.page tbody tr')].find((r) => r.cells[0].textContent === %s).querySelector('.danger').click()""" % json.dumps(name))
    b.wait_for("![...document.querySelectorAll('main.page tbody td')].some((c) => c.textContent === %s)" % json.dumps(name))
ok &= check('empty again', b.js("!!document.querySelector('main.page section:nth-of-type(2) .empty')"))
ok &= check('no console errors', not b.logs, b.logs)
print('ALL PASS' if ok else 'SOME FAILED')
