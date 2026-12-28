#!/usr/bin/env python3
"""Test of the event logic of privos-audio on the host, without sound and without a VM: kernel uevents (as bytes, like the netlink
socket delivers them) -> which sound is played, with the quiet times after the start and after waking up, the debouncing, the
rules for the charger and the battery, the lookup of the sound files and the settings.

    python3 -I tools/audioeventtest.py"""
import importlib.machinery
import importlib.util
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.normpath(os.path.join(HERE, '..', 'branding', 'bin', 'privos-audio'))
problems = []


def check(ok, what, detail=''):
    print('  %s %s%s' % ('ok  ' if ok else 'FAIL', what, (' -- ' + str(detail)) if (detail and not ok) else ''))
    if not ok:
        problems.append(what)


def load():
    loader = importlib.machinery.SourceFileLoader('privos_audio', TOOL)
    spec = importlib.util.spec_from_loader('privos_audio', loader)
    m = importlib.util.module_from_spec(spec)
    loader.exec_module(m)
    return m


def uev(head, **kw):
    return (head + '\0' + '\0'.join('%s=%s' % kv for kv in kw.items()) + '\0').encode()


def main():
    m = load()
    tmp = tempfile.mkdtemp(prefix='audioeventtest-')
    try:
        os.environ['HOME'] = tmp
        os.environ['XDG_DATA_HOME'] = tmp + '/share'
        print('parsing')
        ev = m.parse_uevent(uev('add@/devices/pci0000:00/0000:00:04.0/usb1/1-1', ACTION='add', SUBSYSTEM='usb', DEVTYPE='usb_device',
                                PRODUCT='46f4/1/0', TYPE='0/0/0'))
        check(ev and ev['ACTION'] == 'add' and ev['SUBSYSTEM'] == 'usb' and ev['PRODUCT'] == '46f4/1/0', 'a kernel uevent is parsed', ev)
        check(m.parse_uevent(b'libudev\0\xfe\xed\xca\xfe\0\0') is None, 'a libudev message is ignored')
        check(m.parse_uevent(b'garbage') is None and m.parse_uevent(b'') is None, 'garbage is ignored')

        print('usb devices')
        t0 = 1000.0
        e = m.Events(t0)
        usb = lambda act, prod='46f4/1/0', dt='usb_device': dict(ACTION=act, SUBSYSTEM='usb', DEVTYPE=dt, PRODUCT=prod)
        check(e.sound_for(usb('add'), t0 + 1) is None, 'no sound in the first seconds after the start (devices announce themselves)')
        check(e.sound_for(usb('add'), t0 + 7) == 'device-added', 'a USB device goes in -> device-added')
        check(e.sound_for(usb('add', dt='usb_interface'), t0 + 9) is None, 'the interfaces of a device are silent')
        check(e.sound_for(usb('remove'), t0 + 9) == 'device-removed', 'it comes out -> device-removed')
        check(e.sound_for(usb('add', '1d6b/2/700'), t0 + 12) is None, 'the root hubs of the computer are silent')
        check(e.sound_for(usb('add'), t0 + 20) == 'device-added' and e.sound_for(usb('add'), t0 + 20.1) is None,
              'two events within half a second give one sound')
        check(e.sound_for(usb('add'), t0 + 21) == 'device-added', 'and the next one a moment later is played')
        check(e.sound_for(dict(ACTION='bind', SUBSYSTEM='usb', DEVTYPE='usb_device', PRODUCT='46f4/1/0'), t0 + 30) is None, 'bind events are silent')

        print('cards')
        check(e.sound_for(dict(ACTION='add', SUBSYSTEM='mmc', MMC_TYPE='SD'), t0 + 40) == 'device-added', 'an SD card goes in')
        check(e.sound_for(dict(ACTION='add', SUBSYSTEM='mmc', MMC_TYPE='SDIO'), t0 + 50) is None, 'an SDIO chip (Wi-Fi on the board) is silent')

        print('sleep')
        e.quiet(m.RESUME_GRACE, t0 + 60)
        check(e.sound_for(usb('add'), t0 + 65) is None, 'devices that reappear after waking up are silent')
        check(e.sound_for(usb('add'), t0 + 71) == 'device-added', 'and later ones are played again')

        print('charger and battery')
        e = m.Events(0.0)
        ac = lambda on: dict(ACTION='change', SUBSYSTEM='power_supply', POWER_SUPPLY_TYPE='Mains', POWER_SUPPLY_NAME='AC', POWER_SUPPLY_ONLINE=on)
        check(e.sound_for(ac('1'), 10) is None, 'the first report only remembers the state')
        check(e.sound_for(ac('1'), 20) is None, 'the same state again is silent')
        check(e.sound_for(ac('0'), 30) == 'power-unplug', 'charger pulled -> power-unplug')
        check(e.sound_for(ac('1'), 40) == 'power-plug', 'charger plugged in -> power-plug')
        usbc = lambda on: dict(ACTION='change', SUBSYSTEM='power_supply', POWER_SUPPLY_TYPE='USB_C', POWER_SUPPLY_NAME='ucsi-source-psy-1', POWER_SUPPLY_ONLINE=on)
        e.sound_for(usbc('0'), 50)
        check(e.sound_for(usbc('1'), 60) == 'power-plug', 'a USB-C charger is a charger too')
        bat = lambda cap, st='Discharging': dict(ACTION='change', SUBSYSTEM='power_supply', POWER_SUPPLY_TYPE='Battery', POWER_SUPPLY_NAME='BAT0',
                                                  POWER_SUPPLY_CAPACITY=str(cap), POWER_SUPPLY_STATUS=st)
        e.sound_for(bat(40), 70)
        check(e.sound_for(bat(20), 80) is None, 'a battery at 20% is quiet')
        check(e.sound_for(bat(15), 90) == 'battery-low', 'the battery falls to 15% -> battery-low')
        check(e.sound_for(bat(14), 100) is None, 'and 14% does not repeat it')
        check(e.sound_for(bat(5), 110) == 'battery-low', 'at 5% it warns once more')
        e2 = m.Events(0.0)
        e2.sound_for(bat(16, 'Charging'), 10)
        check(e2.sound_for(bat(14, 'Charging'), 20) is None, 'a charging battery never warns')
        e2.sound_for(bat(30), 30)
        check(e2.sound_for(bat(50, 'Charging'), 40) is None, 'rising charge is quiet')

        print('sound files and settings')
        os.makedirs(tmp + '/share/sounds/privos/stereo')
        open(tmp + '/share/sounds/privos/stereo/device-added.wav', 'wb').write(b'RIFF')
        check(m.sound_file('device-added') == tmp + '/share/sounds/privos/stereo/device-added.wav', "the user's own sound comes first")
        check(m.sound_file('../../etc/passwd') is None and m.sound_file('a/b') is None and m.sound_file('') is None and m.sound_file('x.wav') is None,
              'names with a path are refused')
        check(m.sound_file('no-such-sound') is None, 'an unknown name has no file')
        check(m.prefs() == {}, 'no settings file -> defaults')
        os.makedirs(tmp + '/.config/privos')
        open(tmp + '/.config/privos/settings.json', 'w').write('{not json')
        check(m.prefs() == {}, 'a broken settings file -> defaults')
        open(tmp + '/.config/privos/settings.json', 'w').write(json.dumps({'sounds': False, 'soundsVolume': 40}))
        check(m.play('device-added') is False, 'sounds off -> nothing is played')
        check(abs(m.volume_factor({'soundsVolume': 40}) - 0.4) < 1e-9 and m.volume_factor({'soundsVolume': 400}) == 1.0 and
              m.volume_factor({'soundsVolume': 'x'}) == 0.7 and m.volume_factor({'soundsVolume': -5}) == 0.0, 'the volume is cut to 0..100')
        started = []
        real = m.subprocess.Popen
        m.subprocess.Popen = lambda argv, **kw: started.append(argv) or object()
        try:
            check(m.play('device-added', force=True, p={'sounds': False, 'soundsVolume': 40}) and started and started[0][:2] == ['privos-play', '-v']
                  and started[0][2] == '0.400', 'force plays it anyway, with the chosen volume', started)
            started.clear()
            m.play('device-added', p={'sounds': True, 'soundsVolume': 0})
            check(not started, 'volume 0 plays nothing')
            os.makedirs(tmp + '/share/sounds/privos/stereo', exist_ok=True)
            open(tmp + '/share/sounds/privos/stereo/desktop-login.wav', 'wb').write(b'RIFF')
            check(m.play('desktop-login', p={'sounds': True, 'soundsStartup': False}) is False, 'start-up chime switched off')
            check(m.play('desktop-login', p={'sounds': True}) is True, 'start-up chime on by default')
            started.clear()

            print('debouncing and the start-up melody')
            rt = tmp + '/run'
            os.makedirs(rt)
            os.environ['XDG_RUNTIME_DIR'] = rt
            check(m.debounced('message-new-instant') is False, 'the first notification sound is played')
            check(m.debounced('message-new-instant') is True, 'a second one within 0.35 s is the same sound')
            check(m.debounced('device-added') is False, 'another sound has its own timer')
            os.utime(rt + '/privos-audio.last-message-new-instant', (1, 1))
            check(m.debounced('message-new-instant') is False, 'after the gap it plays again')
            del os.environ['XDG_RUNTIME_DIR']
            check(m.debounced('message-new-instant') is False, 'without a runtime directory nothing is debounced')
            os.environ['XDG_RUNTIME_DIR'] = rt
            open(tmp + '/share/sounds/privos/stereo/system-boot.wav', 'wb').write(b'RIFF')
            open(tmp + '/.config/privos/settings.json', 'w').write(json.dumps({'sounds': True, 'soundsVolume': 70}))
            m.hello(rt)
            check(started and started[-1][-1].endswith('/system-boot.wav') and os.path.exists(rt + '/privos-audio.booted'),
                  'the first desktop of a boot plays the long start-up melody', started)
            started.clear()
            m.hello(rt)
            check(started and started[-1][-1].endswith('/desktop-login.wav'), 'a later login plays the short one', started)
            started.clear()
            open(tmp + '/.config/privos/settings.json', 'w').write(json.dumps({'sounds': True, 'soundsStartup': False}))
            os.remove(rt + '/privos-audio.booted')
            m.hello(rt)
            check(not started and os.path.exists(rt + '/privos-audio.booted'), 'start-up sound switched off: silent, but the boot is still remembered', started)
        finally:
            m.subprocess.Popen = real
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print('audioeventtest: %d problem(s)' % len(problems))
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
