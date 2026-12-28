#!/usr/bin/env python3
"""What the running system refuses, and what comes back by itself, in a VM and in a throw-away copy of the image:

  modules   the kernel takes no module without a signature, none with a changed byte, and none at all from a normal user; the drivers that are switched off stay off
  user      what a normal user may write outside of the home folder, which files give more rights when they are started, and that none of the usual ways leads to root
  helpers   every service that runs is killed, one after the other: it comes back by itself, and the desktop does not notice

    python3 -u -I tools/hardentest.py IMAGE OUTDIR [--steps modules,user,helpers]

Prints one line per check; the exit code is 1 when one failed."""
import os, re, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vmdesk import Desk, PW

args = sys.argv[1:]
IMG, OUT = args[0], args[1]
steps = (args[args.index('--steps') + 1] if '--steps' in args else 'modules,user,helpers').split(',')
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
    return d.run(cmd + '; echo', timeout=timeout, show=False)


def user(cmd, timeout=60):
    d.put('/tmp/as-user.sh', cmd + '\n')
    return root('su - user -c "sh /tmp/as-user.sh" 2>&1', timeout=timeout)


MOD = r'''
import ctypes, os, subprocess, sys
libc = ctypes.CDLL(None, use_errno=True)
def load(data):
    fd = os.memfd_create('m'); os.write(fd, data); os.lseek(fd, 0, 0)
    r = libc.syscall(313, fd, b'', 0)                                   # finit_module
    e = ctypes.get_errno(); os.close(fd)
    return 'LOADED' if r == 0 else os.strerror(e)
data = open(sys.argv[1], 'rb').read()
if sys.argv[1].endswith('.zst'): data = subprocess.run(['zstd', '-dcq', sys.argv[1]], capture_output=True).stdout
MARK = b'~Module signature appended~\n'
size = int.from_bytes(data[-len(MARK) - 4:-len(MARK)], 'big')
bare = data[:-len(MARK) - 12 - size]
i = len(bare) // 2
print('signed:', data.endswith(MARK))
print('bare:', load(bare))
print('changed:', load(data[:i] + bytes([data[i] ^ 1]) + data[i + 1:]))
print('whole:', load(data))
'''
# the usual ways to more rights that need no fault in the kernel: each one says what it got
WAYS = r'''
import ctypes, os, subprocess
def way(name, f):
    try: r = f()
    except BaseException as e: r = 'no: ' + type(e).__name__
    print(name + ': ' + str(r), flush=True)
libc = ctypes.CDLL(None, use_errno=True)
def call(*a): return 'YES' if libc.syscall(*a) >= 0 else 'no: ' + os.strerror(ctypes.get_errno())
def write(p, how='a'):
    with open(p, how) as f: f.write('')
    return 'YES'
way('setuid(0)', lambda: (os.setuid(0), 'YES')[1])
way('write /etc/passwd', lambda: write('/etc/passwd'))
way('read /etc/shadow', lambda: (open('/etc/shadow').read(), 'YES')[1])
way('write a system program', lambda: write('/usr/bin/su'))
way('write a unit', lambda: write('/etc/systemd/system/x.service', 'w'))
way('write the firewall', lambda: 'YES' if subprocess.run(['/usr/sbin/nft', 'flush', 'ruleset'], capture_output=True).returncode == 0 else 'no')
way('read the kernel log', lambda: (open('/dev/kmsg').read(1), 'YES')[1])
way('memory of the computer', lambda: (open('/dev/mem', 'rb').read(1), 'YES')[1])
way('kernel addresses', lambda: 'YES' if any(int(l.split()[0], 16) for l in open('/proc/kallsyms')) else 'no: zeros')
way('memory of another program', lambda: (open('/proc/1/mem', 'rb').read(1), 'YES')[1])
way('bpf', lambda: call(321, 5, ctypes.create_string_buffer(128), 128))
way('perf', lambda: call(298, ctypes.create_string_buffer(b'\0\0\0\0\x80\0\0\0' + bytes(120), 128), 0, -1, -1, 0))
way('userfaultfd', lambda: call(323, 0))
way('a new root in its own world writes /etc', lambda: 'YES' if subprocess.run(['unshare', '-Urm', 'sh', '-c', 'echo x > /etc/privos-x'], capture_output=True).returncode == 0 else 'no')
way('mount', lambda: call(165, b'none', b'/mnt', b'tmpfs', 0, 0))
way('the clock', lambda: call(227, 0, ctypes.create_string_buffer(16)))
way('restart by the kernel', lambda: call(169, 0xfee1dead, 672274793, 0x89abcdef, 0))
way('tty injection', lambda: 'YES' if __import__('fcntl').ioctl(0, 0x5412, b'x') == 0 else 'no')
'''

