#!/usr/bin/env python3
"""Small things of the desktop on the real system (QEMU, real keys and a real mouse), on a disposable copy of an image:

    python3 -u -I tools/extrastest.py IMAGE OUTDIR [lock,shot,music,night]

  lock   the app lock: a locked app is not drawn before the PIN is right, not from the launcher, not from a key, not after a new start of the window
         manager's settings; it is locked again with the screen, by hand, and when its last window is closed; the brake for wrong PINs; Files
  shot   Print, a rectangle with the mouse, the card, the editor: a black bar, "Save", the clipboard
  music  a player in the bar, the media keys, no title of a locked app
  night  the night light: warmer colours on the screen, and back

The logic of all this is tested on the host (logictest.py, shellpreview.py); here is the question whether Hyprland, the shell and the programs fit together.
Hermetic: QEMU "restrict=on"."""
import json, os, re, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from vmdesk import Desk, PW
from PIL import Image, ImageChops, ImageStat
import theme

IMG, OUT = sys.argv[1], sys.argv[2]
STEPS = sys.argv[3].split(',') if len(sys.argv) > 3 else ['lock', 'shot', 'music', 'night']
PIN = '2468'
results = []


def check(name, cond, extra=''):
    results.append((name, bool(cond)))
    print(('PASS  ' if cond else 'FAIL  ') + name + ('' if cond or extra == '' else '   [%s]' % str(extra)[:700]), flush=True)
    return bool(cond)


d = Desk(IMG, OUT, mem='2560M', cpus=4, vga='std', nics=['-nic', 'user,model=virtio-net-pci,restrict=on'])
d.log = False


def ask_json(cmd, default):
    out = d.user("echo JSON:$(%s 2>&1 | tr -d '\\n')" % cmd, show=False).replace('\r', '').replace('\n', '')
    try:
        return json.JSONDecoder().raw_decode(out[out.index('JSON:') + 5:].lstrip())[0]
    except ValueError:
        return default


def windows(cls):
    """[(workspace, title)] of the windows of a class"""
    return [(c['workspace']['name'], c['title']) for c in ask_json('hyprctl clients -j', []) if (c.get('class') or '').lower() == cls]


def state():
    return ask_json('quickshell -p /usr/share/privos/shell ipc --any-display call applock state', {})


def cursor():
    m = re.search(r'(-?\d+), *(-?\d+)', d.user('hyprctl cursorpos', show=False))
    return (int(m.group(1)), int(m.group(2))) if m else None


def until(fn, secs=12, every=0.7):
    t = time.time()
    while time.time() - t < secs:
        r = fn()
        if r:
            return r
        time.sleep(every)
    return fn()


def settings(**kw):
    """the shell reads this file when it starts"""
    d.run('install -d -o user -g user /home/user/.config /home/user/.config/privos', show=False)
    d.put('/home/user/.config/privos/settings.json', json.dumps(kw))
    d.run('chown user:user /home/user/.config/privos/settings.json', show=False)


def desktop(on=True):
    d.run('pkill -TERM -u user -x Hyprland; sleep 3; pkill -u user -x quickshell; pkill -u user -x kitty; echo ended', 30, show=False)
    if on:
        d.start_desktop(wait=10)


def pin(text):
    d.vm.type(text)
    d.vm.key('ret')
    time.sleep(1.8)                                  # (the check of a PIN is slow on purpose)


def differs(a, b, box=None):
    a, b = Image.open(a).convert('RGB'), Image.open(b).convert('RGB')
    if box:
        a, b = a.crop(box), b.crop(box)
    return sum(1 for v in ImageChops.difference(a, b).convert('L').tobytes() if v > 24)


