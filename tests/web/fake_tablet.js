// A pretend tablet in the test page: pairs with the server, opens a screen share room,
// offers WebRTC through the device API and streams over the data channel.
(() => {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const until = async (test, ms = 20000) => {
    const end = Date.now() + ms;
    while (!test()) {
      if (Date.now() > end) throw new Error('timed out waiting for ' + test);
      await sleep(100);
    }
  };
  const realFetch = window.realFetch || (window.realFetch = window.fetch);
  const f = window.fake = { log: [], received: [], error: null };

  // the page's answer, caught on its way to the server
  let gotAnswer;
  f.answer = new Promise((resolve) => { gotAnswer = resolve; });
  window.fetch = function (url, opts) {
    if (String(url).includes('/screenshare/room/') && String(url).endsWith('/answer') && opts && opts.body) {
      gotAnswer(JSON.parse(opts.body));
    }
    return realFetch.apply(this, arguments);
  };

  async function pair() {
    if (window.fakeAuth) return window.fakeAuth;
    const code = await (await realFetch('/ui/api/newcode')).json();
    const dev = await realFetch('/token/json/2/device/new', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ code, deviceDesc: 'remarkable', deviceID: 'fake-tablet' }) });
    if (!dev.ok) throw new Error('device token: ' + dev.status);
    const devToken = await dev.text();
    const usr = await realFetch('/token/json/2/user/new', { method: 'POST', headers: { Authorization: 'Bearer ' + devToken } });
    if (!usr.ok) throw new Error('user token: ' + usr.status);
    window.fakeAuth = { Authorization: 'Bearer ' + (await usr.text()), 'Content-Type': 'application/json' };
    return window.fakeAuth;
  }

  f.pair = pair;
  f.direct = (payload) => realFetch('/screenshare/v1/rooms/' + f.room + '/messages/direct', { method: 'POST', headers: f.auth,
    body: JSON.stringify({ targetClientId: 'web', payload: { type: 'webtrc', payload } }) });

  f.run = async () => {
    try {
      f.auth = await pair();
      const pc = f.pc = new RTCPeerConnection();
      const dc = f.dc = pc.createDataChannel('screenshare');
      dc.binaryType = 'arraybuffer';
      dc.onmessage = (e) => f.received.push([...new Uint8Array(e.data)]);
      dc.onopen = () => f.log.push('open');
      dc.onclose = () => f.log.push('closed');
      const candidates = [];
      pc.onicecandidate = (e) => { if (e.candidate && e.candidate.candidate) candidates.push(e.candidate); };
      const offer = await pc.createOffer();
      await pc.setLocalDescription(offer);
      await until(() => pc.iceGatheringState === 'complete', 10000).catch(() => {});
      f.log.push('candidates ' + candidates.length);

      const room = await (await realFetch('/screenshare/v1/rooms', { method: 'POST', headers: f.auth })).json();
      f.room = room.roomId;
      f.log.push('room');
      // once the page asks for the offer, the server has cleared the room's old messages
      await until(() => ((document.querySelector('.ss-status') || {}).textContent || '').includes('Connecting'));
      await sleep(600);
      // the offer without candidates, then each candidate on its own, as a tablet trickles them
      await f.direct({ type: 'offer', description: offer.sdp });
      for (const c of candidates) {
        await f.direct({ type: 'candidate', candidate: c.candidate, mid: c.sdpMid });
      }
      f.log.push('offer sent');
      const answer = await f.answer;
      f.answerBody = answer;
      await pc.setRemoteDescription({ type: 'answer', sdp: answer.payload.payload.description });
      f.log.push('answered');
      await until(() => dc.readyState === 'open', 20000);
    } catch (e) {
      f.error = String(e);
    }
  };

  // zlib-pack as the tablet does: each frame ends with a flush, not the stream's end (a
  // zlib header, the data in stored blocks, the empty block a flush writes; no last block,
  // no checksum).  A browser's own compressor always ends the stream, which hid the page
  // throwing every real frame away.
  f.flushed = (raw) => {
    const out = [Uint8Array.of(0x78, 0x01)];
    for (let at = 0; at < raw.length; at += 65535) {
      const piece = raw.subarray(at, at + 65535);
      const n = piece.length;
      out.push(Uint8Array.of(0, n & 0xff, n >> 8, ~n & 0xff, (~n >> 8) & 0xff), piece);
    }
    out.push(Uint8Array.of(0, 0, 0, 0xff, 0xff));
    const packed = new Uint8Array(out.reduce((sum, p) => sum + p.length, 0));
    out.reduce((at, p) => (packed.set(p, at), at + p.length), 0);
    return packed;
  };

  // pack rectangles [x, y, w, h, rgb565] into a frame message
  f.frame = async (rects) => {
    const parts = [];
    for (const [x, y, w, h, colour] of rects) {
      const head = new DataView(new ArrayBuffer(12));
      head.setUint16(0, x); head.setUint16(2, y); head.setUint16(4, w); head.setUint16(6, h);
      head.setUint32(8, w * h * 2);
      const px = new DataView(new ArrayBuffer(w * h * 2));
      for (let i = 0; i < w * h; i++) px.setUint16(i * 2, colour, true);
      parts.push(new Uint8Array(head.buffer), new Uint8Array(px.buffer));
    }
    const raw = new Uint8Array(await new Blob(parts).arrayBuffer());
    const packed = f.flushed(raw);
    const msg = new Uint8Array(7 + packed.length);
    const v = new DataView(msg.buffer);
    v.setUint8(0, 0); v.setUint16(1, rects.length); v.setUint32(3, packed.length);
    msg.set(packed, 7);
    return msg;
  };

  // send a message, split into pieces as a big one is
  f.send = (bytes, pieces = 1) => {
    const size = Math.ceil(bytes.length / pieces);
    for (let at = 0; at < bytes.length; at += size) {
      f.dc.send(bytes.slice(at, at + size).buffer);
    }
  };
  f.msg = (type, ...fields) => {
    const v = new DataView(new ArrayBuffer(1 + fields.reduce((n, [bytes]) => n + bytes, 0)));
    v.setUint8(0, type);
    let at = 1;
    for (const [bytes, value] of fields) {
      bytes === 2 ? v.setUint16(at, value) : v.setUint32(at, value);
      at += bytes;
    }
    return new Uint8Array(v.buffer);
  };
  f.leave = async () => {
    if (f.pc) f.pc.close();
    if (f.room) await realFetch('/screenshare/v1/rooms/' + f.room, { method: 'DELETE', headers: f.auth });
  };
})();
