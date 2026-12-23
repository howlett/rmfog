"""Read the handwriting on a PDF's pages with a vision model and lay it over them as
invisible text, with Debian's tools and Python's standard library only.

    ghostscript   renders each page to read, typed text left out (-dFILTERTEXT), so the
                  model reads what was written by hand and nothing twice
    the model     (Ollama) gives each line of writing with its box
    text_layer()  writes a PDF of invisible text, a page for each page, the words where the
                  model saw them, in tesseract's blank font (pdf.ttf: one glyph, half an em
                  wide, which each word is stretched to its box)
    qpdf          lays that over the original pages

Settings from the environment: OLLAMA_URL, OLLAMA_MODEL, VLM_LONGEST_SIDE (the page image's
longest side in pixels, 1400: handwriting reads well at that, and the model is faster than at
paper sizes), VLM_CACHE_DIR (each page's lines, kept by its image: a page read before is not
read again), VLM_FONT (the blank font).
"""
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zlib
from pathlib import Path

OLLAMA = os.environ.get('OLLAMA_URL', 'http://host.docker.internal:11434').rstrip('/')
MODEL = os.environ.get('OLLAMA_MODEL', 'qwen3-vl:8b-instruct')
LONGEST_SIDE = int(os.environ.get('VLM_LONGEST_SIDE', '1400'))
CACHE_DIR = os.environ.get('VLM_CACHE_DIR', '')
FONT = os.environ.get('VLM_FONT', '/usr/share/tesseract-ocr/5/tessdata/pdf.ttf')

PROMPT = (
    'Transcribe every line of text in this image, printed or handwritten, in reading order. '
    'Reply with JSON only, of the form {"lines": [{"bbox_2d": [x1, y1, x2, y2], "text": "..."}]}. '
    'bbox_2d is the box around that one line, coordinates from 0 to 1000 relative to the image '
    'width and height.  Copy the text exactly; do not translate, summarise or add anything.  '
    'If there is no text, reply {"lines": []}.'
)


def say(*words):
    print('  [read]', *words, file=sys.stderr, flush=True)


# --- the pages ---------------------------------------------------------------------------

