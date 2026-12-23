"""The three pages at phone width: no page-wide sideways scroll, screenshots."""
import time
from common import *

b = browser(390, 800)
ok = True
b.js("fetch('/ui/api/integrations', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({name: 'Narrow hook', provider: 'webhook', endpoint: 'http://127.0.0.1:9/a-rather-long-endpoint-address/for/the/narrow/test'})}).then(() => 0)")
for name in ['admin', 'integrations', 'screenshare']:
    go(b, '/' + name)
    time.sleep(1.2)
    if name == 'admin':
        click(b, '+ New user')
    if name == 'integrations':
        click(b, '+ New integration')
    sizes = val(b, "(() => { const p = document.querySelector('main.page'); return { client: p.clientWidth, scroll: p.scrollWidth, doc: document.documentElement.scrollWidth }; })()")
    ok &= check(name + ': nothing wider than the page', sizes['scroll'] <= sizes['client'] and sizes['doc'] <= 390, sizes)
    b.shot(SHOTS + 'narrow-' + name + '.png')
# remove the hook again
b.js("""fetch('/ui/api/integrations').then((r) => r.json()).then((list) => Promise.all(list.filter((i) => i.Name === 'Narrow hook').map((i) => fetch('/ui/api/integrations/' + i.ID, {method: 'DELETE'})))).then(() => 0)""")
time.sleep(0.5)
ok &= check('no console errors', not b.logs, b.logs)
print('ALL PASS' if ok else 'SOME FAILED')
