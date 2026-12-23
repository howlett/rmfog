// Screen share: the tablet's screen, live.  The tablet offers a WebRTC connection through
// the server, and sends its screen over a data channel as zlib-packed rectangles of
// RGB565 pixels, with the pen's place and the screen's rotation.
import { el, show, request, getJSON, errorText } from './lib.js';

const MSG = { FRAMEBUFFER: 0, CURSOR: 100, SHUTDOWN: 101, ROTATION: 102, PING: 103, HANDSHAKE: 104 };

// a frame: type (1 byte), rectangles (2, big-endian), packed size (4, big-endian), zlib data
const HEADER_SIZE = 7;
// a rectangle, unpacked: x, y, width, height (2 bytes each), pixel bytes (4), the pixels
const RECT_HEADER_SIZE = 12;

const BACKDROPS = { white: '#ffffff', 'off-white': '#f9f6f1', gray: '#2d2d2d', black: '#000000' };

// Small icons of this page's own (16x16, drawn with currentColor), as lib.js draws its.
const GLYPHS = {
  left: '<path d="M3 8a5 5 0 1 0 1.5-3.5 M4.5 1.5v3h3" fill="none" stroke="currentColor" stroke-width="1.3"/>',
  right: '<path d="M13 8a5 5 0 1 1-1.5-3.5 M11.5 1.5v3h-3" fill="none" stroke="currentColor" stroke-width="1.3"/>',
  shrink: '<path d="M6 2v4H2 M10 2v4h4 M6 14v-4H2 M10 14v-4h4" fill="none" stroke="currentColor" stroke-width="1.4"/>',
  gear: '<path d="M12.6 6.4L14.5 7v2l-1.9.6-.2.5.9 1.8-1.4 1.4-1.8-.9-.5.2L9 14.5H7l-.6-1.9-.5-.2-1.8.9-1.4-1.4.9-1.8-.2-.5L1.5 9V7l1.9-.6.2-.5-.9-1.8 1.4-1.4 1.8.9.5-.2L7 1.5h2l.6 1.9.5.2 1.8-.9 1.4 1.4-.9 1.8z" fill="none" stroke="currentColor" stroke-width="1.1" stroke-linejoin="round"/><circle cx="8" cy="8" r="2" fill="none" stroke="currentColor" stroke-width="1.2"/>',
};

function glyph(name) {
  const span = el('span', { class: 'icon', 'aria-hidden': 'true' });
  // a constant of this file, never data from the server
  span.innerHTML = '<svg viewBox="0 0 16 16" width="16" height="16">' + GLYPHS[name] + '</svg>';
  return span;
}

// --- the tablet's messages -----------------------------------------------------------

// Puts back together a frame the data channel split into several messages; other
// messages pass as they are.
class FrameAssembler {
  constructor() {
    this.reset();
  }

  reset() {
    this.buffer = null;
    this.expected = 0;
    this.received = 0;
  }

  // The whole message, or null while a frame is still arriving.
  process(data) {
    if (this.buffer) {
      return this.append(data);
    }
    if (data.byteLength < HEADER_SIZE) {
      return data;
    }
    const view = new DataView(data);
    if (view.getUint8(0) !== MSG.FRAMEBUFFER) {
      return data;
    }
    const total = HEADER_SIZE + view.getUint32(3, false);
    if (data.byteLength >= total) {
      return data;
    }
    this.expected = total;
    this.buffer = new Uint8Array(total);
    this.buffer.set(new Uint8Array(data), 0);
    this.received = data.byteLength;
    return null;
  }

  append(data) {
    const chunk = new Uint8Array(data);
    const take = Math.min(chunk.byteLength, this.expected - this.received);
    this.buffer.set(chunk.subarray(0, take), this.received);
    this.received += take;
    if (this.received < this.expected) {
      return null;
    }
    const done = this.buffer.buffer;
    this.reset();
    return done;
  }
}

// Unpack a zlib stream, as pako.inflate (1.0.11) did for the old page: it reads zlib, or
// gzip when the stream starts with gzip's two magic bytes.  The tablet ends each frame
// with a flush, not the stream's end, so the browser's decompressor hands over all of
// it and then fails ("ended without reaching the stream end"); pako 1 returned what it
// had, and so does this.  A frame cut short keeps its whole rects; decodeFramebuffer
// drops a cut one.  Read with a reader: through a Response, Firefox logs a broken
// stream as an error of the page's.
async function inflate(bytes) {
  const format = bytes[0] === 0x1f && bytes[1] === 0x8b ? 'gzip' : 'deflate';
  const reader = new Blob([bytes]).stream().pipeThrough(new DecompressionStream(format)).getReader();
  const chunks = [];
  let length = 0;
  try {
    for (let r = await reader.read(); !r.done; r = await reader.read()) {
      chunks.push(r.value);
      length += r.value.length;
    }
  } catch (err) {
    if (!length) {
      throw err;
    }
  }
  const out = new Uint8Array(length);
  let at = 0;
  for (const chunk of chunks) {
    out.set(chunk, at);
    at += chunk.length;
  }
  return out;
}

