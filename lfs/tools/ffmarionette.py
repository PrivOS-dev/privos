#!/usr/bin/env python3
"""A tiny Marionette client (standard library only) for tools/browsertest.py. The test copies it into the VM and runs it there:
it connects to a browser (Zen, Gecko) that was started with --marionette, runs the steps of a plan one after the other (in ONE session) and prints
what each script returned.

    python3 -I ffmarionette.py PORT PLAN.json

PLAN.json is a list of steps: {"context": "chrome" | "content", "navigate": "URL" (optional), "wait": SECONDS (optional, after navigating),
"script": "JAVASCRIPT"}. A script runs like Selenium's "execute async script": the last argument is a callback, `done(...)`; give it a
string (JSON.stringify of what you want to know). In the chrome context a script can use Services, ChromeUtils, Ci and (after importing
it) Troubleshoot: the browser must have been started with --remote-allow-system-access. The output is ONE line,
`MARIONETTE-JSON:[...]`, a list with one entry per step (the string the script returned, or "ERROR ..." for a step that failed).
Only for tests: Marionette is a remote control that gives whoever can reach the port full control of the browser."""
import json, socket, sys, time


def main():
    port = int(sys.argv[1])
    with open(sys.argv[2]) as f:
        plan = json.load(f)
    s = socket.create_connection(('127.0.0.1', port), timeout=60)
    buf = b''
    mid = 0

    def read_msg():
        nonlocal buf
        while True:
            i = buf.find(b':')
            if i > 0 and buf[:i].isdigit():
                n = int(buf[:i])
                if len(buf) >= i + 1 + n:
                    msg, buf = buf[i + 1:i + 1 + n], buf[i + 1 + n:]
                    return json.loads(msg)
            d = s.recv(65536)
            if not d:
                raise EOFError('marionette closed the connection')
            buf += d

    def cmd(name, params=None, timeout=120):
        nonlocal mid
        mid += 1
        body = json.dumps([0, mid, name, params or {}]).encode()
        s.sendall(str(len(body)).encode() + b':' + body)
        s.settimeout(timeout)
        while True:
            m = read_msg()
            if isinstance(m, list) and m[0] == 1 and m[1] == mid:
                if m[2]:
                    raise RuntimeError('%s: %s' % (name, json.dumps(m[2])[:500]))
                return m[3]

    read_msg()                                    # the hello of the server
    cmd('WebDriver:NewSession', {'capabilities': {}})
    out = []
    for step in plan:
        try:
            cmd('Marionette:SetContext', {'value': step.get('context', 'chrome')})
            if step.get('navigate'):
                cmd('Marionette:SetContext', {'value': 'content'})
                cmd('WebDriver:Navigate', {'url': step['navigate']})
                time.sleep(step.get('wait', 2))
                cmd('Marionette:SetContext', {'value': step.get('context', 'chrome')})
            res = cmd('WebDriver:ExecuteAsyncScript', {'script': step['script'], 'args': []}, timeout=step.get('timeout', 120))
            out.append(res['value'] if isinstance(res, dict) and 'value' in res else json.dumps(res))
        except Exception as e:
            out.append('ERROR %s: %s' % (type(e).__name__, e))
    print('MARIONETTE-JSON:' + json.dumps(out))


if __name__ == '__main__':
    try:
        main()
    except Exception as e:
        print('MARIONETTE-ERROR %s: %s' % (type(e).__name__, e))
        sys.exit(1)
