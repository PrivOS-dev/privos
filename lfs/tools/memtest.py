#!/usr/bin/env python3
"""A program eats all the memory (branding/src/privos-memguard.c, stage2/97-memguard.sh): the computer goes on answering, only that program is gone, the desktop,
the console and everything else stay, and the desktop says what happened. In a VM, in a throw-away copy of the image.

    python3 -u -I tools/memtest.py IMAGE OUTDIR [--steps LIST]

  --steps  comma separated: unit (the service and its rights), random (data that cannot be made smaller), zeros, text (data that can), many (twenty programs instead of
           one), slow (a leak), fits (a lot of memory, but there is room: nothing may be ended), tab (one page of the browser)
Prints one line per check; the exit code is 1 when one failed. Pictures end up in OUTDIR."""
import json, os, re, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vmdesk import Desk, PW

args = sys.argv[1:]
IMG, OUT = args[0], args[1]
steps = (args[args.index('--steps') + 1] if '--steps' in args else 'unit,random,zeros,text,many,slow,fits,tab').split(',')
os.makedirs(OUT, exist_ok=True)
d = Desk(IMG, OUT, mem='2560M')
bad, n = [], 0


def check(what, ok, extra=''):
    global n
    n += 1
    print(('ok    ' if ok else 'FAIL  ') + what + ('' if ok else '   [%s]' % str(extra)[:1500]), flush=True)
    if not ok:
        bad.append(what)
    return ok


def root(cmd, timeout=60):
    return d.run(cmd, timeout=timeout, show=False)


# what somebody in front of the computer would feel: every 0.1 s a sign of life, every second a program is started. It writes down the longest breaks
WATCH = r'''
import json, os, subprocess, time
last = began = time.monotonic(); gap = start = wait = 0.0; k = 0; psi = []
full = lambda: int(open('/proc/pressure/memory').read().split('total=')[2]) / 1e6
while True:
    time.sleep(0.1)
    t = time.monotonic(); gap = max(gap, t - last - 0.1); last = t; k += 1
    if k % 10 == 0:
        subprocess.run(['/usr/bin/env', 'true']); u = time.monotonic(); start = max(start, u - t); last = u
        m = dict(l.split(':') for l in open('/proc/meminfo'))
        psi = (psi + [(u, full())])[-4:]                    # how much of three seconds everything has waited for memory
        if len(psi) == 4: wait = max(wait, (psi[3][1] - psi[0][1]) / (psi[3][0] - psi[0][0]))
        with open('/run/watch.new', 'w') as f:
            json.dump({'gap': round(gap, 2), 'start': round(start, 2), 'wait': round(wait, 2), 'avail': int(m['MemAvailable'].split()[0]) // 1024, 'swap': int(m['SwapFree'].split()[0]) // 1024, 'at': round(t - began)}, f)
        os.rename('/run/watch.new', '/run/watch.json')
    if os.path.exists('/run/watch.reset'):
        os.unlink('/run/watch.reset'); gap = start = wait = 0.0; psi = []; last = time.monotonic()
'''
# the programs that eat
HOG = r'''
import os, sys, time
kind, most = sys.argv[1], int(sys.argv[2])                  # MB
piece = 4 << 20
words = b' '.join(b'%x' % (i * 2654435761 % 2**32) for i in range(200000))
l, t = [], time.time()
while len(l) * 4 < most:
    if kind == 'zeros': b = bytearray(piece)
    elif kind == 'text': i = len(l) * 4099 % (len(words) - 9000); b = bytearray((words[i:i + 8192] + b'%08d' % len(l) + bytes(8184)) * (piece // 16384))
    else: b = bytearray(os.urandom(piece))
    l.append(b)
    if kind == 'slow': time.sleep(0.08)
print('has', len(l) * 4, 'MB after', round(time.time() - t, 1), flush=True)
time.sleep(12)
for _ in range(3): s = sum(b[i] for b in l for i in range(0, piece, 4096))     # (every page again, three times: it has to come back every time)
print('well', s, flush=True)
'''
# starts them as the user and says how they ended
RUN = r'''
import json, subprocess, sys, time
kind, most, many = sys.argv[1], sys.argv[2], int(sys.argv[3])
t = time.time()
ps = [subprocess.Popen(['python3', '-I', '/home/user/hog.py', kind, most], stdout=subprocess.PIPE, text=True) for _ in range(many)]
out = [(p.communicate()[0], p.returncode) for p in ps]
json.dump({'out': out, 'took': round(time.time() - t, 1)}, open('/tmp/hogs.json', 'w'))
'''


