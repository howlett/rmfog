"""Screen share: the page's message reader on hand-made messages, packed by Python's zlib."""
import base64
import gzip
import json
import struct
import zlib
from common import *


def rect(x, y, w, h, pixels):
    px = b''.join(struct.pack('<H', p) for p in pixels)
    return struct.pack('>HHHHI', x, y, w, h, len(px)) + px


RAW = rect(3, 5, 2, 2, [0xF800, 0x07E0, 0x001F, 0xFFFF]) + rect(0, 0, 1, 1, [0x0000])
WANT = [{'x': 3, 'y': 5, 'w': 2, 'h': 2, 'px': [255, 0, 0, 255, 0, 255, 0, 255, 0, 0, 255, 255, 255, 255, 255, 255]},
        {'x': 0, 'y': 0, 'w': 1, 'h': 1, 'px': [0, 0, 0, 255]}]


def frame(packed, count=2, size=None):
    return bytes([0]) + struct.pack('>HI', count, len(packed) if size is None else size) + packed


def flushed(data):
    """zlib as the tablet sends it: the frame ends with a flush, not the stream's end."""
    c = zlib.compressobj()
    return c.compress(data) + c.flush(zlib.Z_SYNC_FLUSH)


def raw_deflate(data):
    c = zlib.compressobj(wbits=-15)
    return c.compress(data) + c.flush()


def parse(b, data):
    """parseMessage in the page; its result, or the error it threw."""
    return val(b, """(async () => {
      const m = await import('/assets/screenshare.js');
      const bytes = Uint8Array.from(atob(%s), (c) => c.charCodeAt(0));
      try {
        const msg = await m.parseMessage(bytes.buffer);
        if (msg.rects) {
          msg.rects = msg.rects.map((r) => ({ x: r.x, y: r.y, w: r.image.width, h: r.image.height, px: [...r.image.data] }));
        }
        return msg;
      } catch (e) {
        return { error: String(e) };
      }
    })()""" % json.dumps(base64.b64encode(data).decode()))


b = browser()
go(b, '/screenshare')
b.wait_for("!!document.querySelector('.ss-status')")
ok = True
zl = zlib.compress(RAW)
ok &= check('zlib frame: header byte 0x78', zl[0] == 0x78)
got = parse(b, frame(zl))
ok &= check('zlib frame unpacked to the right pixels', got.get('rects') == WANT, got)
got = parse(b, frame(gzip.compress(RAW)))
ok &= check('gzip frame unpacked too (pako read both)', got.get('rects') == WANT, got)
got = parse(b, frame(raw_deflate(RAW)))
ok &= check('raw deflate refused (pako wanted a header too)', 'error' in got, got)
got = parse(b, frame(flushed(RAW)))
ok &= check('a frame ended with a flush, as the tablet sends it', got.get('rects') == WANT, got)
c = zlib.compressobj()
first = c.compress(RAW[:20]) + c.flush(zlib.Z_SYNC_FLUSH)     # the first rect is 20 bytes
got = parse(b, frame(first))
ok &= check('a frame cut after its first rect: that rect alone, as pako 1 gave', got.get('rects') == WANT[:1], got)
got = parse(b, frame(b'\x78\x9c\xff\xff\xff\xff'))
ok &= check('a stream that unpacks to nothing refused', 'error' in got, got)
got = parse(b, frame(zl, size=len(zl) + 10))
ok &= check('packed size past the end refused', 'exceeds' in got.get('error', ''), got)
got = parse(b, bytes([104, 0, 0]) + struct.pack('>HH', 1404, 1872))
ok &= check('handshake', got == {'type': 104, 'width': 1404, 'height': 1872}, got)
got = parse(b, bytes([100]) + struct.pack('>HH', 700, 900))
ok &= check('cursor', got == {'type': 100, 'x': 700, 'y': 900}, got)
got = parse(b, bytes([102]) + struct.pack('>I', 90))
ok &= check('rotation 90 reads as 270', got == {'type': 102, 'degrees': 270}, got)
got = parse(b, bytes([102]) + struct.pack('>I', 0))
ok &= check('rotation 0', got == {'type': 102, 'degrees': 0}, got)
got = parse(b, bytes([103]))
ok &= check('ping', got == {'type': 103}, got)
got = parse(b, bytes([7, 1, 2]))
ok &= check('unknown type refused', 'unknown message type 7' in got.get('error', ''), got)
# a big frame: a whole 1404x1872 screen of one grey
big = rect(0, 0, 1404, 1872, [0x8410] * (1404 * 1872))
got = val(b, """(async () => {
  const m = await import('/assets/screenshare.js');
  const bytes = Uint8Array.from(atob(%s), (c) => c.charCodeAt(0));
  const t = performance.now();
  const msg = await m.parseMessage(bytes.buffer);
  const r = msg.rects[0];
  return { w: r.image.width, h: r.image.height, first: [...r.image.data.slice(0, 4)], ms: Math.round(performance.now() - t) };
})()""" % json.dumps(base64.b64encode(frame(flushed(big), count=1)).decode()))
ok &= check('full screen frame, ended with a flush', got['w'] == 1404 and got['h'] == 1872 and got['first'] == [132, 130, 132, 255], got)
ok &= check('no console errors', not b.logs, b.logs)
print('ALL PASS' if ok else 'SOME FAILED')
