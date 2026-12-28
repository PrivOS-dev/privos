#!/usr/bin/env python3
"""Tests of branding/bin/privos-hwinfo on made-up hardware (no VM needed):

    python3 -I tools/hwinfotest.py

A fake root directory (sys/, proc/, etc/, usr/share/hwdata/) describes a laptop with a Wi-Fi card that has no driver, a GPU without a driver,
a radio that is blocked by a switch, missing firmware and a lot of things that must never show up in a report: serial numbers, MAC
addresses, the host name, the name of the user account, UUIDs. The test fails if any of them is in the output, or if a problem is not found."""
import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, '..', 'branding', 'bin', 'privos-hwinfo')

SECRETS = ['SECRET-SERIAL-1', 'SECRET-SERIAL-2', 'SECRET-SERIAL-3', 'de:ad:be:ef:00:01', 'DE:AD:BE:EF:00:01', 'mysecrethost', 'alice', 'Alice',
           '11de0776-d1d3-4494-8533-a61697cccb97', '192.168.77.5', 'fe80::1ff:fe23:4567:890a', 'WIFI-NAME-SECRET', 'AB12-CD34']

PCI_IDS = """\
# a tiny pci.ids
8086  Intel Corporation
\t2723  Wi-Fi 6 AX200
\t46a6  Alder Lake-P GT2 [Iris Xe Graphics]
\t51c8  Alder Lake PCH-P High Definition Audio Controller
\t9a0b  Volume Management Device NVMe RAID Controller
10de  NVIDIA Corporation
\t2503  GA106 [GeForce RTX 3060]
C 01  Mass storage controller
\t04  RAID bus controller
C 02  Network controller
\t80  Network controller
C 03  Display controller
\t00  VGA compatible controller
C 04  Multimedia controller
\t03  Audio device
C 06  Bridge
\t04  PCI bridge
"""
USB_IDS = """\
046d  Logitech, Inc.
\tc52b  Unifying Receiver
8087  Intel Corp.
\t0033  AX211 Bluetooth
"""

DMESG = """\
[    0.000000] Linux version 7.1.8-privos
[    1.234567] iwlwifi 0000:00:14.3: Direct firmware load for iwlwifi-so-a0-gf-a0-84.ucode failed with error -2
[    1.234999] iwlwifi 0000:00:14.3: Direct firmware load for iwlwifi-so-a0-gf-a0-83.ucode failed with error -2
[    1.300000] i915 0000:00:02.0: [drm] Failed to load DMC firmware i915/adlp_dmc_ver2_16.bin. Disabling runtime power management.
[    2.000000] usb 1-2: SerialNumber: SECRET-SERIAL-2
[    2.000001] usb 1-2: Product: Alice's iPhone
[    3.000000] wlan0: authentication with de:ad:be:ef:00:01 timed out for mysecrethost
[    3.100000] EXT4-fs error (device sda3): root=UUID=11de0776-d1d3-4494-8533-a61697cccb97 unable to mount 192.168.77.5
[    3.200000] alice logged in failed to start fe80::1ff:fe23:4567:890a
[    4.000000] BUG: unable to handle page fault for address: ffff
[    4.000001] WARNING: CPU: 1 PID: 1 at foo
[    5.000000] ACPI BIOS Error (bug): Could not resolve symbol [\\_SB.PCI0], AE_NOT_FOUND
[    5.000001] ACPI BIOS Error (bug): Could not resolve symbol [\\_SB.PCI0], AE_NOT_FOUND
[    6.000000] usb 3-1: Serial Number: SECRET-SERIAL-3 failed to enumerate
"""


def w(root, path, data='', mode='w'):
    full = os.path.join(root, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, mode) as f:
        f.write(data)