# ================================================================================================================== the app lock
def lock():
    settings(lockedApps=['kitty', 'privos-files'], appLockAfter=5)
    out = d.run("printf '%s\\n' | su - user -c 'privos-pin set'; echo rc=$?; stat -c %%a:%%U /home/user/.config/privos/app-pin; cut -c1-7 /home/user/.config/privos/app-pin; "
                "printf '1111\\n' | su - user -c 'privos-pin check'; echo wrong=$?; printf '%s\\n' | su - user -c 'privos-pin check'; echo right=$?" % (PIN, PIN), show=False)
    check('PIN: stored as a fingerprint that only the user can read; a wrong one is refused', all(w in out for w in ('rc=0', '600:user', 'scrypt ', 'wrong=1', 'right=0')), out)
    desktop()
    s = until(lambda: state().get('active') and state(), 20)
    check('the lock is on: nothing is open', s and s['ids'] == ['kitty', 'privos-files'] and s['open'] == [] and s['asking'] == '', s)
    before = d.shot('lock-0-desktop')
    # ---- a key starts the app past the launcher: the window manager's half has to catch it
    d.vm.key('meta_l-ret')
    until(lambda: windows('kitty') and state().get('asking') == 'kitty', 25)
    time.sleep(1)
    p = d.shot('lock-1-question')
    w = windows('kitty')
    check('Super+Enter: the terminal runs, its window is on the hidden workspace, the PIN is asked', len(w) == 1 and w[0][0] == 'special:privoslock' and state().get('asking') == 'kitty', (w, state()))
    group = d.run("cat /proc/$(pgrep -u user -x kitty | head -n 1)/cgroup", show=False)
    check('... and it has a group of its own', re.search(r'/privosapps\.slice/app-kitty-[0-9a-f]{8}\.scope', group), group)
    pin('1111')
    check('a wrong PIN: it stays hidden, and that is said in red', windows('kitty')[0][0] == 'special:privoslock' and state().get('asking') == 'kitty'
          and theme_pixels(d.shot('lock-2-wrong'), (460, 400, 820, 480), 'red') > 12)
    pin(PIN)
    w = until(lambda: [x for x in windows('kitty') if x[0] == '1'])
    s = state()
    check('the right PIN: the window is there', w and s['open'] == ['kitty'] and s['asking'] == '', (w, s))
    time.sleep(1.5)
    d.vm.type('touch typed-here')
    d.vm.key('ret')
    time.sleep(1)
    open_ = d.shot('lock-3-open')
    check('... and has the keyboard', 'typed-here' in d.run('ls /home/user', show=False))
    d.vm.key('meta_l-ret')
    w = until(lambda: len(windows('kitty')) == 2 and windows('kitty'))
    check('a second window of the open app: no question', w and all(x[0] == '1' for x in w) and state().get('asking') == '', w)
    # ---- locked by hand
    d.user('quickshell -p /usr/share/privos/shell ipc --any-display call applock lock', show=False)
    w = until(lambda: windows('kitty') and all(x[0] == 'special:privoslock' for x in windows('kitty')) and windows('kitty'))
    time.sleep(1)
    p = d.shot('lock-4-locked')
    s = state()
    check('locked again: both windows are gone from the screen, the shell knows that there are two', w and len(w) == 2 and s['windows'] == {'kitty': 2} and s['open'] == [], (w, s))
    same = differs(before, p, (0, 60, 900, 780))
    check('... the screen shows the empty desktop', same < 1500, '%d pixels differ' % same)
    # ---- ways around it
    d.user("hyprctl dispatch 'hl.dsp.workspace.toggle_special(\"privoslock\")'; sleep 1", show=False)
    mon = ask_json('hyprctl monitors -j', [{}])[0]
    p = d.shot('lock-5-special')
    check('opening the hidden workspace: it closes at once', (mon.get('specialWorkspace') or {}).get('name') in ('', None) and differs(before, p, (0, 60, 640, 780)) < 1500, mon.get('specialWorkspace'))
    d.user("hyprctl eval 'for _, w in ipairs(hl.get_windows()) do hl.dispatch(hl.dsp.window.move({ workspace = \"1\", follow = true, window = w })) end'; sleep 1", show=False)
    w = windows('kitty')
    check('moving a hidden window to the desktop: it goes back, and the PIN is asked', all(x[0] == 'special:privoslock' for x in w) and state().get('asking') == 'kitty', (w, state()))
    d.vm.key('esc')
    time.sleep(0.7)
    check('Escape: no question any more, still hidden', state().get('asking') == '' and all(x[0] == 'special:privoslock' for x in windows('kitty')))
    d.user('hyprctl reload; sleep 3', show=False)
    d.vm.key('meta_l-ret')
    w = until(lambda: len(windows('kitty')) == 3 and windows('kitty'), 20)
    time.sleep(1.5)
    w = windows('kitty')
    check('the window manager has read its settings again: the lock still holds, for new windows, too', len(w) == 3 and all(x[0] == 'special:privoslock' for x in w), w)
    pin(PIN)
    w = until(lambda: len([x for x in windows('kitty') if x[0] == '1']) == 3 and windows('kitty'))
    check('the right PIN: all of them come back to where they were', w, windows('kitty'))
    # ---- with the screen
    d.vm.key('meta_l-l')
    until(lambda: all(x[0] == 'special:privoslock' for x in windows('kitty')))
    w = windows('kitty')
    d.shot('lock-6-screen')
    check('the screen is locked: the app, too', all(x[0] == 'special:privoslock' for x in w) and state().get('open') == [], (w, state()))
    d.vm.type(PW, fast=True)
    d.vm.key('ret')
    time.sleep(4)
    p = d.shot('lock-7-after-screen')
    check('the screen is open again, the app is not', differs(before, p, (0, 60, 640, 780)) < 1500 and state().get('open') == [], state())
    # ---- the password of the account instead
    d.user('quickshell -p /usr/share/privos/shell ipc --any-display call applock ask kitty', show=False)
    time.sleep(1)
    d.vm.click_at(640, link_y(d.shot('lock-8-ask')), cursor)
    time.sleep(0.5)
    d.shot('lock-9-password')
    d.vm.type(PW, fast=True)
    d.vm.key('ret')
    w = until(lambda: len([x for x in windows('kitty') if x[0] == '1']) == 3 and windows('kitty'), 10)
    check('the password of the account works instead of the PIN', w, (windows('kitty'), state()))
    # ---- the last window is closed
    for _ in range(3):
        d.vm.key('meta_l-q')
        time.sleep(1)
    until(lambda: not windows('kitty'), 6)
    s = until(lambda: state().get('open') == [] and state(), 60, 3)
    check('its last window is closed: a moment later it is locked', s and not windows('kitty'), (s, windows('kitty')))
    # ---- the launcher asks before the app starts
    d.vm.key('meta_l-spc')
    time.sleep(2)
    d.vm.type('kitty')
    time.sleep(1.5)
    d.shot('lock-10-launcher')
    d.vm.key('ret')
    time.sleep(2)
    n = d.run('pgrep -c -u user -x kitty; echo end', show=False).split()[0]
    check('from the launcher: the PIN is asked before the app starts', state().get('asking') == 'kitty' and n == '0', (state(), n))
    # ---- the brake
    for i in range(5):
        pin('000%d' % i)
        time.sleep(0.3)
    p = d.shot('lock-11-brake')
    pin(PIN)
    check('five wrong ones: a pause; not even the right one works', state().get('asking') == 'kitty' and state().get('open') == [], state())
    time.sleep(31)
    pin(PIN)
    w = until(lambda: windows('kitty'), 15)
    check('half a minute later it does, and the app starts', w and w[0][0] == '1', (w, state()))
    d.vm.key('meta_l-q')
    time.sleep(1)
    # ---- Files belongs to the shell itself
    d.vm.key('meta_l-e')
    time.sleep(2.5)
    s, w = state(), [c['title'] for c in ask_json('hyprctl clients -j', [])]
    check('Files: the PIN is asked, its window does not open', s.get('asking') == 'privos-files' and 'PrivOS Files' not in w, (s, w))
    pin(PIN)
    w = until(lambda: 'PrivOS Files' in [c['title'] for c in ask_json('hyprctl clients -j', [])], 15)
    d.shot('lock-12-files')
    check('... and opens with it', w)
    d.user('quickshell -p /usr/share/privos/shell ipc --any-display call applock lock; sleep 1', show=False)
    check('... and is closed when the lock closes', 'PrivOS Files' not in [c['title'] for c in ask_json('hyprctl clients -j', [])])


