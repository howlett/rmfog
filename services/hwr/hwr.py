#!/usr/bin/env python3
"""Handwriting recognition for the reMarkable, by a vision model in Ollama.

The tablet's "Convert to text" sends its strokes to the cloud, and the server passes
them on to MyScript's batch API (RMAPI_HWR_HOST + /api/v4.0/iink/batch) and hands the
answer back unchanged.  This stands in for MyScript: it draws the strokes as an image,
asks the vision model to read it, and answers in MyScript's JIIX format, so the
handwriting never leaves the house and needs no MyScript account.

    POST /api/v4.0/iink/batch   MyScript's request: strokeGroups[].strokes[] with x and y
                                lists, configuration.lang, contentType; answered in JIIX

The tablet (3.29) asks for "Raw Content", and its parser (xochitl's jiixParserV2) reads the
answer's elements: a Text element's label and words, and their bounding boxes.  A plain
Text block, without elements, it drops without a word.  Boxes are in millimetres, as
MyScript's are, from the strokes and the request's xDPI and yDPI.  The model gives text, not
positions, so each line gets its share of the strokes' height and each word its share of
the line by length.  A line break within a paragraph reflows to a space; one before a new
paragraph or list item reflows to the paragraph separator, which the tablet keeps.
    GET  /health                "ok"

Environment: OLLAMA_URL (http://host.docker.internal:11434), OLLAMA_MODEL
(qwen3-vl:8b-instruct), PORT (8100), and DEBUG_DIR: when set, the last request and the
image drawn from it and the answer are kept there, for when a conversion comes back wrong.
"""
import base64
import io
import json
import os
import re
import sys
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from PIL import Image, ImageDraw

OLLAMA = os.environ.get('OLLAMA_URL', 'http://host.docker.internal:11434').rstrip('/')
MODEL = os.environ.get('OLLAMA_MODEL', 'qwen3-vl:8b-instruct')
PORT = int(os.environ.get('PORT', '8100'))
DEBUG_DIR = os.environ.get('DEBUG_DIR', '')
# what a line break before a new paragraph or list item reflows to.  The tablet drops a
# newline however it is sent, but stores the paragraph separator as a newline in the page:
# a new paragraph.  The line separator it keeps as a break inside the paragraph, spaced
# unlike the others.
NEW_PARAGRAPH = '\u2029'

MAX_W, MAX_H = 1600, 1200   # the drawing's largest size; the model reads it fine at that
MAX_UP = 3.0                # a small selection is enlarged at most this much
MARGIN = 40
JIIX = 'application/vnd.myscript.jiix'

PROMPT = ('This image shows handwriting from a note-taking tablet.  Transcribe it exactly '
          'as written, keeping its line breaks.  Do not correct the spelling, add '
          'punctuation, translate or describe the image.  If a word is hard to read, give '
          'your best reading of it.  Keep list markers at the start of their line: write a '
          'bullet dot as "\u2022 ", a dash as "- ", an empty checkbox as "\u2610 ", a ticked '
          'one as "\u2611 ", and numbers or letters as written, such as "1. " or "a) ".  '
          'Answer with the transcribed text only.')


def log(*words):
    print(time.strftime('%Y-%m-%d %H:%M:%S'), *words, file=sys.stderr, flush=True)


def strokes_of(req):
    """Each stroke as a list of (x, y): from strokeGroups, or a top-level strokes list."""
    groups = req.get('strokeGroups') or [{'strokes': req.get('strokes') or []}]
    out = []
    for g in groups:
        for s in g.get('strokes') or []:
            xs, ys = s.get('x') or [], s.get('y') or []
            if xs and len(xs) == len(ys):
                out.append(list(zip(xs, ys)))
    return out


