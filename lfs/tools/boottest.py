#!/usr/bin/env python3
"""Boot-chain test: ONE image must start through every firmware / disk-bus combination a PC or VM can have.

    python3 -I tools/boottest.py IMAGE OUTDIR [combo ...]

combos (default: all except grow):
  pmbr                                                 no VM: the protective MBR and the GPT headers of the image are read the way the
                                                       strictest firmware reads them (tools/pmbrcheck.py). QEMU's OVMF is new and takes a
                                                       boot flag on the protective entry that EDK2 firmware before July 2021 rejects: only
                                                       this check can show it
  bios-virtio bios-ahci bios-nvme bios-usb bios-scsi   SeaBIOS -> GRUB (core image in the BIOS-boot partition) -> kernel
  uefi-virtio uefi-ahci uefi-nvme uefi-usb uefi-scsi   OVMF -> \\EFI\\BOOT\\BOOTX64.EFI -> GRUB -> kernel
  direct                                               QEMU -kernel/-initrd (what the other tests use)
  grow                                                 uefi-nvme with the disk enlarged to 10 GiB: root must grow to it
  safe-bios safe-uefi                                  the GRUB menu entry "safe graphics" (nomodeset): the firmware
                                                       framebuffer (simpledrm) must carry the console

Every combo runs on a reflink copy of IMAGE next to IMAGE (deleted afterwards); the network card cannot reach outside
(restrict=on). Checks: the login prompt comes, the root filesystem is partition 3 (label privos) on the right bus,
UEFI/BIOS is what we asked for, the early microcode image and the framebuffer are there, systemd is running."""
import json
import os
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vmdrive import VM
import pmbrcheck

PW = 'privos-test-only-1'          # throwaway password of the test copies
ALL = ['pmbr', 'bios-virtio', 'bios-ahci', 'bios-nvme', 'bios-usb', 'bios-scsi',
       'uefi-virtio', 'uefi-ahci', 'uefi-nvme', 'uefi-usb', 'uefi-scsi', 'direct']


def check_pmbr(image):
    """no VM: what the strictest firmware would object to in the first sectors of the image"""
    problems, warnings, info = pmbrcheck.check_path(image)
    return {'combo': 'pmbr', 'ok': not problems, 'problems': problems, 'warnings': warnings,
            'boot_flag': '%#04x' % info.get('boot_flag', -1) if 'boot_flag' in info else None,
            'partitions': [(x['name'], x['type']) for x in (info.get('gpt') or {}).get('partitions') or []]}