def theme_pixels(png, box, name):
    """pixels of a thin text in one of the colours of the shell"""
    c, b = theme.rgb(name), Image.open(png).convert('RGB').crop(box).tobytes()
    return sum(1 for i in range(0, len(b), 3) if max(b[i:i + 3]) > 90 and all(abs(b[i + k] / max(b[i:i + 3]) - c[k] / max(c)) < 0.12 for k in range(3)))


def link_y(png):
    """the line "Forgot the PIN?" is the last one in the card: the lowest row of text above the card's lower edge"""
    im = Image.open(png).convert('L')
    rows = [y for y in range(400, 700) if sum(1 for x in range(480, 800) if im.getpixel((x, y)) > 60) > 8]
    return rows[-1] - 26 if rows and sum(1 for x in range(480, 800) if im.getpixel((x, rows[-1])) > 40) > 250 else (rows[-1] - 4 if rows else 488)


# ================================================================================================================== screenshots
def drag(x1, y1, x2, y2):
    d.vm.move_to(x1, y1, cursor)
    d.vm.monitor('mouse_button 1', 0.3)
    d.vm.move_to(x2, y2, cursor)
    a = cursor()
    d.vm.monitor('mouse_button 0', 0.8)
    return a


def shot():
    settings()
    desktop()
    d.run('rm -rf /home/user/Pictures; echo gone', show=False)
    d.vm.move_to(620, 300, cursor)
    d.vm.key('print')
    time.sleep(2)
    end = drag(620, 300, 1020, 600)                                           # (ends near the place where the card comes up)
    files = until(lambda: d.run('ls /home/user/Pictures 2>/dev/null', show=False).split(), 10)
    if not check('Print and a rectangle with the mouse: a picture in Pictures', files and len(files) == 1 and re.match(r'screenshot-\d{4}-\d\d-\d\d-\d{6}\.png$', files[0]), (files, end)):
        d.shot('shot-failed')
        return
    d.vm.move_to(1140, 680, cursor)                                           # onto the card: it goes by itself after eight seconds, but not under the pointer
    path = '/home/user/Pictures/' + files[0]
    data = d.get(path)
    open(os.path.join(OUT, 'shot-0-first.png'), 'wb').write(data)
    im = Image.open(os.path.join(OUT, 'shot-0-first.png')).convert('RGB')
    check('... as big as the rectangle', abs(im.width - 400) <= 8 and abs(im.height - 300) <= 8, im.size)
    time.sleep(1)
    p = d.shot('shot-1-card')
    layers = json.dumps(ask_json('hyprctl layers -j', {}))
    m = re.search(r'\{[^{}]*"namespace": "privos-shot"[^{}]*\}', layers)
    if not check('the card is there', m, layers[:300]):
        return
    c = json.loads(m.group(0))
    d.vm.click_at(c['x'] + 40, c['y'] + c['h'] - 26, cursor)                  # "Edit"
    win = until(lambda: next((w for w in ask_json('hyprctl clients -j', []) if w['title'] == 'PrivOS Screenshot'), None), 10)
    if not check('"Edit" opens the editor', win):
        d.shot('shot-no-editor')
        return
    time.sleep(1.5)
    d.vm.move_to(win['at'][0] + 60, win['at'][1] + win['size'][1] - 12, cursor)
    x, y = win['at'][0] + win['size'][0] // 2, win['at'][1] + 45 + (win['size'][1] - 90) // 2
    drag(x - 60, y - 30, x + 60, y + 30)
    time.sleep(0.6)
    d.shot('shot-2-editor')
    d.vm.key('ctrl-c')
    time.sleep(2)
    out = d.user('wl-paste --list-types; wl-paste -t image/png | head -c 8 | od -An -tx1', show=False)
    check('Ctrl+C: the edited picture is in the clipboard', 'image/png' in out and '89 50 4e 47' in out, out)
    d.vm.key('ctrl-s')
    until(lambda: not [w for w in ask_json('hyprctl clients -j', []) if w['title'] == 'PrivOS Screenshot'], 8)
    data2 = d.get(path)
    open(os.path.join(OUT, 'shot-3-saved.png'), 'wb').write(data2)
    im2 = Image.open(os.path.join(OUT, 'shot-3-saved.png')).convert('RGB')
    left = d.run('ls /home/user/Pictures', show=False).split()
    box = (im2.width // 2 - 20, im2.height // 2 - 10, im2.width // 2 + 20, im2.height // 2 + 10)
    changed = ImageChops.difference(im, im2).getbbox() if im.size == im2.size else 'another size'
    check('Ctrl+S: the same size, a black bar in the middle and nothing else changed, one file', im2.size == im.size and not any(im2.crop(box).tobytes()) and changed and changed != 'another size'
          and changed[2] - changed[0] < 180 and changed[3] - changed[1] < 110 and len(left) == 1, (im2.size, changed, left))
    d.vm.key('shift-print')
    files = until(lambda: len(d.run('ls /home/user/Pictures', show=False).split()) == 2, 10)
    new = [f for f in d.run('ls -t /home/user/Pictures', show=False).split()][0]
    size = d.user("python3 -I -c 'import struct; print(struct.unpack(\">II\", open(\"/home/user/Pictures/%s\", \"rb\").read(24)[16:]))'" % new, show=False)
    check('Shift+Print: all of the screen', files and '(1280, 800)' in size, (new, size))


# ================================================================================================================== music
def music():
    settings(lockedApps=['kitty'])
    d.run("printf '%s\\n' | su - user -c 'privos-pin set'" % PIN, show=False)
    desktop()
    for f in ('minibus.py', 'fakeplayer.py'):
        d.put('/tmp/' + f, open(os.path.join(HERE, f), encoding='utf-8').read())
    before = d.shot('music-0')
    bar = (640, 0, 1280, 22)
    d.user('rm -f /tmp/player.log; (setsid python3 -I /tmp/fakeplayer.py "Example Player" "A Song of the Test" "Somebody" 200 10 log=/tmp/player.log > /tmp/player.out 2>&1 &); sleep 3', show=False)
    p = d.shot('music-1-bar')
    check('a program plays: the bar shows it', differs(before, p, bar) > 60, differs(before, p, bar))

    def orders():
        return d.run('cat /tmp/player.log 2>/dev/null; echo end', show=False).replace('\r', '').split()[:-1]
    d.vm.key('audionext')
    a = until(lambda: 'Next' in ' '.join(orders()), 6)
    d.vm.key('audioprev')
    b = until(lambda: 'Previous' in ' '.join(orders()), 6)
    d.vm.key('audioplay')
    c = until(lambda: 'Pause' in ' '.join(orders()), 6)
    check('the media keys: next, back, pause', a and b and c, orders())
    d.user('privos-shell music show; sleep 1', show=False)
    p2 = d.shot('music-2-card')
    check('the card opens', differs(p, p2, (900, 24, 1280, 400)) > 2000, differs(p, p2, (900, 24, 1280, 400)))
    d.vm.key('esc')
    d.user('pkill -f /tmp/fakeplayer.py; sleep 1.5; echo gone', show=False)
    p = d.shot('music-3-gone')
    check('the program has ended: the bar is as before', differs(before, p, (640, 0, 895, 22)) < 40, differs(before, p, (640, 0, 895, 22)))          # (further right the memory in use changes)
    # a locked app that plays: its name says what it is, its title nothing
    d.user('(setsid python3 -I /tmp/fakeplayer.py "kitty" "SECRET TITLE" "Nobody" 200 10 > /tmp/player.out 2>&1 &); sleep 3', show=False)
    d.user('privos-shell music show; sleep 1', show=False)
    d.shot('music-4-locked')
    d.user('pkill -f /tmp/fakeplayer.py; echo gone', show=False)


# ================================================================================================================== the night light
def night():
    settings()
    desktop()
    box = (0, 60, 1280, 780)
    cold = ImageStat.Stat(Image.open(d.shot('night-0')).convert('RGB').crop(box)).mean
    settings(nightMode='always', nightWarmth=100)
    desktop()
    time.sleep(4)
    warm = ImageStat.Stat(Image.open(d.shot('night-1-warm')).convert('RGB').crop(box)).mean
    out = d.run('pgrep -a privos-nightlig; ls -la /run/user/1000/ | grep -i night; echo end', show=False)
    check('the night light is on: the program runs, the screen is warmer (less blue, the red stays)', 'privos-nightlight' in out and warm[2] < cold[2] * 0.75 and warm[0] > cold[0] * 0.9, (cold, warm, out))
    settings()
    desktop()
    time.sleep(3)
    back = ImageStat.Stat(Image.open(d.shot('night-2-off')).convert('RGB').crop(box)).mean
    check('off: the colours are the old ones, the program is gone', all(abs(a - b) < 1.5 for a, b in zip(back, cold)) and 'privos-nightlight' not in d.run('pgrep -a privos-nightlig; echo end', show=False), (cold, back))


try:
    check('boot', d.boot())
    d.run('echo "root:%s" | chpasswd' % PW, show=False)
    for step in STEPS:
        print('\n===== %s' % step, flush=True)
        {'lock': lock, 'shot': shot, 'music': music, 'night': night}[step]()
        out = d.run("strings /run/user/1000/quickshell/by-id/*/log.qslog 2>/dev/null | grep -E 'WARN|ERROR|FATAL|Error' | grep -v -E 'Blackholed|Hyprland' | sort | uniq -c | tail -n 8 | cut -c1-240; echo end-of-log", show=False)
        check('%s: the shell has nothing to complain about' % step, not re.search(r'\.qml|TypeError|ReferenceError', out), out)
finally:
    d.close()

bad = [n for n, c in results if not c]
print('\nextrastest: %d checks, %d failed%s' % (len(results), len(bad), (':\n  - ' + '\n  - '.join(bad)) if bad else ''))
sys.exit(1 if bad else 0)
