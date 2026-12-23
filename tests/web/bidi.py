"""Drive a headless Firefox over WebDriver BiDi, with the standard library only:
commands, script evaluation, screenshots, console errors."""
import atexit
import base64
import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '../../services/fetch'))
from websocket import WebSocket  # noqa: E402 - the fetch service's, the one copy


def plain(value):
    """A value from the page as Python has it: BiDi sends each one wrapped with its type,
    lists and objects as lists of wrapped values."""
    kind = value.get('type')
    if kind in ('array', 'set'):
        return [plain(v) for v in value.get('value', [])]
    if kind in ('object', 'map'):
        return {(k if isinstance(k, str) else plain(k)): plain(v) for k, v in value.get('value', [])}
    if kind in ('null', 'undefined'):
        return None
    return value.get('value')


class Browser:
    def __init__(self, port):
        self.ws = WebSocket('127.0.0.1', port, '/session')
        self.seq = 0
        self.logs = []
        self.cmd('session.new', {'capabilities': {}})
        self.cmd('session.subscribe', {'events': ['log.entryAdded']})
        self.ctx = self.cmd('browsingContext.getTree', {})['contexts'][0]['context']
        atexit.register(self.end)

    def end(self):
        # Firefox allows one session at a time; end it, or the next run is refused
        try:
            self.cmd('session.end', {})
        except Exception:
            pass

    def cmd(self, method, params):
        self.seq += 1
        my = self.seq
        self.ws.send(json.dumps({'id': my, 'method': method, 'params': params}))
        while True:
            m = json.loads(self.ws.recv())
            if m.get('method') == 'log.entryAdded':
                p = m['params']
                if p.get('level') in ('error', 'warn'):
                    self.logs.append('%s: %s' % (p.get('level'), p.get('text')))
                continue
            if m.get('id') == my:
                if m.get('type') == 'error':
                    raise RuntimeError('%s: %s' % (m.get('error'), m.get('message')))
                return m.get('result')

    def size(self, width, height):
        self.cmd('browsingContext.setViewport', {'context': self.ctx, 'viewport': {'width': width, 'height': height}})

    def go(self, url):
        self.cmd('browsingContext.navigate', {'context': self.ctx, 'url': url, 'wait': 'complete'})

    def js(self, expression):
        r = self.cmd('script.evaluate', {'expression': expression, 'target': {'context': self.ctx},
                                         'awaitPromise': True, 'resultOwnership': 'none'})
        if r.get('type') == 'exception':
            raise RuntimeError(r['exceptionDetails'].get('text'))
        return plain(r['result'])

    def wait_for(self, expression, timeout=10):
        end = time.time() + timeout
        while time.time() < end:
            if self.js(expression):
                return True
            time.sleep(0.2)
        raise TimeoutError(expression)

    def shot(self, path):
        r = self.cmd('browsingContext.captureScreenshot', {'context': self.ctx})
        with open(path, 'wb') as f:
            f.write(base64.b64decode(r['data']))