def draw(strokes):
    """Black strokes on white, scaled to fit MAX_W x MAX_H."""
    xs = [x for s in strokes for x, _ in s]
    ys = [y for s in strokes for _, y in s]
    x0, y0 = min(xs), min(ys)
    w, h = max(max(xs) - x0, 1), max(max(ys) - y0, 1)
    scale = min(MAX_W / w, MAX_H / h, MAX_UP)
    img = Image.new('L', (int(w * scale) + 2 * MARGIN, int(h * scale) + 2 * MARGIN), 255)
    pen = ImageDraw.Draw(img)
    width = max(2, round(2.5 * scale))
    for s in strokes:
        pts = [((x - x0) * scale + MARGIN, (y - y0) * scale + MARGIN) for x, y in s]
        if len(pts) == 1:
            (x, y), r = pts[0], width / 2
            pen.ellipse((x - r, y - r, x + r, y + r), fill=0)
        else:
            pen.line(pts, fill=0, width=width, joint='curve')
    return img


def read(img, lang):
    buf = io.BytesIO()
    img.save(buf, format='PNG')
    prompt = PROMPT + (' The writing is probably in the language %s.' % lang if lang else '')
    body = json.dumps({'model': MODEL, 'stream': False, 'options': {'temperature': 0},
                       'messages': [{'role': 'user', 'content': prompt,
                                     'images': [base64.b64encode(buf.getvalue()).decode()]}]})
    r = urllib.request.urlopen(urllib.request.Request(
        OLLAMA + '/api/chat', data=body.encode(), headers={'Content-Type': 'application/json'}),
        timeout=180)
    text = json.load(r)['message']['content'].strip()
    text = re.sub(r'^```\w*\n|\n```$', '', text)     # in case it fences the answer anyway
    return text.strip()


def box(x, y, w, h):
    return {'x': round(x, 3), 'y': round(y, 3), 'width': round(w, 3), 'height': round(h, 3)}


# a list item's marker.  The tablet makes a converted line a bullet when it starts with
# * \u2022 \u00b0 \u25e6 \u2192 or -, and a checkbox when it starts with 0 o O \u2713
# \u2610 \u2611 or \u2612, each followed by a space; numbers and letters (1. a)) it keeps
# as text, having no numbered list for handwriting.
LIST_ITEM = re.compile(r'^\s*([-*\u2022\u00b0\u25e6\u2192oO0\u2713\u2610\u2611\u2612]'
                       r'|\d+[.)]|[a-zA-Z][.)])\s')
# the markers the tablet itself makes a list item of, starting a new paragraph for it
TABLET_LIST = re.compile(r'^\s*[-*\u2022\u00b0\u25e6\u2192oO0\u2713\u2610\u2611\u2612]\s')

# markers the model may write that the tablet does not know, and the ones it does
MARKERS = [(re.compile(r'^(\s*)[\u00b7\u2043\u25aa\u25cf]\s'), '\\1\u2022 '),
           (re.compile(r'^(\s*)[\u2013\u2014]\s'), '\\1- '),
           (re.compile(r'^(\s*)\[ \]\s'), '\\1\u2610 '),
           (re.compile(r'^(\s*)\[[xX\u2713]\]\s'), '\\1\u2611 ')]


def known_marker(line):
    for pattern, marker in MARKERS:
        line = pattern.sub(marker, line, count=1)
    return line


def blocks_of(text):
    """The text's paragraphs and list items, each a list of its lines.  A blank line
    starts a new paragraph; a line that starts a list item starts its own block."""
    blocks = []
    for line in map(known_marker, text.split('\n')):
        if not line.strip():
            if blocks and blocks[-1]:
                blocks.append([])
        elif not blocks or LIST_ITEM.match(line):
            blocks.append([line.strip()])
        else:
            blocks[-1].append(line.strip())
    return [b for b in blocks if b] or [['']]