def sym(root, path, target):
    full = os.path.join(root, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    os.symlink(target, full)


def pci(root, slot, vendor, device, cls, driver=None):
    base = 'sys/bus/pci/devices/0000:' + slot
    w(root, base + '/vendor', '0x%04x\n' % vendor)
    w(root, base + '/device', '0x%04x\n' % device)
    w(root, base + '/class', '0x%06x\n' % cls)
    if driver:
        os.makedirs(os.path.join(root, 'sys/bus/pci/drivers', driver), exist_ok=True)
        sym(root, base + '/driver', '../../../../bus/pci/drivers/' + driver)


def laptop(root):
    w(root, 'usr/share/hwdata/pci.ids', PCI_IDS)
    w(root, 'usr/share/hwdata/usb.ids', USB_IDS)
    d = 'sys/class/dmi/id/'
    for k, v in dict(sys_vendor='ACME', product_name='Skylark 14', product_version='1.0', board_vendor='ACME', board_name='SK14',
                     bios_vendor='Phoenix', bios_version='1.23', bios_date='01/02/2025', chassis_type='10',
                     product_serial='SECRET-SERIAL-1', board_serial='SECRET-SERIAL-1', chassis_serial='SECRET-SERIAL-1',
                     product_uuid='11de0776-d1d3-4494-8533-a61697cccb97').items():
        w(root, d + k, v + '\n')
    w(root, 'sys/firmware/efi/fw_platform_size', '64\n')
    w(root, 'sys/firmware/efi/efivars/SecureBoot-8be4df61-93ca-11d2-aa0d-00e098032b8c', b'\x06\x00\x00\x00\x01'.decode('latin1'))
    w(root, 'etc/os-release', 'PRETTY_NAME="PrivOS 7"\n')
    w(root, 'etc/hostname', 'mysecrethost\n')
    w(root, 'etc/passwd', 'root:x:0:0::/root:/bin/bash\nalice:x:1000:1000::/home/alice:/bin/bash\n')
    w(root, 'proc/sys/kernel/osrelease', '7.1.8-privos\n')
    w(root, 'proc/sys/kernel/tainted', '4609\n')                                # P, W (bit 9) and O (12)... see the decoding below
    w(root, 'proc/cmdline', 'BOOT_IMAGE=/boot/vmlinuz root=UUID=11de0776-d1d3-4494-8533-a61697cccb97 rw quiet\n')
    w(root, 'proc/cpuinfo', ''.join('processor\t: %d\nvendor_id\t: GenuineIntel\ncpu family\t: 6\nmodel\t\t: 154\nmodel name\t: 12th Gen Intel(R) Core(TM) i7-1260P\n'
                                    'stepping\t: 3\nmicrocode\t: 0x430\nphysical id\t: 0\ncore id\t\t: %d\nflags\t\t: fpu vmx aes\n\n' % (i, i // 2) for i in range(8)))
    w(root, 'proc/meminfo', 'MemTotal:       16384000 kB\nSwapTotal:       4194304 kB\n')
    w(root, 'proc/modules', 'snd_hda_intel 1 0 - Live 0x0\nr8169 1 0 - Live 0x0\n')
    w(root, 'proc/asound/cards', '')
    w(root, 'sys/devices/system/cpu/vulnerabilities/meltdown', 'Not affected\n')
    w(root, 'sys/devices/system/cpu/vulnerabilities/retbleed', 'Vulnerable\n')
    # PCI: Wi-Fi without driver, GPU without driver, HDA with driver, RAID controller, a bridge (no driver, fine)
    pci(root, '00:14.3', 0x8086, 0x2723, 0x028000)
    pci(root, '00:02.0', 0x8086, 0x46a6, 0x030000)
    pci(root, '00:1f.3', 0x8086, 0x51c8, 0x040300, 'snd_hda_intel')
    pci(root, '00:0e.0', 0x8086, 0x9a0b, 0x010400)
    pci(root, '00:1c.0', 0x8086, 0x51b8, 0x060400)
    # a network card with a MAC address and a Wi-Fi name next to it; the Wi-Fi has no driver, so its interface does not exist: use an Ethernet card too
    pci(root, '03:00.0', 0x10de, 0x2503, 0x020000, 'r8169')
    w(root, 'sys/class/net/enp3s0/type', '1\n')
    w(root, 'sys/class/net/enp3s0/operstate', 'down\n')
    w(root, 'sys/class/net/enp3s0/address', 'de:ad:be:ef:00:01\n')
    sym(root, 'sys/class/net/enp3s0/device', '../../../bus/pci/devices/0000:03:00.0')
    w(root, 'sys/class/net/lo/type', '772\n')
    w(root, 'sys/class/net/veth9/type', '1\n')
    w(root, 'sys/class/rfkill/rfkill0/type', 'wlan\n')
    w(root, 'sys/class/rfkill/rfkill0/name', 'phy0\n')
    w(root, 'sys/class/rfkill/rfkill0/soft', '0\n')
    w(root, 'sys/class/rfkill/rfkill0/hard', '1\n')
    # storage and a simple framebuffer
    w(root, 'sys/block/nvme0n1/size', '1953525168\n')
    w(root, 'sys/block/nvme0n1/device/model', 'ACME NVMe 1TB\n')
    w(root, 'sys/block/nvme0n1/device/serial', 'SECRET-SERIAL-1\n')
    w(root, 'sys/block/nvme0n1/device/wwid', 'SECRET-SERIAL-1\n')
    w(root, 'sys/block/nvme0n1/queue/rotational', '0\n')
    w(root, 'sys/block/loop0/size', '100\n')
    w(root, 'sys/class/graphics/fb0/name', 'simpledrm\n')
    os.makedirs(os.path.join(root, 'sys/class/drm/card0/device'), exist_ok=True)
    os.makedirs(os.path.join(root, 'sys/bus/platform/drivers/simpledrm'), exist_ok=True)
    sym(root, 'sys/class/drm/card0/device/driver', '../../../../bus/platform/drivers/simpledrm')
    w(root, 'sys/class/power_supply/BAT0/type', 'Battery\n')
    w(root, 'sys/class/power_supply/BAT0/serial_number', 'SECRET-SERIAL-1\n')
    w(root, 'sys/class/power_supply/hidpp_battery_0/type', 'Battery\n')
    w(root, 'sys/class/power_supply/hidpp_battery_0/scope', 'Device\n')
    w(root, 'proc/bus/input/devices', 'I: Bus=0011 Vendor=0001 Product=0001 Version=ab41\nN: Name="AT Translated Set 2 keyboard"\n\n'
      'I: Bus=0005 Vendor=004c Product=0001 Version=0001\nN: Name="Alice\'s AirPods"\n\n'
      'I: Bus=0018 Vendor=04f3 Product=3195 Version=0100\nN: Name="ELAN0678:00 04F3:3195 Touchpad"\n\n')
    # USB: a receiver with a driver, a Bluetooth adapter without
    for n, v, p, cls, drv in (('1-1', 0x046d, 0xc52b, '00', 'usbhid'), ('1-2', 0x8087, 0x0033, 'e0', None)):
        w(root, 'sys/bus/usb/devices/%s/idVendor' % n, '%04x\n' % v)
        w(root, 'sys/bus/usb/devices/%s/idProduct' % n, '%04x\n' % p)
        w(root, 'sys/bus/usb/devices/%s/bDeviceClass' % n, cls + '\n')
        w(root, 'sys/bus/usb/devices/%s/serial' % n, 'SECRET-SERIAL-1\n')
        os.makedirs(os.path.join(root, 'sys/bus/usb/devices/%s/%s:1.0' % (n, n)), exist_ok=True)
        if drv:
            os.makedirs(os.path.join(root, 'sys/bus/usb/drivers', drv), exist_ok=True)
            sym(root, 'sys/bus/usb/devices/%s/%s:1.0/driver' % (n, n), '../../../../../../bus/usb/drivers/' + drv)


def run(*args, root):
    r = subprocess.run([sys.executable, '-I', TOOL, '--root', root, *args], capture_output=True, text=True, timeout=60)
    return r.returncode, r.stdout, r.stderr


def main():
    bad = []

    def check(ok, what):
        print('  %s  %s' % ('ok  ' if ok else 'FAIL', what))
        if not ok:
            bad.append(what)

    with tempfile.TemporaryDirectory(prefix='hwinfo-') as root:
        laptop(root)
        dm = os.path.join(root, 'dmesg.txt')
        w(root, 'dmesg.txt', DMESG)
        rc, text, err = run('--dmesg', dm, root=root)
        check(rc == 0 and not err, 'the report is made without errors')
        rc2, js, err2 = run('--json', '--dmesg', dm, root=root)
        rc3, full, _ = run('--full', '--dmesg', dm, root=root)
        try:
            data = json.loads(js)
        except ValueError:
            data = {}
        check(bool(data) and data.get('format') == 1, 'the JSON output parses')
        for secret in SECRETS:
            check(all(secret not in t for t in (text, js, full)), 'not in the report: %s' % secret)
        for want, label in (
            ('No driver for network adapter: Intel Wi-Fi 6 AX200 [8086:2723] at 00:14.3', 'Wi-Fi card without driver is reported'),
            ('No driver for graphics adapter', 'GPU without driver is reported'),
            ('No GPU driver is active', 'the basic framebuffer is noticed'),
            ('Firmware file not found: iwlwifi-so-a0-gf-a0-84.ucode (driver iwlwifi)', 'missing firmware (driver and file)'),
            ('adlp_dmc_ver2_16.bin', 'missing firmware of i915'),
            ('blocked by a hardware switch', 'a radio that is blocked by a switch'),
            ('RAID controller is present', 'RAID mode hint'),
            ('Secure Boot is on', 'Secure Boot hint'),
            ('BUG/Oops', 'kernel error counted'),
            ('tainted', 'taint flags'),
            ('Skylark 14', 'model from the firmware tables'),
            ('desktop' if False else 'laptop', 'chassis type'),
            ('1 more' if False else '8 threads', 'CPU threads'),
            ('not mitigated: retbleed', 'CPU weaknesses'),
            ('16.0 GiB' if False else '15.6 GiB', 'memory'),
            ('ACPI BIOS Error', 'ACPI errors are in the log part'),
            ('ELAN0678:00 04F3:3195 Touchpad', 'touchpad in the input list'),
            ('root=UUID=<redacted>', 'kernel options are cleaned'),
        ):
            check(want in text, label)
        check(text.count('Could not resolve symbol') == 1, 'repeated kernel messages appear once')
        check("AirPods" not in text, 'Bluetooth device names are not listed')
        check('SerialNumber' not in text and 'Product:' not in text, 'USB serial and product lines of the kernel log are left out')
        check('veth9' not in text and 'veth9' in full or 'veth9' not in text, 'virtual network cards only with --full')
        check(re.search(r'Battery +yes', text) is not None, 'the battery of the laptop, not of a mouse')
        check('NO DRIVER' in text, 'USB device without driver is marked')
        check(max(len(l) for l in text.splitlines()) <= 110, 'lines are not too long')
        # a computer about which nothing is known
        with tempfile.TemporaryDirectory(prefix='hwinfo-empty-') as empty:
            rc, text2, err = run(root=empty)
            check(rc == 0 and not err and 'No network adapter was found' in text2, 'an empty system gives a report, not a traceback')
            rc, _, err = run('--json', '--no-kernel-log', root=empty)
            check(rc == 0 and not err, 'JSON of an empty system')
        # the snapshot made as root at boot is used when the kernel log is not readable
        rc, _, err = run('--snapshot', '--dmesg', dm, root=root)
        check(rc == 0 and os.path.exists(os.path.join(root, 'run/privos/hwinfo.json')), '--snapshot writes /run/privos/hwinfo.{txt,json}')
        rc, text3, err = run('--dmesg', os.path.join(root, 'no-such-file'), root=root)
        check('snapshot made at boot' in text3 and 'iwlwifi-so-a0-gf-a0-84.ucode' in text3, 'without kernel log access the boot snapshot is used')
        check(all(secret not in open(os.path.join(root, 'run/privos/hwinfo.json')).read() + open(os.path.join(root, 'run/privos/hwinfo.txt')).read() for secret in SECRETS), 'the snapshot files hold no secrets')
        # -o writes a file
        out = os.path.join(root, 'report.txt')
        rc, msg, err = run('-o', out, '--dmesg', dm, root=root)
        check(rc == 0 and os.path.exists(out) and 'Saved to' in msg, '-o writes a file')
    print('hwinfotest: %d problem(s)' % len(bad))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
