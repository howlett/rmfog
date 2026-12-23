"""Shared setup for the page tests: a logged-in browser on the test server.

Settings from the environment (run.sh sets them): RMFOG_URL, the test server; RMFOG_DATA,
its DATADIR; RMFOG_USER and RMFOG_PASSWORD, an admin on it; FIREFOX_PORT, a headless
Firefox's WebDriver BiDi port; SHOTS_DIR, where screenshots go."""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bidi import Browser  # noqa: E402 - beside this file

BASE = os.environ.get('RMFOG_URL', 'http://127.0.0.1:3999')
DATA = os.environ.get('RMFOG_DATA', '')
USER = os.environ.get('RMFOG_USER', 'tester')
PASSWORD = os.environ.get('RMFOG_PASSWORD', 'test-only-pw')
FIREFOX_PORT = int(os.environ.get('FIREFOX_PORT', '9333'))
SHOTS = os.environ.get('SHOTS_DIR', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'shots')) + '/'
os.makedirs(SHOTS, exist_ok=True)


def browser(width=1280, height=860):
    b = Browser(FIREFOX_PORT)
    b.size(width, height)
    # Firefox replays the old page's console entries on subscribing: not this test's
    b.logs.clear()
    b.go(BASE + '/documents')
    time.sleep(0.5)
    if b.js('location.pathname') == '/login':
        b.wait_for("!!document.querySelector('#username')")
        pw = PASSWORD
        b.js("""(() => {
          const set = (el, v) => { el.value = v; el.dispatchEvent(new Event('input', {bubbles: true})); };
          set(document.querySelector('#username'), %s);
          set(document.querySelector('#password'), %s);
          document.querySelector('form').requestSubmit();
        })()""" % (json.dumps(USER), json.dumps(pw)))
        b.wait_for("location.pathname === '/documents'")
    return b


def go(b, path):
    """Move within the page as a link would, without loading it again."""
    b.js("""(() => { const a = document.createElement('a'); a.href = %s; document.body.append(a); a.click(); a.remove(); })()""" % json.dumps(path))


def text(b, selector='main.page'):
    return b.js("(document.querySelector(%s) || {}).innerText || ''" % json.dumps(selector))


def check(name, ok, detail=''):
    print(('PASS ' if ok else 'FAIL ') + name + (' -- ' + str(detail) if detail else ''))
    return bool(ok)


def click(b, label, scope='main.page'):
    """Click the button whose text (or aria-label) is label; false when there is none."""
    return b.js("""(() => {
      const want = %s;
      const button = [...document.querySelectorAll(%s + ' button')].find((x) =>
        x.textContent.trim() === want || x.getAttribute('aria-label') === want);
      if (!button) return false;
      button.click();
      return true;
    })()""" % (json.dumps(label), json.dumps(scope)))


def fill(b, values, scope='main.page form.card'):
    """Type values into the open form's fields, in order (None skips one)."""
    b.js("""(() => {
      const inputs = [...document.querySelector(%s).querySelectorAll('input:not([disabled]), select')];
      %s.forEach((v, i) => {
        if (v === null) return;
        const el = inputs[i];
        if (el.type === 'checkbox') { el.checked = v; el.dispatchEvent(new Event('change', {bubbles: true})); return; }
        el.value = v;
        el.dispatchEvent(new Event(el.tagName === 'SELECT' ? 'change' : 'input', {bubbles: true}));
      });
    })()""" % (json.dumps(scope), json.dumps(values)))


def submit(b, scope='main.page form.card'):
    b.js("document.querySelector(%s).requestSubmit()" % json.dumps(scope))


def notices(b):
    return val(b, "[...document.querySelectorAll('#notices .notice')].map((n) => n.className + ': ' + n.textContent)")


def answer_confirms(b, yes=True):
    """Answer the page's confirm() questions, keeping them in window.asked."""
    b.js("window.asked = []; window.confirm = (q) => { window.asked.push(q); return %s; }" % ('true' if yes else 'false'))


def val(b, expression):
    """An expression's value as plain Python, through JSON (await is allowed)."""
    return json.loads(b.js("(async () => JSON.stringify(await (%s)))()" % expression) or 'null')