def pids():
    return root("pgrep -x Hyprland; pgrep -x quickshell; pgrep -x privos-session").split()


def note():
    out = root('stat -c "%U %a" /run/privos/memory.json; cat /run/privos/memory.json')
    m = re.search(r'(\w+) (\d+)\s+(\{.*\})', out, re.S)
    return (m.group(1), m.group(2), json.loads(m.group(3))) if m else ('', '', {})


def eat(kind, most, many=1, wait=150):
    """-> how it ended, what the watcher saw"""
    root('rm -f /tmp/hogs.json; touch /run/watch.reset; sleep 0.5')
    d.user('(setsid python3 -I ~/run.py %s %d %d > /dev/null 2>&1 &) ; echo started' % (kind, most, many), show=False)
    began = time.time()
    while time.time() - began < wait:
        time.sleep(2)
        if 'took' in root('cat /tmp/hogs.json 2>/dev/null', timeout=wait):
            break
    time.sleep(2)
    out = root('cat /tmp/hogs.json; echo; cat /run/watch.json; echo')
    found = re.findall(r'^\{.*\}\s*$', out, re.M)
    r = json.loads(found[0]) if found else {'out': [], 'took': -1}
    w = json.loads(found[1]) if len(found) > 1 else {}
    print('      %s: ended with %s after %s s; longest break %s s, starting a program took at most %s s, everything waited for %s of three seconds' % (kind, [c for _, c in r['out']][:30], r['took'], w.get('gap'), w.get('start'), w.get('wait')), flush=True)
    return r, w


def alive(before, what):
    now = pids()
    check(what + ': the desktop is the same as before, and so is this console', now == before and len(now) == 3 and root('echo $((6*7))').strip().endswith('42'), (before, now))


