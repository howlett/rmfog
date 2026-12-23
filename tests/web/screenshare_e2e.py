"""Screen share end to end: a pretend tablet in the page shares through the real server."""
import json
import os
import time
from common import *

FAKE = open(os.path.join(os.path.dirname(__file__), 'fake_tablet.js')).read()
b = browser()
ok = True
b.js("localStorage.removeItem('screenshare-backdrop'); localStorage.removeItem('screenshare-custom-color')")
go(b, '/screenshare')
b.wait_for("((document.querySelector('.ss-status') || {}).textContent || '').includes('Waiting')")
time.sleep(2.5)
ok &= check('no room: waits, quietly', 'Waiting for the tablet' in text(b, '.ss-status') and not b.logs, [text(b, '.ss-status'), b.logs])
b.shot(SHOTS + 'screenshare-waiting.png')

b.js(FAKE)
b.js("window.fake.run(); 0")
try:
    b.wait_for("window.fake.error || (window.fake.dc && window.fake.dc.readyState === 'open')", 60)
except TimeoutError:
    pass
print('fake log:', val(b, 'window.fake.log'), 'error:', b.js('window.fake.error'))
ok &= check('channel open', b.js("window.fake.dc && window.fake.dc.readyState === 'open'"))
answer = val(b, 'window.fake.answerBody')
ok &= check('answer sent as webtrc', answer and answer['payload']['type'] == 'webtrc' and answer['payload']['payload']['type'] == 'answer', answer and answer['payload']['type'])
b.wait_for("window.fake.received.length > 0", 10)
hello = val(b, 'window.fake.received[0]')
ok &= check('page said hello', hello == list(b'reMarkable') + [0, 0], hello)

# the screen: handshake, a grey frame in three pieces, a red square on it
b.js("window.fake.send(window.fake.msg(104, [2, 0], [2, 300], [2, 400]))")
b.wait_for("document.querySelector('.ss-stage') && !document.querySelector('.ss-stage').hidden", 10)
ok &= check('streaming shows the screen', b.js("document.querySelector('.ss-status').hidden") and b.js("document.querySelector('canvas.ss-screen').width") == 300)
b.js("(async () => { const f = window.fake; f.send(await f.frame([[0, 0, 300, 400, 0x8410]]), 3); f.send(await f.frame([[10, 20, 30, 30, 0xF800], [200, 300, 20, 20, 0x001F]])); })()")
time.sleep(1)
px = val(b, "(() => { const c = document.querySelector('canvas.ss-screen').getContext('2d'); const at = (x, y) => [...c.getImageData(x, y, 1, 1).data]; return [at(100, 100), at(15, 25), at(205, 305)]; })()")
ok &= check('grey frame drawn from three pieces', px[0] == [132, 130, 132, 255], px[0])
ok &= check('red and blue rectangles drawn', px[1] == [255, 0, 0, 255] and px[2] == [0, 0, 255, 255], px[1:])

# the pen
b.js("window.fake.send(window.fake.msg(100, [2, 150], [2, 200]))")
time.sleep(0.4)
pen = val(b, "(() => { const p = document.querySelector('.ss-pen'); const r = document.querySelector('canvas.ss-screen').getBoundingClientRect(); return { hidden: p.hidden, x: parseFloat(p.style.left) + 4, y: parseFloat(p.style.top) + 4, cx: r.left + r.width / 2, cy: r.top + r.height / 2 }; })()")
ok &= check('pen dot at the screen centre', not pen['hidden'] and abs(pen['x'] - pen['cx']) < 1 and abs(pen['y'] - pen['cy']) < 1, pen)
b.js("window.fake.send(window.fake.msg(100, [2, 0], [2, 400]))")
time.sleep(0.3)
pen = val(b, "(() => { const p = document.querySelector('.ss-pen'); const r = document.querySelector('canvas.ss-screen').getBoundingClientRect(); return { x: parseFloat(p.style.left) + 4, y: parseFloat(p.style.top) + 4, left: r.left, bottom: r.bottom }; })()")
ok &= check('pen dot at the bottom left corner', abs(pen['x'] - pen['left']) < 1 and abs(pen['y'] - pen['bottom']) < 1, pen)
b.js("window.fake.send(window.fake.msg(100, [2, 150], [2, 200]))")
b.shot(SHOTS + 'screenshare-streaming.png')

# the tablet turns: the short way, -90
b.js("window.fake.send(window.fake.msg(102, [4, 90]))")
time.sleep(0.8)
ok &= check('tablet rotation turns the screen', b.js("document.querySelector('canvas.ss-screen').style.transform") == 'rotate(-90deg)')
ok &= check('turned layout', b.js("document.querySelector('.ss-stage').classList.contains('turned')"))
b.shot(SHOTS + 'screenshare-turned.png')
click(b, 'Rotate right')
time.sleep(0.5)
ok &= check('rotate right button', b.js("document.querySelector('canvas.ss-screen').style.transform") == 'rotate(0deg)')