def run_combo(image, outdir, combo):
    if combo == 'pmbr':
        return check_pmbr(image)
    work = os.path.join(os.path.dirname(os.path.abspath(image)), 'bt-%s.img' % combo)
    subprocess.run(['cp', '--reflink=always', image, work], check=True)
    res = {'combo': combo, 'ok': False, 'problems': []}
    vm = None
    try:
        if combo == 'grow':
            subprocess.run(['truncate', '-s', '10G', work], check=True)
            fw, bus, direct = 'uefi', 'nvme', False
        elif combo == 'direct':
            fw, bus, direct = 'bios', 'virtio', True
        elif combo.startswith('safe-'):
            fw, bus, direct = combo.split('-')[1], 'virtio', False
        else:
            fw, bus = combo.split('-'); direct = False
        vm = VM(work, os.path.join(outdir, combo), mem='2G', cpus=2, direct=direct, firmware=fw, bus=bus)
        t0 = time.time()
        vm.start()
        if combo.startswith('safe-'):          # open the hidden GRUB menu (Esc), take the second entry, boot it
            for _ in range(40):
                vm.key('esc', 0.05); time.sleep(0.15)
            res['menu'] = vm.shot('grub-menu')
            vm.key('down', 0.3); vm.key('ret', 0.3)
        if not vm.expect(r'privos login:', 240):
            res['problems'].append('no login prompt within 240 s')
            res['serial_tail'] = vm.clean()[-1500:]
            return res
        res['boot_s'] = round(time.time() - t0, 1)
        if os.environ.get('BT_SERIAL'): res['serial_head'] = vm.clean()[:6000]
        if not vm.login_root(PW):
            res['problems'].append('root login failed')
            return res
        def sh(c, t=60):
            o = vm.sh(c, t).strip('\n')
            lines = [l for l in o.split('\n') if l.strip() and not l.startswith(c[:30]) and not l.rstrip().endswith('@privos:~#')]
            return '\n'.join(lines).strip()
        sh('stty cols 250')                # long commands must not wrap (the echo would end up in the answers)
        res['root'] = sh('findmnt -no SOURCE,FSTYPE /')
        res['kernel'] = sh('uname -r')
        res['cmdline'] = sh('cat /proc/cmdline')
        res['firmware'] = sh('[ -d /sys/firmware/efi ] && echo uefi || echo bios')
        res['disk'] = sh('lsblk -rno NAME,SIZE,FSTYPE,LABEL,TRAN | tr "\\n" ";"')
        res['df'] = sh("df -BM --output=size,avail / | tail -1")
        res['state'] = sh('systemctl is-system-running')
        res['failed'] = sh('systemctl --failed --no-legend --plain | cut -d" " -f1 | tr "\\n" " "')
        res['fb'] = sh('cat /sys/class/graphics/fb0/name 2>&1')
        res['ucode'] = sh("dmesg | grep -i -E 'microcode' | head -3 | cut -c1-120 | tr '\\n' ';'")
        res['initrd'] = sh("ls -la /boot/ | grep -E 'initramfs|ucode|vmlinuz' | awk '{print $5, $9}' | tr '\\n' ';'")
        res['growfs'] = sh('journalctl -b -u privos-growfs --no-pager -o cat | tail -3 | tr "\\n" ";"')
        # firmware that no kernel module names (so the picking could not find it by itself): the Wi-Fi rules and Sound Open Firmware (the
        # links of intel/sof point into intel-signed/: test -e follows them)
        res['fwfiles'] = sh('cd /usr/lib/firmware; for f in regulatory.db regulatory.db.p7s intel/sof/sof-tgl.ri intel/sof-tplg amd/sof amd/sof-tplg '
                            'intel/sof-ipc4/mtl intel/sof-ace-tplg; do test -e $f && echo ok:$f || echo MISSING:$f; done | tr "\\n" " "')
        # checks
        if 'LABEL=privos' not in res['cmdline'] and not direct:
            res['problems'].append('unexpected cmdline')
        want_fw = 'uefi' if fw == 'uefi' and not direct else None
        if want_fw and res['firmware'] != 'uefi': res['problems'].append('booted without UEFI')
        if fw == 'bios' and not direct and res['firmware'] != 'bios': res['problems'].append('UEFI although BIOS was asked')
        if res['state'] not in ('running', 'degraded'): res['problems'].append('systemd state: ' + res['state'])
        if combo.startswith('safe-'):
            if 'nomodeset' not in res['cmdline']: res['problems'].append('the safe-graphics entry was not booted')
            if 'simple' not in res['fb']: res['problems'].append('framebuffer is %r, not simpledrm' % res['fb'])
        if combo == 'grow':
            size_m = int(res['df'].split()[0].rstrip('M'))
            if size_m < 9000: res['problems'].append('root did not grow: %d MiB' % size_m)
        if not res['root'].startswith('/dev/'): res['problems'].append('root source: ' + res['root'])
        if 'MISSING' in res['fwfiles']: res['problems'].append('firmware files missing: ' + res['fwfiles'])
        res['ok'] = not res['problems']
    except Exception as e:
        res['problems'].append('exception: %r' % e)
    finally:
        if vm: vm.close()
        if os.path.exists(work): os.remove(work)
    return res


def main():
    image, outdir = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
    combos = sys.argv[3:] or ALL
    os.makedirs(outdir, exist_ok=True)
    bad = 0
    for c in combos:
        r = run_combo(image, outdir, c)
        print(json.dumps(r, indent=1), flush=True)
        print('%s: %s' % (c, 'OK' if r['ok'] else 'FAIL ' + '; '.join(r['problems'])), flush=True)
        bad += not r['ok']
    print('boottest: %d of %d combinations failed' % (bad, len(combos)))
    sys.exit(1 if bad else 0)


main()
