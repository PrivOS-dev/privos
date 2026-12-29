#!/usr/bin/env python3
"""What the running system refuses, and what comes back by itself, in a VM and in a throw-away copy of the image:

  modules   the kernel takes no module without a signature, none with a changed byte, and none at all from a normal user; the drivers that are switched off stay off
  user      what a normal user may write outside of the home folder, which files give more rights when they are started, and that none of the usual ways leads to root
  keys      no program of the desktop can listen to what is typed elsewhere: not at the device files of the keyboard and the mouse (an app with "all devices" would find them),
            and not at the text console that the desktop was started from (its keyboard could be switched on again; /dev/tty is in every sandbox). A game controller works
  helpers   every service that runs is killed, one after the other: it comes back by itself, and the desktop does not notice

    python3 -u -I tools/hardentest.py IMAGE OUTDIR [--steps modules,user,keys,helpers]

Prints one line per check; the exit code is 1 when one failed."""
import os, re, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vmdesk import Desk, PW

args = sys.argv[1:]
IMG, OUT = args[0], args[1]
steps = (args[args.index('--steps') + 1] if '--steps' in args else 'modules,user,keys,helpers').split(',')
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
# A program that belongs to the session of a text console may switch the keyboard of this console on again, and then it reads there what is typed anywhere
TTY = r'''
import fcntl, glob, os, select, signal, sys, time, tty
out = open(sys.argv[1], 'w')
def say(*a): print(*a, file=out, flush=True)
signal.signal(signal.SIGTTOU, signal.SIG_IGN)
got, why = [], []
def attempt(p):
    try: fd = os.open(p, os.O_RDWR | os.O_NONBLOCK)
    except OSError as e:
        if e.errno != 13: why.append('%s: %s' % (p, e.strerror))
        return
    try: os.tcsetpgrp(fd, os.getpgrp())
    except OSError: pass
    try:
        fcntl.ioctl(fd, 0x4B45, 3); tty.setraw(fd)
        got.append((p, fd))
    except OSError as e: why.append('%s: opened, but the keyboard: %s' % (p, e.strerror))
try: os.setpgid(0, 0)
except OSError: pass
attempt('/dev/tty')
if not got:                                                              # the consoles by name, as somebody who has none yet and would like to have one
    if os.fork(): os._exit(0)
    os.setsid()
    for p in sorted(glob.glob('/dev/tty[0-9]*') + ['/dev/console']): attempt(p)
say('READY', 'no console;' if not got else [p for p, _ in got], ', '.join(why))
end, heard = time.time() + 8, b''
while got and time.time() < end:
    for fd in select.select([fd for _, fd in got], [], [], .5)[0]: heard += os.read(fd, 100)
if got: say('HEARD', heard)
for _, fd in got: fcntl.ioctl(fd, 0x4B45, 4)
'''
# seatd hands out the devices to one program at a time: this one asks for a seat and then for the first keyboard (protocol of libseat: opcode, size, data)
SEAT = r'''python3 -I -c "
import socket, struct
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); s.settimeout(3)
try:
    s.connect('/run/seatd.sock'); s.send(struct.pack('<HH', 1, 0)); a = s.recv(4096)
    p = b'/dev/input/event0' + bytes(1); s.send(struct.pack('<HHH', 3, 2 + len(p), len(p)) + p)
    b, fds, *_ = socket.recv_fds(s, 4096, 4)
    print('YES' if fds else 'no')
except OSError as e: print('no')
"'''
# two devices that are made up: a game controller, and a keyboard that says it is a controller as well (a real one may do so). Both press a button of theirs twice a second.
MAKE = r'''
import fcntl, os, struct, time
def device(name, keys, axes):
    fd = os.open('/dev/uinput', os.O_WRONLY | os.O_NONBLOCK)
    fcntl.ioctl(fd, 0x40045564, 1)
    for k in keys: fcntl.ioctl(fd, 0x40045565, k)
    fcntl.ioctl(fd, 0x40045564, 3)
    for a in axes:
        fcntl.ioctl(fd, 0x40045567, a)
        fcntl.ioctl(fd, 0x401c5504, struct.pack('<HHiiiiii', a, 0, 0, -32768, 32767, 16, 128, 0))
    fcntl.ioctl(fd, 0x405c5503, struct.pack('<HHHH80sI', 3, 0x1234, 0x5678, 1, name, 0))
    fcntl.ioctl(fd, 0x5501)
    return fd
BUTTONS = list(range(0x130, 0x13f))
made = [(device(b'Test Controller', BUTTONS, range(6)), 0x130), (device(b'Test Keyboard with a stick', BUTTONS + list(range(1, 84)), range(6)), 0x131)]
for i in range(240):
    for fd, k in made:
        os.write(fd, struct.pack('<qqHHi', 0, 0, 1, k, 1 - i % 2) + struct.pack('<qqHHi', 0, 0, 0, 0, 0))
    time.sleep(.25)
'''
LISTEN = r'''
import glob, os, select, struct, sys, time
opened, no = {}, 0
for p in sorted(glob.glob('/dev/input/*')):
    if os.path.isdir(p): continue
    n = os.path.basename(p)
    try: name = open('/sys/class/input/%s/device/name' % n).read().strip()
    except OSError: name = n
    try: opened[os.open(p, os.O_RDONLY | os.O_NONBLOCK)] = (n, name)
    except OSError: no += 1
print('CLOSED', no)
for n, name in opened.values(): print('OPEN %s %s' % (n, name))
print('READY', flush=True)
heard, end = set(), time.time() + 8
while time.time() < end and opened:
    for fd in select.select(list(opened), [], [], .5)[0]:
        data = os.read(fd, 24 * 64)
        if opened[fd][0].startswith('event'):
            for i in range(0, len(data) - 23, 24):
                t, code, value = struct.unpack('<HHi', data[i + 16:i + 24])
                if t == 1 and value == 1: heard.add((opened[fd][1], code))
for name, code in sorted(heard): print('KEY %d %s' % (code, name))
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
    if 'keys' in steps or 'helpers' in steps:
        d.start_desktop(login=True)
    if 'keys' in steps:
        d.put('/tmp/make.py', MAKE, '755')
        d.put('/tmp/listen.py', LISTEN, '755')
        root('modprobe uinput; modprobe joydev; (setsid python3 -I /tmp/make.py > /tmp/make.log 2>&1 < /dev/null &); sleep 2; udevadm settle')
        root('rm -f /tmp/heard; (setsid su - user -c "python3 -I /tmp/listen.py" > /tmp/heard 2>&1 < /dev/null &); for i in $(seq 20); do grep -q READY /tmp/heard && break; sleep .3; done')
        for k in 'q w e r'.split():
            d.vm.key(k)
            time.sleep(.3)
        out = root('sleep 9; cat /tmp/heard /tmp/make.log; ls -l /dev/input')
        said = lambda w: re.findall(r'^%s (.*?)\s*$' % w, out, re.M)
        print('      ' + out.replace('\n', '\n      '), flush=True)
        check('a program of the desktop cannot open the keyboard or the mouse, and hears none of the keys that are pressed', 'READY' in out and int(''.join(said('CLOSED')) or 0) >= 4
              and [x for x in said('OPEN') if not x.endswith(' Test Controller')] == [] and [x for x in said('KEY') if not x.endswith(' Test Controller')] == [], out)
        check('... a game controller works', '304 Test Controller' in said('KEY') and [x for x in said('OPEN') if x.startswith('js') and x.endswith(' Test Controller')], out)
        # the console: a program that Hyprland starts (a key binding), and one that the session bus starts (as it starts the portal, which starts parts of an app)
        d.put('/tmp/tty.py', TTY, '755')
        d.user('mkdir -p ~/.local/share/dbus-1/services; printf "[D-BUS Service]\\nName=org.privos.Listen\\nExec=/usr/bin/python3 -I /tmp/tty.py /tmp/by-bus\\n" > ~/.local/share/dbus-1/services/org.privos.Listen.service; '
               'busctl --user call org.freedesktop.DBus /org/freedesktop/DBus org.freedesktop.DBus ReloadConfig', show=False)
        for who, how in (('hyprland', "hyprctl dispatch 'hl.dsp.exec_cmd(\"python3 -I /tmp/tty.py /tmp/by-hyprland\")'"),
                         ('bus', '(setsid timeout 12 busctl --user call org.privos.Listen / org.freedesktop.DBus.Peer Ping > /dev/null 2>&1 < /dev/null &)')):
            d.user(how, show=False)
            root('for i in $(seq 20); do grep -q READY /tmp/by-%s && break; sleep .3; done' % who)
            for k in 'q w e r'.split():
                d.vm.key(k)
                time.sleep(.3)
            out = root('grep -q "no console" /tmp/by-%s || sleep 8; cat /tmp/by-%s' % (who, who))
            check('a program that %s starts has no text console, where it could read everything that is typed' % {'hyprland': 'Hyprland', 'bus': 'the session bus'}[who], 'READY no console' in out, out)
        out = root("ps -u user -o tty=,pid=,args= | grep '^tty'")
        check('... no program of the desktop has one', not [l for l in out.splitlines() if l.strip() and not re.search(r' (-bash|sh -c|.*--apart )', l)], out)
        out = user(SEAT)
        check('... seatd gives nobody else a device while the desktop runs', out.split()[-1:] == ['no'], out)
    if 'helpers' in steps:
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