# full screen, the options, a backdrop, Escape
click(b, 'Full screen')
time.sleep(0.5)
st = val(b, "(() => { const s = document.querySelector('.ss-stage'); const r = s.getBoundingClientRect(); return { popped: s.classList.contains('popped'), top: s.classList.contains('at-top'), w: r.width, h: r.height, bg: getComputedStyle(s).backgroundColor }; })()")
ok &= check('popped out over the window', st['popped'] and st['w'] == 1280 and st['h'] == 860 and st['bg'] == 'rgb(0, 0, 0)', st)
ok &= check('controls on the right for a tall screen', not st['top'])
click(b, 'Options')
ok &= check('options open', b.js("!document.querySelector('.ss-options').hidden"))
b.js("document.querySelector('.ss-swatch[title=white]').click()")
time.sleep(0.3)
st = val(b, "(() => { const s = document.querySelector('.ss-stage'); return { bg: getComputedStyle(s).backgroundColor, light: s.classList.contains('light'), kept: localStorage.getItem('screenshare-backdrop') }; })()")
ok &= check('white backdrop, dark controls, remembered', st == {'bg': 'rgb(255, 255, 255)', 'light': True, 'kept': 'white'}, st)
b.shot(SHOTS + 'screenshare-popped-options.png')
b.js("document.querySelector('.ss-stage h1, main.page h1').dispatchEvent(new MouseEvent('mousedown', {bubbles: true}))")
ok &= check('a click outside closes the options', b.js("document.querySelector('.ss-options').hidden"))
b.js("document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape'}))")
time.sleep(0.3)
ok &= check('Escape leaves full screen', not b.js("document.querySelector('.ss-stage').classList.contains('popped')"))
click(b, 'Full screen')
b.size(420, 800)
time.sleep(0.5)
ok &= check('a narrow window moves the controls on top', b.js("document.querySelector('.ss-stage').classList.contains('at-top')"))
click(b, 'Options')
b.shot(SHOTS + 'screenshare-popped-top.png')
click(b, 'Options')
click(b, 'Leave full screen')
b.size(1280, 860)

# a broken message is dropped, the stream goes on
b.js("window.fake.send(new Uint8Array([0, 0, 1, 0, 0, 0, 4, 1, 2, 3, 4]))")
b.js("(async () => { const f = window.fake; f.send(await f.frame([[100, 100, 5, 5, 0x07E0]])); })()")
time.sleep(0.8)
px = val(b, "[...document.querySelector('canvas.ss-screen').getContext('2d').getImageData(102, 102, 1, 1).data]")
ok &= check('stream goes on after a broken frame', px == [0, 255, 0, 255], px)
warns = [l for l in b.logs if 'message dropped' in l]
ok &= check('the broken frame is a warning only', len(warns) == 1 and len(b.logs) == 1, b.logs)
b.logs.clear()

# disconnect: the tablet hears it, the page says so
click(b, 'Disconnect')
b.wait_for("window.fake.received.length > 1", 5)
bye = val(b, 'window.fake.received[1]')
ok &= check('tablet told to stop', bye == [0, 0, 0, 0x65], bye)
ok &= check('page says disconnected', 'Disconnected' in text(b, '.ss-status') and b.js("document.querySelector('.ss-stage').hidden"), text(b, '.ss-status'))
b.shot(SHOTS + 'screenshare-disconnected.png')
b.js("window.fake.leave()")
time.sleep(0.5)
click(b, 'Reconnect')
time.sleep(2.5)
ok &= check('reconnect waits again', 'Waiting' in text(b, '.ss-status'), text(b, '.ss-status'))

# a second share that the tablet ends: back to waiting
b.js(FAKE)
b.js("window.fake.run(); 0")
b.wait_for("window.fake.error || (window.fake.dc && window.fake.dc.readyState === 'open')", 60)
b.js("window.fake.send(window.fake.msg(104, [2, 0], [2, 300], [2, 400]))")
b.wait_for("!document.querySelector('.ss-stage').hidden", 10)
b.js("window.fake.leave()")
b.wait_for("((document.querySelector('.ss-status') || {}).textContent || '').includes('Waiting')", 30)
ok &= check('tablet ending the share: back to waiting', True)

# a third share, then leaving the page closes the connection
b.js(FAKE)
b.js("window.fake.run(); 0")
b.wait_for("window.fake.error || (window.fake.dc && window.fake.dc.readyState === 'open')", 60)
go(b, '/documents')
b.wait_for("window.fake.dc.readyState === 'closed'", 15)
ok &= check('leaving the page closes the channel', True)
b.js("window.fake.leave()")
b.js("window.polls = 0; const before = window.fetch; window.fetch = function (url) { if (String(url).includes('/screenshare/')) window.polls++; return before.apply(this, arguments); }")
time.sleep(4.5)
ok &= check('no polling after leaving', b.js('window.polls') == 0, b.js('window.polls'))
b.js("window.fetch = window.realFetch")
ok &= check('no console errors', not b.logs, b.logs)
print('ALL PASS' if ok else 'SOME FAILED')