async function decodeFramebuffer(data, view) {
  const count = view.getUint16(1, false);
  const packed = view.getUint32(3, false);
  if (HEADER_SIZE + packed > data.byteLength) {
    throw new Error('packed size exceeds the message');
  }
  const raw = await inflate(new Uint8Array(data, HEADER_SIZE, packed));
  const rv = new DataView(raw.buffer, raw.byteOffset, raw.byteLength);
  const rects = [];
  let pos = 0;
  for (let i = 0; i < count; i++) {
    if (pos + RECT_HEADER_SIZE > raw.byteLength) {
      break;
    }
    const x = rv.getUint16(pos, false);
    const y = rv.getUint16(pos + 2, false);
    const w = rv.getUint16(pos + 4, false);
    const h = rv.getUint16(pos + 6, false);
    const size = rv.getUint32(pos + 8, false);
    if (pos + RECT_HEADER_SIZE + size > raw.byteLength) {
      break;
    }
    if (w && h) {
      const px = new DataView(raw.buffer, raw.byteOffset + pos + RECT_HEADER_SIZE, size);
      const image = new ImageData(w, h);
      const out = image.data;
      const pixels = Math.min(w * h, size >> 1);
      for (let p = 0; p < pixels; p++) {
        const v = px.getUint16(p * 2, true);
        const r = (v >> 11) & 0x1f;
        const g = (v >> 5) & 0x3f;
        const b = v & 0x1f;
        out[p * 4] = (r << 3) | (r >> 2);
        out[p * 4 + 1] = (g << 2) | (g >> 4);
        out[p * 4 + 2] = (b << 3) | (b >> 2);
        out[p * 4 + 3] = 255;
      }
      rects.push({ x, y, image });
    }
    pos += RECT_HEADER_SIZE + size;
  }
  return { type: MSG.FRAMEBUFFER, rects };
}

// One whole message from the tablet, read.  Exported for the tests.
export async function parseMessage(data) {
  if (data.byteLength < 1) {
    throw new Error('empty message');
  }
  const view = new DataView(data);
  const type = view.getUint8(0);
  switch (type) {
  case MSG.HANDSHAKE:
    if (data.byteLength < HEADER_SIZE) {
      throw new Error('short handshake');
    }
    return { type, width: view.getUint16(3, false), height: view.getUint16(5, false) };
  case MSG.FRAMEBUFFER:
    return decodeFramebuffer(data, view);
  case MSG.CURSOR:
    return { type, x: view.getUint16(1, false), y: view.getUint16(3, false) };
  case MSG.ROTATION:
    return { type, degrees: (360 - view.getUint32(1, false)) % 360 };
  case MSG.SHUTDOWN:
  case MSG.PING:
    return { type };
  default:
    throw new Error('unknown message type ' + type);
  }
}

// --- the page --------------------------------------------------------------------------

function isLight(hex) {
  const c = hex.replace('#', '');
  const r = parseInt(c.slice(0, 2), 16);
  const g = parseInt(c.slice(2, 4), 16);
  const b = parseInt(c.slice(4, 6), 16);
  return (r * 299 + g * 587 + b * 114) / 1000 > 128;
}

// The message (an offer, a candidate) inside a signalling message, the tablet's
// "webtrc" wrapper taken off.
function innerOf(message) {
  let p = message.payload;
  if (p && p.type === 'webtrc' && p.payload) {
    p = p.payload;
  }
  return p || {};
}

