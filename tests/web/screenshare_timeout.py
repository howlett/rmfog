"""Screen share: a room whose tablet never sends its offer ends in an error to retry."""
import os
import time
from common import *

FAKE = open(os.path.join(os.path.dirname(__file__), 'fake_tablet.js')).read()
b = browser()
ok = True
go(b, '/screenshare')
b.wait_for("((document.querySelector('.ss-status') || {}).textContent || '').includes('Waiting')")
b.js(FAKE)
b.js("""(async () => {
  const f = window.fake;
  f.auth = await f.pair();
  f.room = (await (await window.realFetch('/screenshare/v1/rooms', { method: 'POST', headers: f.auth })).json()).roomId;
})()""")
b.wait_for("((document.querySelector('.ss-status') || {}).textContent || '').includes('Connecting')", 10)
ok &= check('room found: connecting', True)
b.shot(SHOTS + 'screenshare-connecting.png')
b.wait_for("!!document.querySelector('.ss-status button')", 45)
msg = text(b, '.ss-status')
ok &= check('no offer: error to retry', 'The tablet sent no offer: timeout waiting for offer' in msg and 'Try again' in msg, msg)
b.shot(SHOTS + 'screenshare-no-offer.png')
b.js("window.fake.leave()")
time.sleep(0.5)
click(b, 'Try again')
time.sleep(2.5)
ok &= check('try again waits', 'Waiting' in text(b, '.ss-status'), text(b, '.ss-status'))
b.js("window.fetch = window.realFetch")
ok &= check('no console errors', not b.logs, b.logs)
print('ALL PASS' if ok else 'SOME FAILED')