try:
    check('the computer starts', d.boot())
    root('echo "root:%s" | chpasswd' % PW)
    if 'unit' in steps:
        out = root("systemctl is-active privos-memguard; systemctl show -p OOMPolicy --value getty@tty1 serial-getty@ttyS0 sshd@x | tr '\\n' ' '; p=$(systemctl show -p MainPID --value privos-memguard); "
                   "echo; grep -E '^(CapEff|NoNewPrivs|Seccomp):' /proc/$p/status | tr -s '\\t\\n' '  '; cat /proc/$p/oom_score_adj; grep VmRSS /proc/$p/status; ls /proc/$p/ns >/dev/null; ss -xlp | grep -c \"pid=$p,\"")
        check('the service runs, and a program that is ended takes nothing along: the desktop, the console, a login over the network', out.startswith('active') and out.count('continue') == 3, out)
        check('... it has the rights for just this, and is never chosen itself', 'CapEff: 0000000001004021' in out and 'NoNewPrivs: 1' in out and 'Seccomp: 2' in out and '-1000' in out, out)
        out = root('/usr/lib/privos/privos-memguard --look')
        check('... asked what it sees: there is room', 'time to end something: no' in out, out)
        a = root("p=$(systemctl show -p MainPID --value privos-memguard); awk '{print $14+$15}' /proc/$p/stat; grep ctxt /proc/$p/status | tr -s '\\t\\n' '  '; sleep 10; awk '{print $14+$15}' /proc/$p/stat; grep ctxt /proc/$p/status | tr -s '\\t\\n' '  '; echo")
        c = [int(x) for x in re.findall(r'voluntary_ctxt_switches: (\d+) nonvol', a)]
        check('... with room enough it sleeps: it does not wake up once in ten seconds', len(c) == 2 and c[1] - c[0] <= 2, a)
    d.put('/home/user/hog.py', HOG)
    d.put('/home/user/run.py', RUN)
    d.put('/root/watch.py', WATCH)
    d.start_desktop()
    before = pids()
    check('the desktop is there', len(before) == 3, before)
    root('systemd-run --unit=watch -p OOMScoreAdjust=-900 python3 -I /root/watch.py; sleep 3')
    print('      ' + root('cat /run/watch.json; echo'), flush=True)
    for kind, name in (('random', 'data that cannot be made smaller'), ('zeros', 'empty pages'), ('text', 'data that can be made smaller'), ('slow', 'a leak')):
        if kind not in steps:
            continue
        r, w = eat(kind, 30000)
        check('%s, without end: this program is ended' % name, [c for _, c in r['out']] in ([-15], [-9]), r)
        check('... the computer has answered all the time (longest break %s s, a program started within %s s)' % (w.get('gap'), w.get('start')), w.get('start', 99) < 4 and w.get('gap', 99) < 3, w)
        alive(before, '... ' + name)
        who, mode, o = note()
        check('... it is written down for its user only, and for a minute', (who, mode) == ('user', '400') and o.get('name', '').startswith('python3') and not o['tab'] and o['mb'] > 800, (who, mode, o))
        if kind == 'random':
            d.shot('notice')
            time.sleep(62)
            who, mode, o = note()
            check('... then the notice is gone', (who, o) == ('root', {}), (who, mode, o))
    out = root('journalctl -b -k --no-pager -o cat | grep -i "out of memory" | cut -c1-200; echo')
    check('the kernel had to end nothing itself', not out.strip(), out)
    if 'many' in steps:
        r, w = eat('random', 400, many=20)
        ended = [c for _, c in r['out']]
        check('twenty programs that together need three times the memory: some are ended, the others go on (%d of 20 are well)' % ended.count(0), len(ended) == 20 and set(ended) <= {0, -15, -9} and 1 <= ended.count(0) < 20, r)
        check('... the computer has answered all the time (longest break %s s, a program started within %s s)' % (w.get('gap'), w.get('start')), w.get('start', 99) < 5 and w.get('gap', 99) < 4, w)
        alive(before, '... twenty programs')
    if 'fits' in steps:
        total = int(re.search(r'MemTotal: +(\d+)', root('cat /proc/meminfo')).group(1)) // 1024
        r, w = eat('text', int(total * 0.95))
        check('a program that needs as much as there is, and it can be made smaller: it is left alone and gets it all back', r['out'] and r['out'][0][1] == 0 and 'well' in r['out'][0][0], (r, w))
        alive(before, '... a big program')
    if 'tab' in steps:
        time.sleep(60)                                      # (the notice of the one before is gone then)
        d.put('/home/user/eat.html', '<!DOCTYPE html><meta charset=utf-8><title>eats</title><body style="background:#204060"><script>let l=[];function f(){for(let k=0;k<4;k++){const a=new Uint32Array(1<<21);'
              'let x=l.length*7919+k+1;for(let i=0;i<a.length;i++){x^=x<<13;x^=x>>>17;x^=x<<5;a[i]=x}l.push(a)}document.title="eats "+l.length*8;setTimeout(f,5)}setTimeout(f,20000)</script>')
        root('chown user:user /home/user/eat.html; touch /run/watch.reset')
        d.user('(setsid zen file:///home/user/eat.html > /dev/null 2>&1 &); echo started', show=False)
        time.sleep(18)
        zen = root("pgrep -o -x 'zen|zen-bin'").strip()
        o, began = {}, time.time()
        while time.time() - began < 150 and not o.get('name'):
            time.sleep(2)
            who, mode, o = note()
        w = json.loads(re.search(r'\{.*\}', root('cat /run/watch.json')).group(0))
        print('      the browser: %s; %s' % (o, w), flush=True)
        time.sleep(3)
        d.shot('tab')
        check('a page of the browser eats the memory: the page is closed, not the browser', o.get('tab') is True and o.get('name', '').startswith('zen') and zen.isdigit() and root("pgrep -o -x 'zen|zen-bin'").strip() == zen, (o, zen))
        alive(before, '... a page')
        root("pkill -x 'zen|zen-bin'")
    out = root('journalctl -b -u privos-memguard --no-pager -o cat | cut -c1-240')
    print(out, flush=True)
    check('its own words are in the log, and it never had to be started again', root('systemctl show -p NRestarts --value privos-memguard').strip() == '0', out)
finally:
    d.close()
print('memtest: %d checks, %s' % (n, 'all ok' if not bad else '%d FAILED:' % len(bad)))
for b in bad:
    print('  - ' + b)
sys.exit(1 if bad else 0)