def raw_content(text, strokes, req):
    """MyScript's JIIX for Raw Content: one Text element with the words, and their share
    of the strokes' box in millimetres.

    The tablet builds its text from the words, a line break counting for its reflow-label.
    A break within a paragraph reflows to a space, so a wrapped line joins the one before
    it.  The break before a bullet or checkbox reflows to nothing, the tablet making it a
    list item in a paragraph of its own; before any other new paragraph or numbered item
    it reflows to NEW_PARAGRAPH."""
    mm_x = 25.4 / float(req.get('xDPI') or 25.4)
    mm_y = 25.4 / float(req.get('yDPI') or 25.4)
    xs = [x for s in strokes for x, _ in s]
    ys = [y for s in strokes for _, y in s]
    x0, y0 = min(xs) * mm_x, min(ys) * mm_y
    w, h = (max(xs) - min(xs)) * mm_x, (max(ys) - min(ys)) * mm_y
    blocks = blocks_of(text)
    line_h = h / sum(len(b) for b in blocks)
    words, row = [], 0
    for lines in blocks:
        for i, line in enumerate(lines):
            if row and i:
                words.append({'label': '\n', 'reflow-label': ' '})
            elif row:
                # the tablet starts a bullet or checkbox's paragraph itself; a second
                # break from us left an empty line between the items
                brk = '' if TABLET_LIST.match(line) else NEW_PARAGRAPH
                words.append({'label': '\n', 'reflow-label': brk})
            parts = re.findall(r'\S+|\s+', line)
            width = sum(len(p) for p in parts) or 1
            x = x0
            for part in parts:
                pw = w * len(part) / width
                if part.isspace():
                    words.append({'label': ' '})
                else:
                    words.append({'label': part, 'candidates': [part],
                                  'bounding-box': box(x, y0 + row * line_h, pw, line_h)})
                x += pw
            row += 1
    element = {'type': 'Text', 'id': 'text-1', 'label': '\n'.join(l for b in blocks for l in b),
               'words': words, 'bounding-box': box(x0, y0, w, h)}
    return {'type': 'Raw Content', 'bounding-box': box(x0, y0, w, h), 'elements': [element],
            'version': '3', 'id': 'MainBlock'}


def jiix(text):
    """MyScript's JIIX for a text block: the label, and its words and the spaces and
    line breaks between them, each with the characters it covers."""
    words, pos = [], 0
    for part in re.findall(r'\n|[^\S\n]+|[^\s]+', text):
        label = ' ' if part.isspace() and part != '\n' else part
        word = {'label': label, 'first-char': pos, 'last-char': pos + len(label) - 1}
        if not part.isspace():
            word['candidates'] = [part]
        words.append(word)
        pos += len(label)
    label = ''.join(w['label'] for w in words)
    return {'type': 'Text', 'label': label, 'words': words, 'version': '3', 'id': 'MainBlock'}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def answer(self, code, body, ctype):
        data = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == '/health':
            return self.answer(200, 'ok\n', 'text/plain')
        self.answer(404, 'not here\n', 'text/plain')

    def do_POST(self):
        if not self.path.endswith('/iink/batch'):
            return self.answer(404, 'not here\n', 'text/plain')
        start = time.time()
        try:
            raw = self.rfile.read(int(self.headers.get('Content-Length', 0)))
            req = json.loads(raw)
            strokes = strokes_of(req)
            if not strokes:
                log('no strokes in the request; keys:', ', '.join(req))
                return self.answer(200, json.dumps(jiix('')), JIIX)
            img = draw(strokes)
            if DEBUG_DIR:
                os.makedirs(DEBUG_DIR, exist_ok=True)
                open(os.path.join(DEBUG_DIR, 'last-request.json'), 'wb').write(raw)
                img.save(os.path.join(DEBUG_DIR, 'last-drawing.png'))
            lang = (req.get('configuration') or {}).get('lang', '')
            text = read(img, lang)
            log('%d strokes, %dx%d, %s: %d characters in %.1f s'
                % (len(strokes), img.width, img.height, lang or '-', len(text), time.time() - start))
            if req.get('contentType') == 'Text':
                reply = json.dumps(jiix(text))
            else:
                reply = json.dumps(raw_content(text, strokes, req))
            if DEBUG_DIR:
                open(os.path.join(DEBUG_DIR, 'last-answer.json'), 'w').write(reply)
                log('asked for: %s; content type %s'
                    % (self.headers.get('Accept'), req.get('contentType')))
            self.answer(200, reply, JIIX)
        except Exception as e:  # noqa: BLE001 - the tablet gets an error, the log gets why
            log('failed:', repr(e))
            self.answer(500, json.dumps({'message': str(e)}), 'application/json')


if __name__ == '__main__':
    log('reading handwriting with %s at %s, on port %d' % (MODEL, OLLAMA, PORT))
    ThreadingHTTPServer(('', PORT), Handler).serve_forever()
