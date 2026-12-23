import time
from common import *

b = browser()
for name in ['admin', 'integrations', 'screenshare']:
    go(b, '/' + name)
    time.sleep(1.5)
    print('==', name)
    print(text(b)[:600])
    b.shot(SHOTS + 'smoke-' + name + '.png')
print('logs:', b.logs)
