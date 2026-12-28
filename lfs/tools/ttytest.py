#!/usr/bin/env python3
"""First-boot experience on the plain TEXT console (tty1), with real key presses: login screen, "first start" (set a
password, English only, no language question), the fastfetch summary with the logo, `su - user` (second first start).
tty1 is normally the graphical start screen now, so this boots with `privos.start=text` (what a user gets when he adds it
in GRUB, or when the start screen is broken). Screenshots go to OUTDIR. Run it on a disposable copy of a PrivOS image only
(it sets a throwaway password).

    python3 -u -I tools/ttytest.py IMAGE OUTDIR
"""
import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vmdrive import VM

IMG, OUT = sys.argv[1], sys.argv[2]
PW = 'privos-test-only-1'
vm = VM(IMG, OUT, mem='2G', cpus=2, direct=True, vga='std', append_extra='privos.start=text')
try:
    print('boot:', vm.boot()); time.sleep(3)
    vm.shot('00-login-screen')
    vm.type('root'); vm.key('ret'); time.sleep(3); vm.shot('01-first-start')
    vm.type(PW); vm.key('ret'); time.sleep(1.5)
    vm.type(PW); vm.key('ret'); time.sleep(4); vm.shot('02-root-after-password')
    vm.type('stty size; tput cols; tput lines'); vm.key('ret'); time.sleep(1.5)
    vm.type('su - user'); vm.key('ret'); time.sleep(3); vm.shot('03-user-first-start')
    vm.type(PW); vm.key('ret'); time.sleep(1.5)
    vm.type(PW); vm.key('ret'); time.sleep(4); vm.shot('04-user-after-password')
    vm.type('privos-fetch'); vm.key('ret'); time.sleep(2); vm.shot('05-privos-fetch-again')
    vm.type('bash'); vm.key('ret'); time.sleep(1.5)
    vm.type('echo nested shell shows no banner'); vm.key('ret'); time.sleep(1); vm.shot('06-nested-shell')
finally:
    vm.close()
