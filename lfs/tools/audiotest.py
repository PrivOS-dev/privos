#!/usr/bin/env python3
"""Sound test: boots a PrivOS TEST image (never the real privos.img!) in QEMU with an emulated sound card (Intel HDA, output and
input) whose playback QEMU writes into a WAV file, and checks that audio and microphone work from the first start:

  devices   the kernel found the card, /dev/snd is usable by the user
  server    PipeWire, WirePlumber and the PulseAudio server of the session are up, one output and one input device, sane levels
  play      privos-play / privos-audio play (and their error cases)
  keys      the volume keys of the keyboard (real key presses): level, mute, the volume bar of the shell
  usb       a USB stick goes in and comes out: the kernel's uevents become the two sounds
  notify    a notification: the sound and the card that slides in
  lock      lock and unlock sounds, and no sound for the quiet lock before sleep
  mic       a recording stream runs (the microphone works, the bar shows it), mute key sounds, the level meter
  settings  the Sound page of Settings (picture)
  anim      window animations: the profiles of hyprland.lua are accepted, a new window is caught in the middle of its animation
  shutdown  the power menu: goodbye sound, the screen fades out, the machine powers off; then the recorded audio is analysed:
            which sounds were really played, in which order, and that they are not silent

QEMU cannot listen for us, so "it sounds right" is checked from the WAV QEMU wrote: the sounds are cut out of it and recognised by
the shape of their loudness curve against the files of the theme (stdlib only).

    python3 -u -I tools/audiotest.py IMAGE OUTDIR [--steps LIST] [--card split|duplex]

--card split (default): a playback card (QEMU records what it plays) and a separate capture card that delivers silence; QEMU's WAV
backend has no input, so a duplex card could not deliver a microphone stream. --card duplex: ONE Intel HDA duplex card (like a laptop)
with a backend that records nothing and delivers silence: devices, server and mic steps only; the recording is not analysed.

Prints CHECK lines; the exit code is 1 when one failed. Pictures and the recording (guest-audio.wav) end up in OUTDIR."""
import os, re, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vmdesk import Desk, PW
import wavcheck

args = sys.argv[1:]


def opt(name, default=None):
    return args[args.index(name) + 1] if name in args else default


IMG, OUT = args[0], args[1]
CARD = opt('--card', 'split')
STEPS = opt('--steps', 'devices,server,play,keys,usb,notify,lock,mic,settings,anim,shutdown' if CARD == 'split' else 'devices,server,mic,shutdown').split(',')
os.makedirs(OUT, exist_ok=True)
HERE = os.path.dirname(os.path.abspath(__file__))
THEME = os.path.normpath(os.path.join(HERE, '..', 'branding', 'sounds', 'stereo'))
WAV = os.path.join(OUT, 'guest-audio.wav')
STICK = os.path.join(OUT, 'usbstick.img')
with open(STICK, 'wb') as f:
    f.truncate(64 << 20)
if os.path.exists(WAV):
    os.remove(WAV)
if CARD == 'split':
    sound_hw = ['-audiodev', 'wav,id=snd0,path=%s' % WAV, '-audiodev', 'none,id=snd1',
                '-device', 'intel-hda,id=hda0', '-device', 'hda-output,bus=hda0.0,audiodev=snd0',
                '-device', 'intel-hda,id=hda1', '-device', 'hda-micro,bus=hda1.0,audiodev=snd1']
else:
    sound_hw = ['-audiodev', 'none,id=snd1', '-device', 'intel-hda', '-device', 'hda-duplex,audiodev=snd1']
d = Desk(IMG, OUT, mem='3G', cpus=4, extra=sound_hw + [
    '-device', 'qemu-xhci,id=xhci2', '-drive', 'if=none,id=stick,file=%s,format=raw' % STICK])
problems = []
heard = []                      # the sounds that were provoked, in order: the recording has to show them
RT = '/run/user/1000'
QS = 'quickshell -p /usr/share/privos/shell'


def say(t=''):
    print(t, flush=True)


def check(what, ok, extra=''):
    extra = str(extra)
    if ok and (len(extra) > 60 or '\n' in extra):
        extra = ''                                   # (details of a passed check only when they are short)
    say('CHECK %-82s %s %s' % (what, 'OK' if ok else 'FAILED', extra))
    if not ok:
        problems.append(what)


