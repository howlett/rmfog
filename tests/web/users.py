"""Admin page, users: add, refuse a duplicate, edit (email, password, keep password), delete."""
import json
import time
import urllib.request
import urllib.error
from common import *


def can_login(user, word):
    """Log in from outside the browser, so its own login stays."""
    body = json.dumps({'email': user, 'password': word}).encode()
    req = urllib.request.Request(BASE + '/ui/api/login', data=body, headers={'Content-Type': 'application/json'})
    try:
        return urllib.request.urlopen(req).status == 200
    except urllib.error.HTTPError:
        return False


def rows(b):
    return val(b, "[...document.querySelectorAll('main.page section:first-of-type tbody tr')].map((r) => [...r.cells].slice(0, 4).map((c) => c.textContent).join('|'))")


b = browser()
go(b, '/admin')
b.wait_for("document.querySelectorAll('main.page tbody tr').length > 0")
# a clean start: no alice from an earlier run
b.js("fetch('/ui/api/users/alice', {method: 'DELETE'}).then(() => 0)")
go(b, '/documents')
go(b, '/admin')
b.wait_for("document.querySelectorAll('main.page tbody tr').length > 0")
ok = True
first_pw = 'alice-pw-one'
second_pw = 'alice-pw-two'

# add a user
ok &= check('new user form opens', click(b, '+ New user') and b.js("!!document.querySelector('main.page form.card')"))
fill(b, ['alice', 'alice@example.com', first_pw])
b.shot(SHOTS + 'admin-new-user.png')
submit(b)
b.wait_for("[...document.querySelectorAll('main.page tbody tr')].some((r) => r.cells[0].textContent === 'alice')")
ok &= check('alice listed', any(r.startswith('alice|alice@example.com|User') for r in rows(b)), rows(b))
ok &= check('form closed after add', not b.js("!!document.querySelector('main.page form.card')"))
ok &= check('notice for add', any('Added alice' in n for n in notices(b)), notices(b))
ok &= check('alice can log in', can_login('alice', first_pw))

# the same id again is refused in the page
click(b, '+ New user')
fill(b, ['alice', 'other@example.com', 'whatever-1'])
submit(b)
time.sleep(0.5)
err = text(b, 'main.page form.card .form-error')
ok &= check('duplicate refused', 'already' in err, err)
ok &= check('alice keeps her password', can_login('alice', first_pw))

# an email that is not one: the browser's own check stops the form
fill(b, ['bob', 'not-an-email', 'whatever-1'])
valid = b.js("document.querySelector('main.page form.card').checkValidity()")
ok &= check('invalid email blocked by the browser', valid is False)
click(b, 'Cancel')
ok &= check('cancel closes the form', not b.js("!!document.querySelector('main.page form.card')"))

# edit: new email and password
b.js("""[...document.querySelectorAll('main.page tbody tr')].find((r) => r.cells[0].textContent === 'alice').querySelector('button').click()""")
b.wait_for("!!document.querySelector('main.page form.card')")
title = text(b, 'main.page form.card h3')
ok &= check('edit form for alice', title == 'Change alice', title)
fill(b, ['alice2@example.com', second_pw])
b.shot(SHOTS + 'admin-edit-user.png')
submit(b)
b.wait_for("[...document.querySelectorAll('main.page tbody tr')].some((r) => r.cells[1].textContent === 'alice2@example.com')")
ok &= check('email changed', any(r.startswith('alice|alice2@example.com') for r in rows(b)), rows(b))
ok &= check('new password works', can_login('alice', second_pw))
ok &= check('old password refused', not can_login('alice', first_pw))

# edit with the password left empty keeps it
b.js("""[...document.querySelectorAll('main.page tbody tr')].find((r) => r.cells[0].textContent === 'alice').querySelector('button').click()""")
b.wait_for("!!document.querySelector('main.page form.card')")
fill(b, ['alice3@example.com', ''])
submit(b)
b.wait_for("[...document.querySelectorAll('main.page tbody tr')].some((r) => r.cells[1].textContent === 'alice3@example.com')")
ok &= check('password kept when left empty', can_login('alice', second_pw))

# empty email refused in the page
b.js("""[...document.querySelectorAll('main.page tbody tr')].find((r) => r.cells[0].textContent === 'alice').querySelector('button').click()""")
b.wait_for("!!document.querySelector('main.page form.card')")
fill(b, ['  ', ''])
submit(b)
time.sleep(0.3)
ok &= check('empty email refused', text(b, 'main.page form.card .form-error') == 'Fill in the email.')
click(b, 'Cancel')

# yourself: delete is disabled
me = b.js("""[...document.querySelectorAll('main.page tbody tr')].find((r) => r.cells[0].textContent === %s).querySelector('.danger').disabled""" % json.dumps(USER))
ok &= check('cannot delete yourself', me is True)

# delete, saying no first, then yes
answer_confirms(b, False)
b.js("""[...document.querySelectorAll('main.page tbody tr')].find((r) => r.cells[0].textContent === 'alice').querySelector('.danger').click()""")
time.sleep(0.5)
ok &= check('no keeps alice', any(r.startswith('alice|') for r in rows(b)))
answer_confirms(b, True)
b.js("""[...document.querySelectorAll('main.page tbody tr')].find((r) => r.cells[0].textContent === 'alice').querySelector('.danger').click()""")
b.wait_for("![...document.querySelectorAll('main.page tbody tr')].some((r) => r.cells[0].textContent === 'alice')")
ok &= check('alice deleted', not any(r.startswith('alice|') for r in rows(b)), rows(b))
ok &= check('asked first', val(b, 'window.asked'), val(b, 'window.asked'))
ok &= check('alice cannot log in', not can_login('alice', second_pw))
b.shot(SHOTS + 'admin-after-delete.png')
ok &= check('no console errors', not b.logs, b.logs)
print('ALL PASS' if ok else 'SOME FAILED')
