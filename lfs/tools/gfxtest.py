#!/usr/bin/env python3
"""Grafiktest: bootet ein PrivOS-TESTIMAGE (nie das echte privos.img!) in QEMU ohne Fenster, loggt per serieller
Konsole ein (Wegwerf-Passwort, gilt nur fuer dieses Testimage), startet Hyprland auf VT2 und macht Screenshots.

    python3 -u -I tools/gfxtest.py IMAGE OUTDIR [--bootmode disk]

Ergebnis: PNGs in OUTDIR (Screenshots ueber den QEMU-Monitor, std-VGA wie im tor-vm-kit) + Text auf stdout.
"""
import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vmdrive import VM

IMG, OUT = sys.argv[1], sys.argv[2]
PW = 'privos-test-only-1'
disk = '--bootmode' in sys.argv and sys.argv[sys.argv.index('--bootmode') + 1] == 'disk'
vm = VM(IMG, OUT, mem='2G', cpus=2, direct=not disk, vga='std')


def run(cmd, timeout=40):
    print('$', cmd); out = vm.sh(cmd, timeout=timeout); print(out); print(); return out


try:
    t0 = time.time()
    print('boot:', vm.boot(), round(time.time() - t0, 1), 's')
    print('login:', vm.login_root(PW))
    run('uname -r; systemctl is-active seatd; id user; ls -ld /run/user/1000; ls /usr/bin/Hyprland /usr/bin/start-hyprland /usr/bin/hyprctl /usr/bin/kitty /usr/bin/foot /usr/bin/swaybg')
    run('echo "user:%s" | chpasswd && echo pw-ok' % PW)
    vm.shot('00-tty-before')
    # Desktop auf VT2 starten (ohne Autostart-Magie: genau das, was der Nutzer von Hand tun wuerde)
    run("openvt -s -c 2 -- sh -c 'su - user -c privos-desktop > /tmp/desktop.log 2>&1'; sleep 1; echo gestartet")
    time.sleep(14)
    vm.shot('01-desktop')
    run('tail -n 20 /tmp/desktop.log | cut -c1-200; pgrep -a Hyprland | head -3; pgrep -a swaybg | head -2; ls /run/user/1000/hypr 2>&1 | head -3')
    sig = run('ls /run/user/1000/hypr 2>/dev/null | head -1').strip().splitlines()[-1:] or ['']
    sig = [x for x in sig if ' ' not in x and ':' not in x] or ['']
    env = 'XDG_RUNTIME_DIR=/run/user/1000 HYPRLAND_INSTANCE_SIGNATURE=%s' % sig[0]
    run("su user -c '%s hyprctl version | head -3; %s hyprctl monitors | head -8; %s hyprctl configerrors'" % (env, env, env))
    # Terminal oeffnen: Super+Return
    vm.key('meta_l-ret'); time.sleep(4); vm.shot('02-kitty')
    run("su user -c '%s hyprctl clients | head -12'" % env)
    # Tippen im Terminal
    vm.type('echo privos'); vm.key('ret'); time.sleep(1.5); vm.shot('03-typed')
    run('tail -n 25 /run/user/1000/hypr/*/hyprland.log 2>&1 | cut -c1-200')
finally:
    vm.close()