def u(script, show=False, timeout=60):
    return d.user(script, show=show, timeout=timeout)


def root(cmd, timeout=60):
    return d.run(cmd, timeout=timeout, show=False)


def mon(cmd, wait=0.4):
    return d.vm.monitor(cmd, wait)


def expect_sound(name, wait):
    """a sound has been provoked: remember it and give it time to play out (and its tail to fade) before the next one"""
    heard.append(name)
    time.sleep(wait)


NODES = r'''
import json, subprocess
for o in json.loads(subprocess.run(['pw-dump'], capture_output=True, text=True).stdout):
    if o.get('type') == 'PipeWire:Interface:Node':
        p = o['info']['props']
        if 'alsa' in p.get('node.name', ''):
            print('%-60s %-14s %-10s suspend-timeout=%s' % (p.get('node.name'), p.get('media.class'), o['info']['state'], p.get('session.suspend-timeout-seconds')))
'''


def nodes():
    """the audio nodes of the sound cards as PipeWire sees them: name, kind, state (running / idle / suspended), suspend timeout"""
    d.put('/tmp/nodes.py', NODES, '644')
    return u('python3 -I /tmp/nodes.py').strip()


def vol(which='get'):
    m = re.search(r'^(\d+) (on|muted)$', u('privos-volume %s' % which).strip(), re.M)
    return (int(m.group(1)), m.group(2)) if m else None


def burst(prefix, n, gap=0.03):
    """n screendumps, `gap` seconds apart (QEMU needs 50 to 100 ms for each): the moments of an animation. -> list of PPM paths"""
    paths = []
    for i in range(n):
        ppm = os.path.join(OUT, '%s%02d.ppm' % (prefix, i))
        d.vm.mon.send(('screendump %s -f ppm\n' % ppm).encode())
        paths.append(ppm)
        time.sleep(gap)                              # (QEMU refreshes the picture between two commands only if its main loop gets a turn)
    t0 = time.time()
    while time.time() - t0 < 40:                     # until QEMU has written the last one completely
        try:
            if os.path.getsize(paths[-1]) == os.path.getsize(paths[0]) > 1000:
                break
        except OSError:
            pass
        time.sleep(0.1)
    time.sleep(0.3)
    d.vm.monitor('', 0.2)
    return paths


def bbox(a, b, box):
    """the rectangle (x0, y0, x1, y1) in which two pictures differ inside `box`, or None when they are alike there"""
    from PIL import Image, ImageChops
    return ImageChops.difference(Image.open(a).convert('RGB').crop(box), Image.open(b).convert('RGB').crop(box)).getbbox()


def keep(paths, wanted):
    """the pictures with the numbers `wanted` become PNG files, all the PPM files are removed"""
    from PIL import Image
    out = []
    for i, ppm in enumerate(paths):
        if i in wanted:
            try:
                png = ppm[:-4] + '.png'
                Image.open(ppm).save(png)
                out.append(png)
            except (OSError, SyntaxError):
                pass
        try:
            os.remove(ppm)
        except OSError:
            pass
    return out


def red_pixels(png, box):
    """how many strongly red pixels (the red of the microphone symbol in the bar) a picture has inside the box"""
    from PIL import Image
    return sum(1 for r, g, b in Image.open(png).convert('RGB').crop(box).getdata() if r > 190 and g < 125 and b < 150)


def qs_errors():
    out = u("strings %s/quickshell/by-id/*/log.qslog 2>/dev/null | grep -iE 'ERROR|TypeError|ReferenceError|Cannot read|Unable to assign|is not a type|is not defined|Binding loop' "
            "| grep -v 'Relaying pam message' | grep -v 'host portal' | sort -u | head -n 12 | cut -c1-230" % RT)
    return [l for l in out.splitlines() if l.strip() and 'root@privos' not in l and not l.startswith('su user')]


