#!/usr/bin/env python3
"""Test of privos-brightness on the host, without a VM: a fake /sys tree (PRIVOS_SYSFS) and a fake busctl that plays systemd-logind.
Nothing outside a private temporary directory is touched, and the real /sys is never read or written.

    python3 -I tools/brightnesstest.py"""
import os
import shutil
import stat
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.normpath(os.path.join(HERE, '..', 'branding', 'bin', 'privos-brightness'))
problems = []


def check(ok, what, detail=''):
    print('  %s %s%s' % ('ok  ' if ok else 'FAIL', what, (' -- ' + detail) if (detail and not ok) else ''))
    if not ok:
        problems.append(what)


def put(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        f.write(text + '\n')


def get(path):
    with open(path) as f:
        return f.read().strip()


def make_tree(root, devices):
    """devices: {'backlight/acpi_video0': (brightness, max, type), 'leds/x::kbd_backlight': (b, max, None)}"""
    shutil.rmtree(root, ignore_errors=True)
    os.makedirs(root + '/class')
    for rel, (b, mx, typ) in devices.items():
        d = '%s/class/%s' % (root, rel)
        put(d + '/brightness', str(b))
        put(d + '/max_brightness', str(mx))
        if typ:
            put(d + '/type', typ)


def run(env_extra, *args):
    env = dict(os.environ)
    env.update(env_extra)
    r = subprocess.run([sys.executable, '-I', TOOL] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env, timeout=20)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def main():
    tmp = tempfile.mkdtemp(prefix='brightnesstest-')
    try:
        sysfs = tmp + '/sys'
        fakebin = tmp + '/bin'
        os.makedirs(fakebin)
        log = tmp + '/busctl.log'
        # a fake busctl: logs its arguments and, like logind, writes the value into the file (exit 3 when told to fail)
        with open(fakebin + '/busctl', 'w') as f:
            f.write('''#!/bin/sh
echo "$*" >> "%s"
[ -e "%s/fail" ] && { echo "Access denied" >&2; exit 3; }
# call org.freedesktop.login1 /org/.../session/auto org.freedesktop.login1.Session SetBrightness ssu SUBSYSTEM NAME VALUE
sub=$7; name=$8; val=$9
chmod u+w "%s/class/$sub/$name/brightness"
echo "$val" > "%s/class/$sub/$name/brightness"
chmod a-w "%s/class/$sub/$name/brightness"
''' % (log, tmp, sysfs, sysfs, sysfs))
        os.chmod(fakebin + '/busctl', 0o755)
        env = {'PRIVOS_SYSFS': sysfs, 'PATH': fakebin + ':' + os.environ.get('PATH', '/usr/bin:/bin')}

        print('== a laptop: firmware backlight (10 steps), a raw one (96000), a keyboard light')
        make_tree(sysfs, {'backlight/acpi_video0': (5, 10, 'firmware'), 'backlight/intel_backlight': (48000, 96000, 'raw'),
                          'leds/tpacpi::kbd_backlight': (0, 2, None), 'backlight/dead': (3, 0, 'raw')})
        rc, out, err = run(env, '--list')
        check(rc == 0 and out.splitlines()[0].startswith('screen   acpi_video0'), 'the firmware backlight is listed first', out)
        check('keyboard tpacpi::kbd_backlight' in out and 'dead' not in out, 'the keyboard light is listed, a device with max 0 is not', out)
        rc, out, _ = run(env)
        check((rc, out) == (0, '50%'), 'no argument shows the percent', '%s %r' % (rc, out))
        rc, out, _ = run(env, 'up')
        check((rc, out) == (0, '60%') and get(sysfs + '/class/backlight/acpi_video0/brightness') == '6', 'up: one raw step on a coarse scale', out)
        rc, out, _ = run(env, 'down', '30')
        check((rc, out) == (0, '30%'), 'down 30', out)
        rc, out, _ = run(env, 'set', '0')
        check((rc, out) == (0, '10%'), 'set 0 never goes completely dark (3% floor, at least one step)', out)
        rc, out, _ = run(env, 'set', '100')
        check((rc, out) == (0, '100%'), 'set 100', out)
        rc, out, _ = run(env, 'up', '50')
        check((rc, out) == (0, '100%'), 'up at the top stays at 100%', out)
        rc, out, err = run(env, 'set', 'abc')
        check(rc == 2, 'set with a word is refused (status 2)', '%s %r %r' % (rc, out, err))
        rc, out, err = run(env, 'sideways')
        check(rc == 2, 'an unknown word is refused (status 2)', '%s %r %r' % (rc, out, err))
        check(not os.path.exists(log), 'a writable file is written directly, logind is not asked')

        print('== the raw backlight alone (large scale)')
        make_tree(sysfs, {'backlight/intel_backlight': (48000, 96000, 'raw')})
        rc, out, _ = run(env, 'up')
        check((rc, out) == (0, '55%') and get(sysfs + '/class/backlight/intel_backlight/brightness') == '52800', 'up 5% = 4800 raw steps', out)
        rc, out, _ = run(env, 'set', '1')
        check((rc, out) == (0, '3%'), 'set 1 is raised to the 3% floor', out)

        print('== a normal user: the file is not writable, logind writes it')
        make_tree(sysfs, {'backlight/intel_backlight': (48000, 96000, 'raw'), 'leds/tpacpi::kbd_backlight': (0, 2, None)})
        for p in ('/class/backlight/intel_backlight/brightness', '/class/leds/tpacpi::kbd_backlight/brightness'):
            os.chmod(sysfs + p, 0o444)
        if os.geteuid() == 0:
            print('  (skipped: running as root, a mode 0444 file is still writable)')
        else:
            rc, out, err = run(env, 'down', '10')
            logged = get(log) if os.path.exists(log) else ''
            check((rc, out) == (0, '40%'), 'down 10 worked through logind', '%s %r %r' % (rc, out, err))
            check('SetBrightness ssu backlight intel_backlight 38400' in logged, 'logind was asked with subsystem, name and value', logged)
            rc, out, err = run(env, 'kbd', 'cycle')
            logged = get(log)
            check(rc == 0 and out == 'tpacpi::kbd_backlight 1/2' and 'SetBrightness ssu leds tpacpi::kbd_backlight 1' in logged, 'the keyboard light goes through logind with the subsystem "leds"', '%s %r %s' % (rc, out, logged))
            put(tmp + '/fail', '')
            rc, out, err = run(env, 'up')
            check(rc != 0 and 'logind refused' in err and 'Access denied' in err, 'a refusal by logind is reported and the status is not 0', '%s %r %r' % (rc, out, err))
            os.remove(tmp + '/fail')

        print('== the keyboard light (writable files)')
        make_tree(sysfs, {'leds/tpacpi::kbd_backlight': (0, 2, None)})
        for want in ('1/2', '2/2', '0/2'):
            rc, out, _ = run(env, 'kbd', 'cycle')
            check(rc == 0 and out.endswith(want), 'kbd cycle -> ' + want, out)
        rc, out, _ = run(env, 'kbd', 'up')
        rc, out, _ = run(env, 'kbd', 'up')
        rc, out, _ = run(env, 'kbd', 'up')
        check(out.endswith('2/2'), 'kbd up stops at the top', out)
        rc, out, _ = run(env, 'kbd', 'down')
        check(out.endswith('1/2'), 'kbd down', out)
        rc, out, _ = run(env, 'kbd', '0')
        check(out.endswith('0/2'), 'kbd 0 switches it off', out)
        rc, out, err = run(env, 'kbd', 'sideways')
        check(rc == 2, 'kbd with an unknown word is refused', '%s %r %r' % (rc, out, err))

        print('== a desktop PC: nothing to adjust')
        make_tree(sysfs, {})
        for a in ((), ('up',), ('kbd',)):
            rc, out, err = run(env, *a)
            check(rc == 1 and err, 'no device: "%s" exits with status 1 and says why' % ' '.join(a), '%s %r %r' % (rc, out, err))
        rc, out, _ = run(env, '--list')
        check(rc == 0 and out == '', '--list is empty and succeeds', out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print('brightnesstest: %d problem(s)' % len(problems))
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