export function render(container) {
  const s = {
    alive: true,
    status: null,             // waiting, connecting, streaming or error
    disconnected: false,      // the viewer pressed Disconnect
    poll: null,
    pc: null,
    dc: null,
    pen: null,                // the pen's place on the screen, when near it
    turn: 0,                  // the screen's rotation as drawn, in degrees
    poppedOut: false,
    place: 'right',           // where the popped-out controls sit: right or top
    options: false,
    optionsAt: 'right',
    backdrop: localStorage.getItem('screenshare-backdrop') || 'black',
    custom: localStorage.getItem('screenshare-custom-color') || '#808080',
  };

  const status = el('div', { class: 'ss-status', role: 'status' });
  const canvas = el('canvas', { class: 'ss-screen' });
  const pen = el('div', { class: 'ss-pen', hidden: true });
  const button = (content, onclick, title) =>
    el('button', { class: 'btn', type: 'button', title, 'aria-label': title, onclick }, content);

  // the controls under the screen
  const bar = el('div', { class: 'ss-bar' },
    button(glyph('left'), () => rotate(-90), 'Rotate left'),
    button(glyph('right'), () => rotate(90), 'Rotate right'),
    button('Full screen', () => popOut(true)),
    button('Disconnect', () => disconnect()));

  // popped out: two buttons in the corner, and the options they open
  const swatches = Object.entries(BACKDROPS).map(([name, color]) =>
    el('button', { class: 'ss-swatch', type: 'button', title: name, 'aria-label': name, style: 'background:' + color,
      onclick: () => setBackdrop(name) }));
  const picker = el('input', { type: 'color', value: s.custom, title: 'Your own colour',
    onclick: () => setBackdrop(s.custom),
    oninput: (e) => {
      s.custom = e.target.value;
      localStorage.setItem('screenshare-custom-color', s.custom);
      setBackdrop(s.custom);
    } });
  const custom = el('label', { class: 'ss-swatch ss-custom', title: 'Your own colour' }, picker);
  const options = el('div', { class: 'ss-options', hidden: true },
    el('div', { class: 'ss-row' },
      button([glyph('left'), 'Rotate left'], () => rotate(-90)),
      button([glyph('right'), 'Rotate right'], () => rotate(90))),
    button('Disconnect', () => disconnect()),
    el('div', { class: 'ss-row ss-backdrops' }, swatches, custom));
  const corner = el('div', { class: 'ss-corner' },
    button(glyph('shrink'), () => popOut(false), 'Leave full screen'),
    button(glyph('gear'), () => toggleOptions(), 'Options'),
    options);

  const stage = el('div', { class: 'ss-stage', hidden: true }, canvas, pen, bar, corner);

  // --- what shows --------------------------------------------------------------------

  const backdropColor = () => BACKDROPS[s.backdrop] || s.backdrop;
  // the screen's rotation as drawn, from 0 to 270
  const angle = () => ((s.turn % 360) + 360) % 360;

  function setStatus(next, message) {
    s.status = next;
    stage.hidden = next !== 'streaming';
    status.hidden = next === 'streaming';
    if (next === 'waiting') {
      show(status, el('span', { class: 'spinner' }), 'Waiting for the tablet to share its screen…');
    } else if (next === 'connecting') {
      show(status, el('span', { class: 'spinner' }), 'Connecting to the tablet…');
    } else if (next === 'error') {
      show(status, el('span', { class: 'what' }, message),
        el('button', { class: 'btn', type: 'button', onclick: () => { s.disconnected = false; wait(); } },
          s.disconnected ? 'Reconnect' : 'Try again'));
    }
    layout();
  }

  function layout() {
    stage.classList.toggle('popped', s.poppedOut);
    stage.classList.toggle('turned', angle() % 180 !== 0);
    stage.classList.toggle('at-top', s.place === 'top');
    stage.classList.toggle('light', s.poppedOut && isLight(backdropColor()));
    stage.style.background = s.poppedOut ? backdropColor() : '';
    canvas.style.transform = 'rotate(' + s.turn + 'deg)';
    options.hidden = !s.options;
    options.classList.toggle('at-top', s.optionsAt === 'top');
    swatches.forEach((b) => b.classList.toggle('chosen', b.title === s.backdrop));
    custom.classList.toggle('chosen', !BACKDROPS[s.backdrop]);
    placePen();
  }

  // The pen's dot over the screen, turned as the screen is.
  function placePen() {
    if (s.status !== 'streaming' || !s.pen || (s.pen.x === 0 && s.pen.y === 0) || !canvas.width) {
      pen.hidden = true;
      return;
    }
    const rect = canvas.getBoundingClientRect();
    const rot = angle();
    const sideways = rot % 180 !== 0;
    const scaleX = (sideways ? rect.height : rect.width) / canvas.width;
    const scaleY = (sideways ? rect.width : rect.height) / canvas.height;
    const cx = (s.pen.x - canvas.width / 2) * scaleX;
    const cy = (s.pen.y - canvas.height / 2) * scaleY;
    const rad = rot * Math.PI / 180;
    const x = rect.left + rect.width / 2 + cx * Math.cos(rad) - cy * Math.sin(rad);
    const y = rect.top + rect.height / 2 + cx * Math.sin(rad) + cy * Math.cos(rad);
    pen.hidden = false;
    pen.style.left = (x - 4) + 'px';
    pen.style.top = (y - 4) + 'px';
  }

  // Popped out, the controls go to the right of a screen narrower than the window, else on top.
  function placeControls() {
    if (!canvas.width || !canvas.height) {
      return;
    }
    const aspect = angle() % 180 !== 0 ? canvas.height / canvas.width : canvas.width / canvas.height;
    s.place = aspect < (window.innerWidth - 50) / window.innerHeight ? 'right' : 'top';
  }

  function rotate(degrees) {
    s.turn += degrees;
    if (s.poppedOut) {
      placeControls();
    }
    layout();
  }

  function popOut(on) {
    s.poppedOut = on;
    s.options = false;
    if (on) {
      placeControls();
    }
    layout();
  }

  function toggleOptions() {
    s.options = !s.options;
    s.optionsAt = s.place;
    layout();
  }

  function setBackdrop(value) {
    s.backdrop = value;
    localStorage.setItem('screenshare-backdrop', value);
    layout();
  }

  // --- the connection ----------------------------------------------------------------

  // Ask every two seconds whether the tablet shares its screen.
  function wait() {
    close();
    setStatus('waiting');
    const check = async () => {
      try {
        await getJSON('/screenshare/room');
      } catch (e) {
        return;     // nothing shared yet
      }
      if (s.alive && s.status === 'waiting') {
        clearInterval(s.poll);
        join();
      }
    };
    clearInterval(s.poll);
    s.poll = setInterval(check, 2000);
    check();
  }

  // Take the tablet's offer and send it our answer.
  async function join() {
    setStatus('connecting');
    let pc = null;
    try {
      let data;
      try {
        // the server asks the tablet for an offer, and waits for it up to 30 s
        data = await getJSON('/screenshare/offer');
      } catch (e) {
        throw new Error('The tablet sent no offer: ' + errorText(e));
      }
      if (!s.alive || s.status !== 'connecting') {
        return;
      }
      pc = connect(data.iceServers);
      const messages = data.messages || [];
      const offer = messages.find((m) => innerOf(m).type === 'offer');
      if (!offer) {
        throw new Error('The tablet sent no offer.');
      }
      const inner = innerOf(offer);
      await pc.setRemoteDescription({ type: 'offer', sdp: inner.description || inner.sdp });
      for (const m of messages) {
        const c = innerOf(m);
        if (c.type === 'candidate') {
          await pc.addIceCandidate({ candidate: c.candidate, sdpMid: c.mid || '0' });
        }
      }
      await pc.setLocalDescription(await pc.createAnswer());
      await gathered(pc);
      if (s.pc !== pc) {
        return;
      }
      await request('POST', '/screenshare/room/' + encodeURIComponent(data.roomId) + '/answer', { json: {
        targetClientId: offer.clientId,
        payload: { type: 'webtrc', payload: { type: 'answer', description: pc.localDescription.sdp } },
      } });
    } catch (e) {
      if (s.alive && (!pc || s.pc === pc)) {
        close();
        setStatus('error', errorText(e));
      }
    }
  }

  // Our candidates go in the answer, none trickle after it: the tablet crashes on mDNS
  // candidates.  Wait for them, but no more than 5 s.
  function gathered(pc) {
    if (pc.iceGatheringState === 'complete') {
      return Promise.resolve();
    }
    return new Promise((resolve) => {
      const check = () => {
        if (pc.iceGatheringState === 'complete') {
          pc.removeEventListener('icegatheringstatechange', check);
          resolve();
        }
      };
      pc.addEventListener('icegatheringstatechange', check);
      setTimeout(resolve, 5000);
    });
  }

  function connect(iceServers) {
    close();
    const config = {};
    if (iceServers && iceServers.length) {
      // the server names each server's address url, where the browser wants urls
      config.iceServers = iceServers.map(({ url, ...rest }) => ({ urls: url, ...rest }));
    }
    const pc = new RTCPeerConnection(config);
    s.pc = pc;
    pc.ondatachannel = (e) => receive(e.channel);
    pc.onconnectionstatechange = () => {
      if (s.pc === pc && (pc.connectionState === 'failed' || pc.connectionState === 'disconnected')) {
        close();
        if (!s.disconnected) {
          wait();
        }
      }
    };
    return pc;
  }

  function close() {
    s.dc = null;
    if (s.pc) {
      s.pc.close();
      s.pc = null;
    }
  }

  // The tablet's channel: say hello, then draw what it sends, in the order it sends it.
  function receive(dc) {
    dc.binaryType = 'arraybuffer';
    s.dc = dc;
    const ch = { ctx: null, width: 0, height: 0, turn: 0 };
    const assembler = new FrameAssembler();
    let queue = Promise.resolve();

    dc.onopen = () => {
      const name = new TextEncoder().encode('reMarkable');
      const hello = new Uint8Array(name.length + 2);
      hello.set(name);
      dc.send(hello.buffer);
    };
    dc.onmessage = (e) => {
      if (!(e.data instanceof ArrayBuffer)) {
        return;
      }
      const whole = assembler.process(e.data);
      if (!whole) {
        return;
      }
      queue = queue.then(() => parseMessage(whole))
        .then((msg) => {
          if (s.dc === dc) {
            apply(ch, msg);
          }
        })
        .catch((err) => console.warn('[screenshare] message dropped:', err));
    };
    dc.onclose = () => {
      if (s.dc === dc) {
        close();
        if (!s.disconnected) {
          wait();
        }
      }
    };
  }

  function apply(ch, msg) {
    switch (msg.type) {
    case MSG.HANDSHAKE:
      ch.width = msg.width;
      ch.height = msg.height;
      canvas.width = ch.width;
      canvas.height = ch.height;
      ch.ctx = canvas.getContext('2d', { willReadFrequently: true });
      if (s.poppedOut) {
        placeControls();
      }
      setStatus('streaming');
      break;
    case MSG.FRAMEBUFFER:
      if (!ch.ctx) {
        break;
      }
      for (const r of msg.rects) {
        const { width: w, height: h } = r.image;
        // a whole screen from the corner: the tablet may have changed its size
        if (r.x === 0 && r.y === 0 && w >= ch.width * 0.9 && h >= ch.height * 0.9) {
          ch.width = w;
          ch.height = h;
          canvas.width = w;
          canvas.height = h;
        }
        ch.ctx.putImageData(r.image, r.x, r.y);
      }
      break;
    case MSG.CURSOR:
      if (!ch.ctx) {
        break;
      }
      s.pen = { x: msg.x, y: msg.y };
      placePen();
      break;
    case MSG.ROTATION:
      if (msg.degrees !== ch.turn) {
        // turn the short way round
        s.turn += ((msg.degrees - ch.turn + 540) % 360) - 180;
        ch.turn = msg.degrees;
        if (s.poppedOut) {
          placeControls();
        }
        layout();
      }
      break;
    }
  }

  // Tell the tablet to stop, and stop.
  function disconnect() {
    if (s.dc && s.dc.readyState === 'open') {
      const bye = new ArrayBuffer(4);
      new DataView(bye).setInt32(0, MSG.SHUTDOWN, false);
      s.dc.send(bye);
    }
    close();
    s.poppedOut = false;
    s.options = false;
    s.disconnected = true;
    s.pen = null;
    setStatus('error', 'Disconnected. Start a new screen share on the tablet to see it again.');
  }

  // --- the window ----------------------------------------------------------------------

  const onResize = () => {
    if (s.poppedOut) {
      placeControls();
      layout();
    } else {
      placePen();
    }
  };
  // a click outside the popped-out controls closes their options
  const onDown = (e) => {
    if (s.options && !corner.contains(e.target)) {
      s.options = false;
      layout();
    }
  };
  const onKey = (e) => {
    if (e.key === 'Escape' && s.poppedOut) {
      popOut(false);
    }
  };
  window.addEventListener('resize', onResize);
  document.addEventListener('mousedown', onDown);
  document.addEventListener('keydown', onKey);
  canvas.addEventListener('transitionend', placePen);
  container.addEventListener('scroll', placePen);

  show(container, el('div', { class: 'ss' },
    el('h1', {}, 'Screen share'),
    el('p', { class: 'lead' }, 'Start a screen share on the tablet, and its screen shows here.'),
    status, stage));

  if (!window.RTCPeerConnection || !window.DecompressionStream) {
    show(status, 'This browser cannot show a screen share: it lacks WebRTC or DecompressionStream.');
  } else {
    wait();
  }

  return () => {
    s.alive = false;
    clearInterval(s.poll);
    close();
    window.removeEventListener('resize', onResize);
    document.removeEventListener('mousedown', onDown);
    document.removeEventListener('keydown', onKey);
    container.removeEventListener('scroll', placePen);
  };
}