# ------------------------------------------------------------------------------------------------ WAV analysis (tools/wavcheck.py)
def analyse():
    say('== the recording')
    if CARD != 'split':
        return
    if not os.path.exists(WAV):
        check('QEMU wrote a recording', False)
        return
    try:
        secs, rate, peak, found = wavcheck.listen(WAV)
        smp, rate = wavcheck.load_wav(WAV)
    except (ValueError, OSError) as e:
        check('the recording can be read', False, str(e))
        return
    say('recording: %.1f s, %d Hz, peak %d' % (secs, rate, peak))
    check('the recording is not empty', secs > 5 and peak > 500)
    for t, ln, pk, name, sc, n2, s2 in found:
        say('  %6.1f s  %4.1f s long  peak %5.0f  looks like %-22s (%.2f; next: %s %.2f)' % (t, ln, pk, name, sc, n2, s2))
    names = [f[3] for f in found]
    n = wavcheck.in_order(names, heard)
    # the provoked sounds must appear in this order (other sounds in between are fine: volume ticks, the key press sounds, ...)
    check('all %d provoked sounds were played, in order: %s' % (len(heard), ', '.join(heard)), n == len(heard), '(matched %d: found %s)' % (n, ', '.join(names)))
    check('the start-up melody was the first sound', bool(names) and names[0] == 'system-boot', '(first: %s)' % (names[0] if names else '-'))
    bad = []
    for t, ln, pk, name, sc, n2, s2 in found:
        lost = wavcheck.head_lost(smp, rate, t, os.path.join(wavcheck.THEME, name + '.wav'))
        say('  %-22s at %6.1f s: %3.0f ms of its beginning are missing' % (name, t, lost * 1000))
        if lost > 0.06 and name != 'audio-volume-change':
            bad.append('%s -%.0f ms' % (name, lost * 1000))
    check('no sound lost its beginning (the sound card was asleep before most of them)', not bad, ', '.join(bad))