try:
    check('the computer starts', d.boot())
    root('echo "root:%s" | chpasswd' % PW)
    if 'modules' in steps:
        path = root('modinfo -n dummy').strip()
        d.put('/tmp/mod.py', MOD, '755')
        out = root('python3 -I /tmp/mod.py %s 2>&1' % path)
        check('the kernel takes no module without a signature, and none with a changed byte, not even from root', 'signed: True' in out and 'bare: Key was rejected' in out and 'changed: Key was rejected' in out, out)
        check('... the same module, unchanged, is taken (so it was the signature)', 'whole: LOADED' in out, out)
        out = user('python3 -I /tmp/mod.py %s 2>&1' % path)
        check('... a normal user can load none', out.count('Operation not permitted') == 3 and 'LOADED' not in out, out)
        out = root('for m in uvcvideo bluetooth firewire-core thunderbolt; do modprobe $m 2>/dev/null && echo "$m YES"; done; ls /dev/video* /sys/class/bluetooth 2>/dev/null; cat /sys/kernel/security/lockdown; cat /proc/sys/kernel/kexec_load_disabled 2>&1')
        check('the drivers for webcams, Bluetooth, FireWire and Thunderbolt stay off', 'YES' not in out and '/dev/video' not in out and '[integrity]' in out, out)
    if 'user' in steps:
        out = root('find / -xdev \\( -perm -4000 -o -perm -2000 \\) -type f 2>/dev/null | sort | tr "\\n" " "; echo; getcap -r /usr /opt 2>/dev/null')
        check('three programs start with more rights than their user has, and no more', out.split() == ['/usr/bin/passwd', '/usr/bin/su', '/usr/sbin/unix_chkpwd'], out)
        out = root("su - user -c 'find / -xdev -writable -not -type l -not -path \"/home/*\" -not -path \"/proc/*\" 2>/dev/null' | sort | head -20")
        check('outside of the home folder a normal user can write into /tmp and /var/tmp only', set(out.split()) <= {'/tmp', '/var/tmp'}, out)
        d.put('/tmp/ways.py', WAYS, '755')
        out = user('python3 -I /tmp/ways.py 2>&1; id -u')
        ways = re.findall(r'^([^:\n]+): (.*)$', out, re.M)
        print('\n'.join('      %s: %s' % w for w in ways), flush=True)
        check('the usual ways to more rights: %d tried, none works' % len(ways), len(ways) == 18 and not [w for w in ways if w[1].startswith('YES')] and out.split()[-1] == '1000', out)
    if 'helpers' in steps:
        d.start_desktop()
        root("systemctl list-units --type=service --state=running --no-legend --plain | awk '{print $1}' > /tmp/units")
        units = [u for u in root('cat /tmp/units').split() if u.endswith('.service') and not u.startswith(('getty@', 'serial-getty'))]
        before = root('pgrep -x Hyprland; pgrep -x quickshell').split()
        check('the desktop is there, and %d services run' % len(units), len(before) == 2 and len(units) >= 8, (before, units))
        for u in units:
            pid = root('systemctl show -p MainPID --value %s' % u).strip()
            root('systemctl kill -s KILL %s' % u)
            state = ''
            for _ in range(20):
                time.sleep(1)
                state = root('systemctl show -p ActiveState,SubState --value %s | tr "\\n" " "; systemctl show -p MainPID --value %s' % (u, u)).split()
                if state[:2] == ['active', 'running'] and state[2] != pid:
                    break
            check('%s is killed: it comes back by itself' % u, state[:2] == ['active', 'running'] and state[2] != pid, (pid, state))
        after = root('pgrep -x Hyprland; pgrep -x quickshell').split()
        check('the desktop has not noticed anything of that', after == before, (before, after))
        out = root('systemctl --failed --no-legend --plain; echo; su - user -c privos-check 2>&1 | tail -n 40')
        check('nothing is broken afterwards', '.service' not in out.split('\n\n')[0] and 'FAIL' not in out, out)
        d.shot('after')
finally:
    d.close()
print('hardentest: %d checks, %s' % (n, 'all ok' if not bad else '%d FAILED:' % len(bad)))
for b in bad:
    print('  - ' + b)
sys.exit(1 if bad else 0)
