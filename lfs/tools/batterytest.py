#!/usr/bin/env python3
"""Test of privos-battery on the host, without a VM: fake /sys trees (PRIVOS_SYSFS), nothing outside a private temporary directory is
read or written.

    python3 -I tools/batterytest.py"""
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.normpath(os.path.join(HERE, '..', 'branding', 'bin', 'privos-battery'))
problems = []


def check(ok, what, detail=''):
    print('  %s %s%s' % ('ok  ' if ok else 'FAIL', what, (' -- ' + detail) if (detail and not ok) else ''))
    if not ok:
        problems.append(what)


def tree(root, supplies):
    shutil.rmtree(root, ignore_errors=True)
    os.makedirs(root + '/class/power_supply')
    for name, files in supplies.items():
        d = '%s/class/power_supply/%s' % (root, name)
        os.makedirs(d)
        for k, v in files.items():
            with open('%s/%s' % (d, k), 'w') as f:
                f.write(str(v) + '\n')


def run(root):
    r = subprocess.run(['/bin/sh', TOOL], env={'PRIVOS_SYSFS': root, 'PATH': '/usr/bin:/bin'}, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, text=True, timeout=20)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def main():
    tmp = tempfile.mkdtemp(prefix='batterytest-')
    root = tmp + '/sys'
    try:
        cases = [
            ('a desktop PC: only the mains adapter', {'AC': {'type': 'Mains', 'online': 1}}, (1, '')),
            ('no power_supply entries at all', {}, (1, '')),
            ('one battery, discharging', {'BAT0': {'type': 'Battery', 'capacity': 87, 'status': 'Discharging'}}, (0, '87 discharging')),
            ('one battery, charging (with the adapter listed)', {'AC': {'type': 'Mains', 'online': 1},
             'BAT0': {'type': 'Battery', 'capacity': 12, 'status': 'Charging'}}, (0, '12 charging')),
            ('full', {'BAT0': {'type': 'Battery', 'capacity': 100, 'status': 'Full'}}, (0, '100 full')),
            ('plugged in at the charge limit ("Not charging")', {'BAT0': {'type': 'Battery', 'capacity': 80, 'status': 'Not charging'}}, (0, '80 full')),
            ('unknown status', {'BAT0': {'type': 'Battery', 'capacity': 55, 'status': 'Unknown'}}, (0, '55 unknown')),
            ('no capacity file: energy_now / energy_full', {'BAT0': {'type': 'Battery', 'energy_now': 30000000, 'energy_full': 40000000,
                                                                      'status': 'Discharging'}}, (0, '75 discharging')),
            ('no capacity file: charge_now / charge_full', {'BAT0': {'type': 'Battery', 'charge_now': 1000, 'charge_full': 4000,
                                                                      'status': 'Discharging'}}, (0, '25 discharging')),
            ('two batteries, weighted by size (24 Wh at 50%, 48 Wh at 100% -> 83%), one charging',
             {'BAT0': {'type': 'Battery', 'capacity': 50, 'energy_now': 12000000, 'energy_full': 24000000, 'status': 'Discharging'},
              'BAT1': {'type': 'Battery', 'capacity': 100, 'energy_now': 48000000, 'energy_full': 48000000, 'status': 'Charging'}},
             (0, '83 charging')),
            ('two batteries without sizes: plain average', {'BAT0': {'type': 'Battery', 'capacity': 40, 'status': 'Discharging'},
                                                            'BAT1': {'type': 'Battery', 'capacity': 61, 'status': 'Discharging'}}, (0, '50 discharging')),
            ('a mouse battery (scope Device) is not the laptop battery', {'hidpp_battery_0': {'type': 'Battery', 'capacity': 5, 'scope': 'Device',
                                                                                           'status': 'Discharging'}}, (1, '')),
            ('a mouse next to the laptop battery', {'BAT0': {'type': 'Battery', 'capacity': 64, 'scope': 'System', 'status': 'Discharging'},
                                                     'hidpp_battery_0': {'type': 'Battery', 'capacity': 5, 'scope': 'Device', 'status': 'Discharging'}},
             (0, '64 discharging')),
            ('a battery that is not inserted', {'BAT0': {'type': 'Battery', 'present': 0, 'capacity': 0, 'status': 'Unknown'}}, (1, '')),
            ('garbage in the files is skipped', {'BAT0': {'type': 'Battery', 'capacity': 'n/a', 'energy_now': 'x', 'energy_full': 'y'}}, (1, '')),
            ('a capacity above 100 is cut', {'BAT0': {'type': 'Battery', 'capacity': 104, 'status': 'Full'}}, (0, '100 full')),
            ('USB-C power delivery supply is not a battery', {'ucsi-source-psy-USBC000:001': {'type': 'USB', 'online': 1}}, (1, '')),
        ]
        for what, supplies, (want_rc, want_out) in cases:
            tree(root, supplies)
            rc, out, err = run(root)
            check((rc == 0) == (want_rc == 0) and out == want_out, what, 'status %s, output %r, error %r' % (rc, out, err))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print('batterytest: %d problem(s)' % len(problems))
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
