#!/usr/bin/env python3
"""Fresh-image check of a PrivOS TEST image (never the real privos.img!): boot time, first login flow, kernel messages,
status report as root and as a normal user (English and German), su to root through the setuid binary.

    python3 -u -I tools/freshcheck.py IMAGE OUTDIR
"""
import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vmdrive import VM

IMG, OUT = sys.argv[1], sys.argv[2]
PW = 'privos-test-only-1'          # throwaway password, only for this disposable image
vm = VM(IMG, OUT, mem='2G', cpus=2, direct=False, vga='std')
PROMPT = r'\S+@privos:[^\n]*[#$] $'


def run(cmd, timeout=60):
    print('$', cmd[:200]); out = vm.sh(cmd, timeout=timeout); print(out); print(); return out


try:
    t0 = time.time(); ok = vm.boot(); print('boot:', ok, round(time.time() - t0, 1), 's')
    print('login:', vm.login_root(PW))
    text = getattr(vm, 'first_start_text', '')
    print('first start text:', repr(text.strip()[-200:]))
    print('FIRST START IS ENGLISH ONLY:', 'OK' if ('first start' in text and 'Sprache' not in text and 'Ersteinrichtung' not in text and 'Language' not in text) else 'FAILED')
    run('systemd-analyze 2>&1 | head -2; systemctl --failed --no-legend; echo failed-units-end')
    run('dmesg --level=err,warn 2>&1 | head -20; echo dmesg-end')
    run('uname -r; cat /proc/cmdline; cat /sys/kernel/security/lsm; echo; cat /sys/kernel/security/lockdown')
    run('privos-check')
    run('ssh -V 2>&1; git --version; gpg --version | head -n 1; tmux -V; nano --version | head -n 1; htop --version; '
        'wget --version | head -n 1; jq --version; bsdtar --version | cut -c1-30; unzip -v 2>&1 | head -n 1 | cut -c1-30; '
        'strace -V | head -n 1; grim -h 2>&1 | head -n 1; slurp -h 2>&1 | head -n 1; wl-copy --version | head -n 1')
    run('kitty --version; kitten --version; fastfetch --version; ls -d /opt/go /opt/slang /opt/rust /root/.config 2>&1 | cut -c1-80; '
        'ls /usr/share/applications | grep -E "^(kitty|foot)" ; grep -H -E "^(Exec|NoDisplay)=" /usr/share/applications/kitty.desktop /usr/share/applications/foot.desktop; '
        'ls -l /etc/xdg/kitty/kitty.conf /etc/xdg/fastfetch/config.jsonc /usr/share/privos/fastfetch/')
    run('find / -xdev \\( -perm -4000 -o -perm -2000 \\) -type f 2>/dev/null; echo setuid-list-end')
    run('systemctl list-units --type=service,socket --state=running,listening --no-legend | cut -c1-100; echo; ps -eo pid,rss,args --sort=-rss | head -n 10 | cut -c1-100')
    run('getent group power sshd; ls -l /usr/lib/privos/power-handler; systemctl is-enabled privos-power.socket sshd.socket; ls /etc/ssh/ssh_host_* 2>&1 | head -n 2')
    run('echo "user:%s" | chpasswd' % PW)
    run("su - user -c 'privos-check' 2>&1 | tail -n 26")
    run("su - user -c 'LANG=de_DE.UTF-8 privos-check' 2>&1 | head -n 12")
    run("su - user -c 'umask; id; ls -ld ~; cat /etc/shadow 2>&1 | head -1; ls -l /usr/bin/su /usr/bin/passwd /usr/sbin/unix_chkpwd'")
    # su from the normal user to root: the setuid binary and PAM must work with the typed password
    vm.buf = ''; vm.send("su - user\r"); print('user shell:', vm.expect(r'user@privos:[^\n]*\$ $', 20))
    for label, pw in (('wrong password', 'not-the-password'), ('right password', PW)):
        vm.buf = ''; vm.send("su - root -c 'echo uid=$(id -u) umask=$(umask)'\r")
        print(label, '- prompt:', vm.expect(r'Password: ', 20))
        vm.send(pw + '\r'); vm.expect(r'user@privos:[^\n]*\$ $', 20)
        print(vm.clean().strip().splitlines()[-4:]); print()
    vm.send('exit\r'); vm.expect(PROMPT, 10)
    run('ss -tlnH | cut -c1-80; free -m | sed -n 2p; swapon --show --noheadings')
finally:
    vm.close()