def page_boxes(pdf):
    """Each page's MediaBox (x0, y0, x1, y1) in points, and its rotation."""
    r = subprocess.run(['pdfinfo', '-f', '1', '-l', '100000', '-box', str(pdf)],
                       capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError('pdfinfo: ' + r.stderr.strip())
    boxes, turns = {}, {}
    for line in r.stdout.splitlines():
        m = re.match(r'Page\s+(\d+)\s+MediaBox:\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)', line)
        if m:
            boxes[int(m.group(1))] = tuple(float(v) for v in m.groups()[1:])
        m = re.match(r'Page\s+(\d+)\s+rot:\s+(-?\d+)', line)
        if m:
            turns[int(m.group(1))] = int(m.group(2)) % 360
    return [(boxes[n], turns.get(n, 0)) for n in sorted(boxes)]


def render(pdf, page, box):
    """The page as a PNG, its longest side LONGEST_SIDE pixels, typed text left out."""
    width, height = box[2] - box[0], box[3] - box[1]
    dpi = LONGEST_SIDE * 72.0 / max(width, height)
    r = subprocess.run(['gs', '-q', '-dSAFER', '-dBATCH', '-dNOPAUSE', '-sDEVICE=png16m',
                        '-r%.3f' % dpi, '-dTextAlphaBits=4', '-dGraphicsAlphaBits=4', '-dFILTERTEXT',
                        '-dFirstPage=%d' % page, '-dLastPage=%d' % page, '-sOutputFile=-', str(pdf)],
                       capture_output=True, timeout=300)
    if r.returncode != 0 or not r.stdout.startswith(b'\x89PNG'):
        raise RuntimeError('ghostscript on page %d: %s' % (page, r.stderr.decode(errors='replace').strip()[:200]))
    return r.stdout


# --- the model ---------------------------------------------------------------------------

class ModelUnavailable(Exception):
    """The model could not be asked: Ollama is down or unreachable, has not got the model,
    or failed itself.  Not the document's fault: it is read on a later pass."""


DOWN_FOR = 60           # seconds that asks fail at once after the model could not be asked,
_down_until = 0.0       # instead of each document waiting on it in turn


def ask(png):
    global _down_until
    if time.time() < _down_until:
        raise ModelUnavailable('%s could not be asked a moment ago' % OLLAMA)
    body = {
        'model': MODEL, 'prompt': PROMPT, 'stream': False, 'think': False, 'format': 'json',
        'images': [base64.b64encode(png).decode()],
        # a light repeat penalty: a page that sends the model into a loop of the same line
        # otherwise runs to num_predict (minutes) and yields nothing
        'options': {'temperature': 0, 'num_predict': 8192, 'repeat_penalty': 1.05, 'repeat_last_n': 128},
    }
    request = urllib.request.Request(OLLAMA + '/api/generate', data=json.dumps(body).encode(),
                                     headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(request, timeout=1800) as r:
            return json.load(r).get('response', '')
    except urllib.error.HTTPError as e:
        # 404: no such model; 5xx: Ollama's own trouble.  Others are about this request.
        if e.code != 404 and e.code < 500:
            raise
        _down_until = time.time() + DOWN_FOR
        raise ModelUnavailable('%s answered %d: %s' % (OLLAMA, e.code, e.read()[:200].decode(errors='replace')))
    except OSError as e:
        # refused, unreachable, or no answer in time (URLError and timeouts are OSErrors)
        _down_until = time.time() + DOWN_FOR
        raise ModelUnavailable('%s: %s' % (OLLAMA, getattr(e, 'reason', e)))


_LINE_OBJECT = re.compile(
    r'\{\s*"bbox_2d"\s*:\s*\[([^\]]*)\]\s*,\s*"text"\s*:\s*("(?:[^"\\]|\\.)*")\s*\}')


def parse_lines(reply):
    """The model's lines, tolerating a code fence, a bare list, or an answer cut off at the
    output cap: then every complete line in it is still used."""
    text = re.sub(r'^```(?:json)?\s*|\s*```$', '', reply.strip())
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    if isinstance(data, dict):
        data = data.get('lines', [])
    if isinstance(data, list):
        return [d for d in data if isinstance(d, dict)]
    items = []
    for m in _LINE_OBJECT.finditer(text):
        try:
            items.append({'bbox_2d': [float(v) for v in m.group(1).split(',')], 'text': json.loads(m.group(2))})
        except ValueError:
            continue
    return items


def png_size(png):
    return int.from_bytes(png[16:20], 'big'), int.from_bytes(png[20:24], 'big')


def lines_of(png):
    """The lines the model sees on a page image: (x1, y1, x2, y2, text), the box in fractions
    of the image, top left first."""
    width, height = png_size(png)
    lines = []
    for item in parse_lines(ask(png)):
        box, text = item.get('bbox_2d') or item.get('bbox'), str(item.get('text', '')).strip()
        if not text or not isinstance(box, list) or len(box) != 4:
            continue
        try:
            x1, y1, x2, y2 = (float(v) for v in box)
        except (TypeError, ValueError):
            continue
        if max(x1, y1, x2, y2) <= 1000:         # 0-1000 of the image: Qwen-VL's convention
            x1, y1, x2, y2 = x1 / 1000, y1 / 1000, x2 / 1000, y2 / 1000
        else:                                   # pixels of the image it was shown
            x1, y1, x2, y2 = x1 / width, y1 / height, x2 / width, y2 / height
        x1, x2 = sorted((min(max(x1, 0.0), 1.0), min(max(x2, 0.0), 1.0)))
        y1, y2 = sorted((min(max(y1, 0.0), 1.0), min(max(y2, 0.0), 1.0)))
        if x2 - x1 > 0.002 and y2 - y1 > 0.002:
            lines.append((x1, y1, x2, y2, text))
    return lines


def read_page(png):
    """lines_of(), or what it gave for the same image, model and prompt before."""
    if not CACHE_DIR:
        return lines_of(png)
    key = hashlib.sha256((MODEL + PROMPT).encode() + png).hexdigest()[:32]
    kept = Path(CACHE_DIR) / (key + '.json')
    if kept.exists():
        return [tuple(line) for line in json.loads(kept.read_text(encoding='utf-8'))]
    lines = lines_of(png)
    kept.parent.mkdir(parents=True, exist_ok=True)
    kept.write_text(json.dumps(lines), encoding='utf-8')
    return lines


# --- the text layer ----------------------------------------------------------------------

TO_UNICODE = b"""/CIDInit /ProcSet findresource begin
12 dict begin
begincmap
/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def
/CMapName /Adobe-Identity-UCS def
/CMapType 2 def
1 begincodespacerange
<0000> <FFFF>
endcodespacerange
1 beginbfrange
<0000> <FFFF> <0000>
endbfrange
endcmap
CMapName currentdict /CMap defineresource pop
end
end
"""


def words_of(line, box):
    """A line's words with their share of its box by length, in points: (x, baseline,
    width, height, word); each word but the last keeps its space, so copied text has them."""
    x1, y1, x2, y2, text = line
    px0, py0, px1, py1 = box
    width, height = px1 - px0, py1 - py0
    left, right = px0 + x1 * width, px0 + x2 * width
    base, size = py0 + (1 - y2) * height, (y2 - y1) * height
    words = text.split()
    total = sum(len(w) for w in words) + len(words) - 1
    out, pos = [], 0
    for i, word in enumerate(words):
        word = word + (' ' if i < len(words) - 1 else '')
        x = left + (right - left) * pos / total
        pos += len(word)
        out.append((x, base, (right - left) * len(word) / total, size, word))
    return out


def page_text(lines, box):
    """A page's content: each word in invisible text (render mode 3), stretched (Tz) to the
    width the model gave it.  The blank glyph is half an em wide."""
    ops = []
    for line in lines:
        for x, base, width, size, word in words_of(line, box):
            code = ''.join('%04X' % ord(c) for c in word if ord(c) < 0x10000)
            if not code or size <= 0:
                continue
            stretch = min(max(100.0 * width / (len(code) // 4 * 0.5 * size), 1.0), 10000.0)
            ops.append('BT 3 Tr /F1 %.2f Tf %.2f Tz 1 0 0 1 %.2f %.2f Tm <%s> Tj ET' % (size, stretch, x, base, code))
    return '\n'.join(ops).encode()


def text_layer(boxes, page_lines):
    """A PDF with a page for each of boxes ((x0, y0, x1, y1), as the original's), holding the
    invisible text of page_lines (page number -> lines), nothing on the others."""
    font = Path(FONT).read_bytes()
    objects = []

    def add(body):
        objects.append(body)
        return len(objects)

    def stream(data, extra=''):
        packed = zlib.compress(data)
        return ('<< /Length %d /Filter /FlateDecode%s >>\nstream\n' % (len(packed), extra)).encode() + packed + b'\nendstream'

    catalog = add(None)
    pages = add(None)
    font_file = add(stream(font, ' /Length1 %d' % len(font)))
    gid_map = add(stream(b'\x00\x01' * 65536))     # every character to the blank glyph
    to_unicode = add(stream(TO_UNICODE))
    descriptor = add(('<< /Type /FontDescriptor /FontName /GlyphLessFont /Flags 5 /FontBBox [0 0 500 1000] '
                      '/ItalicAngle 0 /Ascent 1000 /Descent 0 /CapHeight 1000 /StemV 80 /FontFile2 %d 0 R >>' % font_file).encode())
    cid_font = add(('<< /Type /Font /Subtype /CIDFontType2 /BaseFont /GlyphLessFont '
                    '/CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> '
                    '/FontDescriptor %d 0 R /DW 500 /CIDToGIDMap %d 0 R >>' % (descriptor, gid_map)).encode())
    type0 = add(('<< /Type /Font /Subtype /Type0 /BaseFont /GlyphLessFont /Encoding /Identity-H '
                 '/DescendantFonts [%d 0 R] /ToUnicode %d 0 R >>' % (cid_font, to_unicode)).encode())
    kids = []
    for number, (box, _) in enumerate(boxes, 1):
        content = add(stream(page_text(page_lines.get(number, []), box)))
        kids.append(add(('<< /Type /Page /Parent %d 0 R /MediaBox [%.3f %.3f %.3f %.3f] '
                         '/Resources << /Font << /F1 %d 0 R >> >> /Contents %d 0 R >>'
                         % ((pages,) + tuple(box) + (type0, content))).encode()))
    objects[catalog - 1] = ('<< /Type /Catalog /Pages %d 0 R >>' % pages).encode()
    objects[pages - 1] = ('<< /Type /Pages /Kids [%s] /Count %d >>'
                          % (' '.join('%d 0 R' % k for k in kids), len(kids))).encode()

    out = bytearray(b'%PDF-1.5\n%\xe2\xe3\xcf\xd3\n')
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b'%d 0 obj\n' % number + body + b'\nendobj\n'
    xref = len(out)
    out += b'xref\n0 %d\n0000000000 65535 f \n' % (len(objects) + 1)
    out += b''.join(b'%010d 00000 n \n' % o for o in offsets)
    out += b'trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n' % (len(objects) + 1, catalog, xref)
    return bytes(out)


# --- the whole ---------------------------------------------------------------------------

def read_pdf(src, out, pages=None, on_page=None):
    """Read src's pages (numbers from 1; None for all) and write src with their writing laid
    over as text to out.  on_page(number, text) is told each page's writing as it is read.
    A page turned in its PDF (rare in what rmrender makes) is left unread."""
    boxes = page_boxes(src)
    wanted = range(1, len(boxes) + 1) if pages is None else [p for p in pages if 1 <= p <= len(boxes)]
    page_lines = {}
    for number in wanted:
        box, turn = boxes[number - 1]
        if turn:
            say('page %d is turned %d degrees: left unread' % (number, turn))
            continue
        lines = read_page(render(src, number, box))
        page_lines[number] = lines
        say('page %d: %d lines' % (number, len(lines)))
        if on_page:
            on_page(number, '\n'.join(line[4] for line in lines))
    layer = Path(str(out) + '.layer.pdf')
    layer.write_bytes(text_layer(boxes, page_lines))
    try:
        r = subprocess.run(['qpdf', '--warning-exit-0', str(src), '--overlay', str(layer), '--', str(out)],
                           capture_output=True, text=True, timeout=600)
        if r.returncode != 0:
            raise RuntimeError('qpdf: ' + r.stderr.strip()[:300])
    finally:
        layer.unlink(missing_ok=True)
    return page_lines
