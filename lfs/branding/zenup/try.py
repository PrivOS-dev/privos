#!/usr/bin/python3 -I
"""zenup-try: does this version of the browser run, and do PrivOS's settings hold in it? It gets a user, a profile and a home of its own, no network, and no
screen (stage2/97-zenup.sh); /usr/lib/zen is the new version there. The browser is asked with Marionette, its remote control for tests.

exit: 0 yes; 3 it runs, but the settings that keep it quiet are not in force; anything else: it does not run"""
import json
import os
import re
import socket
import subprocess
import sys
import time

ZEN = os.environ.get('PRIVOS_ZEN') or '/usr/lib/zen'                      # (another place: for the tests)
PORT = 2828
ASK = '''const names = arguments[0], P = Services.prefs, out = {};
for (const n of names) {
  const t = P.getPrefType(n);
  out[n] = [P.prefIsLocked(n), t == P.PREF_BOOL ? P.getBoolPref(n) : t == P.PREF_INT ? P.getIntPref(n) : t == P.PREF_STRING ? P.getStringPref(n) : null];
}
return JSON.stringify({prefs: out, version: Services.appinfo.version, policies: Services.policies.status == Ci.nsIEnterprisePolicies.ACTIVE, updates: Services.policies.isAllowed("appUpdate")});'''
PAGE = 'data:text/html,<title>privos</title><p id=x style="width:123px">x</p>'


class Remote:
    def __init__(self, patience):
        end = time.monotonic() + patience
        while True:
            try:
                self.s = socket.create_connection(('127.0.0.1', PORT), timeout=10)
                self.buf, self.n = b'', 0
                self.message()                                            # (it says hello)
                return
            except (OSError, EOFError):
                if time.monotonic() > end:
                    raise
                time.sleep(0.5)

    def message(self):
        while True:
            head, colon, rest = self.buf.partition(b':')
            if colon and len(rest) >= int(head):
                self.buf = rest[int(head):]
                return json.loads(rest[:int(head)])
            more = self.s.recv(65536)
            if not more:
                raise EOFError
            self.buf += more

    def do(self, name, **params):
        self.n += 1
        body = json.dumps([0, self.n, name, params]).encode()
        self.s.settimeout(40)
        self.s.sendall(b'%d:%s' % (len(body), body))
        while True:
            m = self.message()
            if isinstance(m, list) and m[:2] == [1, self.n]:
                if m[2]:
                    raise RuntimeError('%s: %s' % (name, json.dumps(m[2])[:300]))
                return m[3]


def main():
    with open(ZEN + '/privos.cfg', encoding='utf-8') as f:
        want = {n: json.loads(v) for n, v in re.findall(r'^\s*lockPref\("([^"]+)",\s*(.+?)\);', f.read(), re.M)}
    with open(ZEN + '/distribution/policies.json', encoding='utf-8') as f:
        also = {n: p['Value'] for n, p in json.load(f)['policies'].get('Preferences', {}).items() if p.get('Status') == 'locked'}
    home = os.environ['HOME']
    os.makedirs(home + '/profile', mode=0o700, exist_ok=True)
    with open(home + '/profile/user.js', 'w') as f:                       # (Mozilla's question about its terms, if the browser has one, would cover the page)
        f.write('user_pref("termsofuse.bypassNotification", true);\nuser_pref("browser.preonboarding.enabled", false);\n')
    p = subprocess.Popen([ZEN + '/zen', '--headless', '--no-remote', '--profile', home + '/profile', '--marionette', '--remote-allow-system-access', 'about:blank'],
                         stdin=subprocess.DEVNULL, env=os.environ | {'MOZ_REMOTE_ALLOW_SYSTEM_ACCESS': '1', 'MOZ_CRASHREPORTER_DISABLE': '1', 'GTK_A11Y': 'none'})
    try:
        r = Remote(60)
        r.do('WebDriver:NewSession', capabilities={})
        r.do('Marionette:SetContext', value='chrome')
        got = json.loads(r.do('WebDriver:ExecuteScript', script=ASK, args=[sorted(want | also)])['value'])
        r.do('Marionette:SetContext', value='content')
        r.do('WebDriver:Navigate', url=PAGE)
        seen = r.do('WebDriver:ExecuteScript', script='return document.title + " " + document.getElementById("x").getBoundingClientRect().width;', args=[])['value']
    except (OSError, EOFError, RuntimeError, ValueError, KeyError, TypeError) as e:
        sys.exit('zenup-try: it does not run: %r (the program: %s)' % (e, p.poll()))
    finally:
        p.terminate()
        try:
            p.wait(20)
        except subprocess.TimeoutExpired:
            p.kill()
    if seen != 'privos 123':
        sys.exit('zenup-try: it does not show a page: %r' % seen)
    for n in sorted(n for n in also if got['prefs'][n] != [True, also[n]] and n not in want):
        print('zenup-try: note: %s is not locked any more (policies.json)' % n)          # (the list of what a policy may lock is Mozilla's; the rest is ours)
    loose = [n for n in sorted(want) if got['prefs'][n] != [True, want[n]]]
    if loose or not got['policies'] or got['updates']:
        print('zenup-try: Zen %s runs, but: policies %s, updates by itself %s, not in force: %s' % (got['version'], got['policies'], got['updates'], ', '.join(loose) or 'nothing'), file=sys.stderr)
        sys.exit(3)
    print('zenup-try: Zen %s runs, and all %d settings of privos.cfg are in force' % (got['version'], len(want)))


if __name__ == '__main__':
    main()