# ------------------------------------------------------------------------------------------------ the test
try:
    say('== boot')
    check('boot and log in as root', d.boot())
    t0 = time.time()

    if 'devices' in STEPS:
        say('== devices')
        out = root('cat /proc/asound/cards; ls /dev/snd; aplay -l 2>&1 | head -n 8; arecord -l 2>&1 | head -n 8; ls -l /dev/snd/ | head -n 20')
        say(out)
        check('the kernel found the sound card', 'HDA' in out or 'Intel' in out)
        check('there are a playback and a capture device', re.search(r'pcmC\dD\dp', out) is not None and re.search(r'pcmC\dD\dc', out) is not None)
        check('alsa-utils see a playback and a capture card', re.search(r'PLAYBACK Hardware Devices \*+\s+card \d', out) is not None and
              re.search(r'CAPTURE Hardware Devices \*+\s+card \d', out) is not None)
        check('the sound devices belong to the group audio and the user is in it', out.count(' audio ') >= 3 and 'audio' in root('id -nG user'))
        check('ALSA UCM profiles are installed', root('ls /usr/share/alsa/ucm2/conf.d | wc -l').strip().isdigit() and
              int(root('ls /usr/share/alsa/ucm2/conf.d | wc -l').strip()) > 20)
        check('the sound theme is installed (18 sounds)', root('ls /usr/share/sounds/privos/stereo/*.wav | wc -l').strip() == '18')

    say('== desktop')
    # the summary and the help on the empty desktop stay off here: only the notification and the window may move in the pictures
    root("mkdir -p /home/user/.config/privos; echo '{\"showSummary\": false, \"showHelp\": false}' > /home/user/.config/privos/settings.json; "
         "chown -R user:user /home/user/.config/privos; cat /home/user/.config/privos/settings.json")
    d.start_desktop(wait=14)
    check('Hyprland and the shell are running', 'UP' in root("pgrep -u user -x Hyprland >/dev/null && pgrep -u user -x quickshell >/dev/null && echo UP || echo down"))
    check('hyprctl configerrors is empty (the animation profile and the new binds are fine)', 'no errors' in u('hyprctl configerrors').lower() or u('hyprctl configerrors').strip() == '',
          u('hyprctl configerrors')[:300])

    if 'server' in STEPS:
        say('== server')
        ready = ''
        for _ in range(30):
            ready = root('cat %s/privos-audio.ready 2>/dev/null' % RT).strip()
            if ready:
                break
            time.sleep(2)
        say('privos-audio.ready: %r after %.0f s' % (ready, time.time() - t0))
        for p in ('pipewire', 'wireplumber', 'pipewire-pulse'):
            check('%s is running' % p, root('pgrep -u user -x %s >/dev/null && echo yes || echo no' % p).strip() == 'yes')
        check('privos-audio found an output device and greeted', ready == 'sink')
        st = u('wpctl status')
        say(st[:1500])
        check('wpctl lists sinks and sources', 'Sinks:' in st and 'Sources:' in st and re.search(r'\d+\. \S', st) is not None)
        v, m = vol('get') or (None, None)
        say('speaker volume at first start: %s %s' % (v, m))
        check('the speakers are not muted and not blasting at the first start (1..80 %)', v is not None and m == 'on' and 1 <= v <= 80)
        mv = vol('mic')
        check('the microphone is not muted at the first start', mv is not None and mv[1] == 'on', str(mv))
        check('privos-volume lists output devices', bool(re.search(r'^\d+\t[01]\t\S', u('privos-volume devices sink'), re.M)), u('privos-volume devices sink'))
        check('privos-volume lists input devices', bool(re.search(r'^\d+\t[01]\t\S', u('privos-volume devices source'), re.M)), u('privos-volume devices source'))
        say(root("ps -u user -o rss,comm | grep -E 'pipewire|wireplumber' ; ps -o rss= -C pipewire,wireplumber,pipewire-pulse | awk '{s+=$1} END {print \"sound server RAM: \" int(s/1024) \" MB\"}'"))
        log = u('cat %s/privos-audio.log' % RT)
        check('the supervisor log shows no restarts', 'exited with' not in log, log[:300])
        say('log of the supervisor:\n' + log[:600])
        say(u("wpctl status | head -n 40 > /dev/null; privos-audio status | head -n 5"))
        # the start-up melody is the first sound in the recording
        heard.append('system-boot')
        time.sleep(6)

    if 'play' in STEPS:
        say('== play')
        t = time.time()
        out = u('privos-play -v 1.0 /usr/share/sounds/privos/stereo/dialog-error.wav; echo rc=$?')
        check('privos-play plays a file and exits 0 when it is done', 'rc=0' in out and time.time() - t < 12, out.strip()[:200])
        heard.append('dialog-error')
        time.sleep(2)
        check('privos-play refuses a file that is no sound (status 2 or 3)', re.search(r'rc=[23]', u('privos-play /etc/hostname; echo rc=$?')) is not None)
        check('privos-play refuses a missing file (status 2)', 'rc=2' in u('privos-play /nonexistent.wav; echo rc=$?'))
        check('privos-audio refuses an unknown sound name (status 2)', 'rc=2' in u('privos-audio play nosuchsound; echo rc=$?'))
        check('privos-audio refuses a path as a sound name', 'rc=2' in u('privos-audio play ../../../etc/passwd; echo rc=$?'))
        check('privos-audio list names 18 sounds', len(u('privos-audio list').split()) == 18)
        u('privos-audio play -f bell')
        heard.append('bell')
        time.sleep(2.5)
        u('echo \'{"sounds": false}\' > ~/.config/privos/settings.json 2>/dev/null || (mkdir -p ~/.config/privos && echo \'{"sounds": false}\' > ~/.config/privos/settings.json)')
        u('privos-audio play bell')
        time.sleep(2.5)                              # (not heard: system sounds are switched off)
        u('echo \'{}\' > ~/.config/privos/settings.json')
        time.sleep(0.5)

    if 'keys' in STEPS:
        say('== keys')
        v0, m0 = vol('get') or (0, '?')
        mon('sendkey volumeup')
        time.sleep(0.3)
        layers = u('hyprctl layers')                 # (the bar stays for 1.6 s, so ask at once)
        d.shot('osd-volume')
        v1, m1 = vol('get') or (0, '?')
        check('the volume-up key raises the volume by 5 points (%d -> %d)' % (v0, v1), v1 == min(100, v0 + 5), '')
        osd = u('cat %s/privos-osd' % RT).strip()
        check('the key left its message for the shell: %r' % osd, osd.startswith('volume %d ' % v1))
        check('the volume bar (privos-osd) is on screen', 'privos-osd' in layers, layers[-300:])
        expect_sound('audio-volume-change', 1.5)
        mon('sendkey volumedown')
        time.sleep(1.0)
        v2, _ = vol('get') or (0, '?')
        check('the volume-down key lowers it again (%d -> %d)' % (v1, v2), v2 == v0)
        heard.append('audio-volume-change')
        time.sleep(1.5)
        mon('sendkey audiomute')
        time.sleep(1.0)
        d.shot('osd-muted')
        check('the mute key mutes the speakers', (vol('get') or (0, '?'))[1] == 'muted')
        check('the volume bar shows "muted"', u('cat %s/privos-osd' % RT).strip().endswith(' true'))
        mon('sendkey audiomute')
        time.sleep(1.0)
        check('the mute key again un-mutes', (vol('get') or (0, '?'))[1] == 'on')
        heard.append('audio-volume-change')
        time.sleep(1.5)
        check('privos-volume set 50 sets the volume', (u('privos-volume set 50; privos-volume get').strip().split() or ['?'])[0] == '50')
        check('privos-volume refuses nonsense (status 2)', 'rc=2' in u('privos-volume set 500; echo rc=$?') and 'rc=2' in u('privos-volume set "1;touch /tmp/x"; echo rc=$?'))
        check('no file was created by an injected value', root('ls /tmp/x 2>&1').strip().endswith('No such file or directory'))
        u('privos-volume set %d' % v0)
        binds = u('hyprctl binds -j')
        for k in ('XF86AudioRaiseVolume', 'XF86AudioLowerVolume', 'XF86AudioMute', 'XF86AudioMicMute', 'XF86MonBrightnessUp'):
            check('the key %s is bound' % k, k in binds)

    if 'usb' in STEPS:
        say('== usb')
        mon('device_add usb-storage,drive=stick,id=stickdev,bus=xhci2.0')
        time.sleep(4)
        log = u('cat %s/privos-audio.log' % RT)
        check('a USB stick goes in: the supervisor chose device-added', 'device-added' in log, log[-300:])
        heard.append('device-added')
        time.sleep(2.5)
        mon('device_del stickdev')
        time.sleep(4)
        log = u('cat %s/privos-audio.log' % RT)
        check('the stick comes out: the supervisor chose device-removed', 'device-removed' in log, log[-300:])
        heard.append('device-removed')
        time.sleep(2.5)

    if 'notify' in STEPS:
        say('== notify')
        box = (880, 26, 1280, 240)                          # the top right corner below the bar, where the cards slide in
        mid, moved, settled, layers = [], False, False, ''
        for attempt in range(3):                            # (the moment is a matter of luck: ask again when no picture was in the middle)
            u('( sleep 0.5; busctl --user call org.freedesktop.Notifications /org/freedesktop/Notifications org.freedesktop.Notifications '
              'Notify susssasa{sv}i PrivOS 0 "" "Sound test %d" "A notification" 0 0 5000 ) >/dev/null 2>&1 &' % (attempt + 1))
            paths = burst('notify', 26)
            layers = u('hyprctl layers')
            heard.append('message-new-instant')
            first, last = paths[0], paths[-1]
            mid = [i for i in range(1, len(paths) - 1) if bbox(paths[i], first, box) and bbox(paths[i], last, box)]
            moved = bbox(first, last, box) is not None
            settled = bbox(paths[-2], last, box) is None
            say('attempt %d: %d of %d pictures show the card on its way in (numbers %s)' % (attempt + 1, len(mid), len(paths), mid[:8]))
            keep(paths, set(mid[:3]) | {0, len(paths) - 1})
            time.sleep(6.5)                                 # the card goes away again, the sound plays out
            if mid and moved:
                break
        check('the notification card slides in: pictures between "no card" and "settled card" were caught', len(mid) > 0)
        check('the corner was empty before, and the card has settled at the end', moved and settled)
        check('the notification card is a layer of the shell', 'privos-notifications' in layers)
        qe = qs_errors()
        check('no QML errors so far', not qe, '; '.join(qe))

    if 'lock' in STEPS:
        say('== lock')
        u('privos-shell lock')
        time.sleep(3)
        locked = lambda: u('%s ipc call lock isLocked' % QS).strip() == 'true'
        check('privos-shell lock locks the screen', locked())
        heard.append('screen-lock')
        time.sleep(2.0)
        d.shot('locked')
        d.vm.type(PW)
        d.vm.key('ret')
        time.sleep(3)
        check('the password unlocks it', not locked())
        heard.append('screen-unlock')
        time.sleep(2.0)
        u('privos-shell lock --quiet')                          # the lock before sleep makes no sound
        time.sleep(3)
        check('privos-shell lock --quiet locks as well', locked())
        time.sleep(2.0)
        d.vm.type(PW)
        d.vm.key('ret')
        time.sleep(3)
        check('and the password unlocks it', not locked())
        heard.append('screen-unlock')
        time.sleep(2.0)

    if 'mic' in STEPS:
        say('== mic')
        shot0 = d.shot('bar-mic-idle')                      # the bar while nobody records
        u('(privos-play --record 9 > /tmp/rec.out 2>&1; echo rc=$? >> /tmp/rec.out) >/dev/null 2>&1 &')
        time.sleep(2.5)
        running = root("grep -l 'state: RUNNING' /proc/asound/card*/pcm*c/sub*/status 2>/dev/null | head -n 1")
        check('while a program records, the sound card has a running capture stream', re.search(r'card\d+/pcm\d+c', running) is not None, running)
        time.sleep(4.0)                                     # (the bar asks every 4 seconds)
        shot1 = d.shot('bar-mic-in-use')
        r0, r1 = red_pixels(shot0, (900, 1, 1280, 21)), red_pixels(shot1, (900, 1, 1280, 21))
        check('the bar shows a red microphone while a program records (%d red pixels, %d before)' % (r1, r0), r1 >= 8 and r0 <= 2)
        time.sleep(4.5)
        rec = root('cat /tmp/rec.out')
        check('privos-play --record recorded and exited 0 (the microphone stream flows)', 'rc=0' in rec and re.search(r'^\d+\s*$', rec, re.M) is not None, rec[:200])
        time.sleep(2.5)
        check('after the recording no capture stream is left running (a few seconds later)', re.search(r'card\d+/pcm\d+c', root("grep -l 'state: RUNNING' /proc/asound/card*/pcm*c/sub*/status 2>/dev/null | head -n 1")) is None)
        u('privos-volume mic-mute')
        expect_sound('microphone-off', 2.2)
        check('the mic key mutes the microphone', (vol('mic') or (0, '?'))[1] == 'muted')
        d.shot('osd-mic-muted')
        u('privos-volume mic-mute')
        expect_sound('microphone-on', 2.2)
        check('and un-mutes it', (vol('mic') or (0, '?'))[1] == 'on')
        out = u('timeout 3 privos-play --level | head -n 5')
        check('the level meter prints "LEFT RIGHT" percent lines', re.search(r'^\d+ \d+\s*$', out, re.M) is not None, out[:100])

    if 'settings' in STEPS:
        say('== settings')
        u('%s ipc call settings open sound' % QS)
        time.sleep(3)
        d.shot('settings-sound')
        d.shot('settings-sound-2')
        qe = qs_errors()
        check('the Sound page shows without QML errors', not qe, '; '.join(qe))
        u('%s ipc call settings toggle' % QS)
        time.sleep(1)

    if 'anim' in STEPS:
        say('== anim')
        opt_json = u('hyprctl getoption animations:enabled -j')
        say(opt_json)
        check('animations are on by default on this machine (4 cores: "auto" is "full")', '"bool": true' in opt_json, opt_json[:100])
        for prof, want in (('off', 'false'), ('reduced', 'true'), ('full', 'true'), ('bogus', 'true')):
            u('hyprctl eval \'privos_animations("%s")\'' % prof)
            time.sleep(0.5)
            o = u('hyprctl getoption animations:enabled -j')
            check('privos_animations("%s") -> animations:enabled %s' % (prof, want), ('"bool": %s' % want) in o, o[:80])
        errs = u('hyprctl configerrors').strip()
        check('and no configuration errors after that', errs == '' or 'no errors' in errs.lower(), errs[:200])
        # the profiles really configure the compositor: `hyprctl animations` lists what is set
        for prof, want in (('full', True), ('reduced', True), ('off', None)):
            u('hyprctl eval \'privos_animations("%s")\'' % prof)
            time.sleep(0.5)
            o = u('hyprctl animations')
            if prof == 'full':
                say(o[:1800])
            check('profile "%s": hyprctl animations %s' % (prof, 'lists the PrivOS curve and the new window animation' if want else 'is not asked (animations are off)'),
                  want is None or ('privosOut' in o and 'windowsIn' in o), o[:100].replace('\n', ' '))

        # a new window: the pictures of its first seconds. The real animation takes a third of a second, too fast to catch in a VM,
        # so for this experiment the window animation is made 12 times slower (4 s); with the animations off it must not matter.
        box = (0, 24, 1280, 800)                            # everything below the bar
        from PIL import Image, ImageChops, ImageStat

        def change(a, b):
            """how different two pictures are in `box`: the mean absolute difference of their pixels (0 = alike)"""
            ia = Image.open(a).convert('RGB').crop(box).resize((160, 94))
            ib = Image.open(b).convert('RGB').crop(box).resize((160, 94))
            return sum(ImageStat.Stat(ImageChops.difference(ia, ib)).mean)

        res = {}
        for prof in ('off', 'full'):
            for attempt in range(2):
                u('hyprctl eval \'privos_animations("%s")\'' % prof)
                u('hyprctl eval \'hl.animation({ leaf = "windowsIn", enabled = true, speed = 40, bezier = "privosOut", style = "popin 88%" })\'')
                time.sleep(0.5)
                # the window is opened a moment AFTER this returns: the pictures start before it
                u("sh -c '(sleep %d; hyprctl dispatch \"hl.dsp.exec_cmd(\\\"foot -T animtest\\\")\") >/dev/null 2>&1 &'" % (2 + attempt * 2))
                paths = burst('win-%s%d-' % (prof, attempt + 1), 44, 0.12)
                diffs = [change(paths[0], ph) for ph in paths]
                final = max(diffs[-6:])
                frac = [x / final if final > 0.5 else 0.0 for x in diffs]
                started = next((i for i, f in enumerate(frac) if f > 0.05), None)
                middle = [i for i, f in enumerate(frac) if 0.12 < f < 0.88]
                # a new window fades in quickly, then grows to its size: what shows an animation is that the picture still changes
                # from one picture to the next AFTER the window was first seen (a window without animation never changes again)
                step = [change(paths[i - 1], paths[i]) for i in range(1, len(paths))]
                moving = [i for i in range((started or 0) + 1, len(paths)) if step[i - 1] > 0.002 * final] if started is not None and final > 0.5 else []
                say('%s (try %d): change vs the first picture, in percent of the last: %s' % (prof, attempt + 1, ' '.join('%d' % round(100 * f) for f in frac)))
                say('%s (try %d): the window starts to show in picture %s of %d, %d pictures show it half way, %d pictures after the first one still change' %
                    (prof, attempt + 1, started, len(paths), len(middle), len(moving)))
                res[prof] = (final > 0.5, started, middle, moving)
                keep(paths, {0, (started or 1), len(paths) // 2, len(paths) - 1} | set(middle[:2]))
                u('pkill -x foot')
                time.sleep(3.0)
                if started is not None and started >= 2:             # the first picture really was before the window
                    break
        check('a new window appears (animations off)', res['off'][0])
        check('animations off: the window is there at full strength at once (at most 2 pictures in between, none that keep changing)',
              len(res['off'][2]) <= 2 and len(res['off'][3]) <= 1, (res['off'][2][:8], res['off'][3][:8]))
        check('animations "full": the window comes in gradually (%d pictures keep changing after it appeared, 5 are enough)' % len(res['full'][3]),
              res['full'][0] and len(res['full'][3]) >= 5)
        u('hyprctl eval \'privos_animations("auto")\'')
        time.sleep(0.5)

    if 'shutdown' in STEPS:
        say('== shutdown')
        u('%s ipc call power toggle' % QS)
        time.sleep(1.5)
        d.shot('power-menu')
        check('the power menu is a layer of the shell', 'privos-power' in u('hyprctl layers'))
        mon('sendkey s')
        heard.append('desktop-logout')
        time.sleep(1.0)
        d.shot('goodbye')
        for _ in range(60):
            if d.vm.p.poll() is not None:
                break
            time.sleep(1)
        check('the machine powered off after the goodbye', d.vm.p.poll() is not None)
    d.close()
    time.sleep(1)
    analyse()
finally:
    try:
        d.close()
    except Exception:
        pass

say()
say('audiotest: %d problem(s)' % len(problems))
for p in problems:
    say('  - ' + p)
sys.exit(1 if problems else 0)
