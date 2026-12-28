#!/usr/bin/env python3
"""Settings test: boots a PrivOS TEST image (never the real privos.img!), starts the desktop and works through the Settings
window with real mouse clicks and keys: the window itself (floating, centred), every page, and what each page does to the
machine (Hyprland, files in ~/.config/privos, the shell). A second screen is made with a Hyprland "headless" output; monitors that
are plugged in and pulled out, and a second graphics card, are the subject of screenstest.py.

    python3 -u -I tools/settingstest.py IMAGE OUTDIR [--steps LIST]

  --steps LIST  comma separated: tour (open the window, every page), look, input, notify, privacy, wall, keys, lang, and with
                a second (headless) screen: display (scale, rotation, keep/revert, switch off), mirror, screens (keys, windows,
                bars, launcher and lock on two screens). Default: all of these.
Prints CHECK lines; the exit code is 1 when one failed. Screenshots (PNG) end up in OUTDIR.
"""
import json, os, re, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vmdesk import Desk, PW

args = sys.argv[1:]


def opt(name, default=None):
    return args[args.index(name) + 1] if name in args else default


IMG, OUT = args[0], args[1]
steps = opt('--steps', 'tour,look,input,notify,privacy,wall,keys,display,mirror,screens,lang').split(',')
os.makedirs(OUT, exist_ok=True)
d = Desk(IMG, OUT)
problems = []


def say(t=''):
    print(t, flush=True)


def check(what, ok, extra=''):
    say('CHECK %-70s %s %s' % (what, 'OK' if ok else 'FAILED', extra))
    if not ok:
        problems.append(what)


def u(script, show=False, timeout=60):
    return d.user(script, show=show, timeout=timeout)


def jq(script):
    """run a shell script as `user`, the last line of the output parsed as JSON"""
    out = u(script).strip().splitlines()
    for line in reversed(out):
        line = line.strip()
        if line[:1] in '[{':
            try:
                return json.loads(line)
            except ValueError:
                pass
    return None


PY_CLIENTS = ("hyprctl clients -j | python3 -c \"import json,sys; print(json.dumps([{'title': c['title'], 'at': c['at'], 'size': c['size'], "
              "'floating': c['floating'], 'monitor': c['monitor'], 'workspace': c['workspace']['id'], 'class': c['class']} for c in json.load(sys.stdin)]))\"")
PY_MONS = ("hyprctl monitors all -j | python3 -c \"import json,sys; print(json.dumps([{'name': m['name'], 'id': m['id'], 'x': m['x'], 'y': m['y'], "
           "'w': m['width'], 'h': m['height'], 'scale': m['scale'], 'transform': m['transform'], 'focused': m['focused'], 'disabled': m.get('disabled'), "
           "'mirrorOf': m.get('mirrorOf'), 'ws': (m.get('activeWorkspace') or {}).get('id'), 'rate': m['refreshRate']} for m in json.load(sys.stdin)]))\"")


def clients():
    return jq(PY_CLIENTS) or []


def monitors():
    return jq(PY_MONS) or []


def settings_window():
    for c in clients():
        if c['title'] == 'PrivOS Settings':
            return c
    return None


def layers():
    """{monitor: [namespaces]} of the layer surfaces (bars, overlays, wallpaper)"""
    out = jq("hyprctl layers -j | python3 -c \"import json,sys; j=json.load(sys.stdin); print(json.dumps({k: sorted(set(l['namespace'] for lv in v['levels'].values() for l in lv)) for k,v in j.items()}))\"")
    return out or {}


def bar_pixels(name, screen='Virtual-1'):
    """How many pixels of the thin grey letters there are where a screen has its bar: more than 60, or none (the lock screen)"""
    from PIL import Image
    m = next((m for m in monitors() if m['name'] == screen), None)
    if not m:
        return -1
    im = Image.open(d.grim(name, region='%d,%d %dx22' % (m['x'], m['y'], min(800, m['w'] / m['scale'], m['h'] / m['scale'])))).convert('L')
    return sum(v > 40 for v in im.tobytes())


X = None            # the name of the second screen (a Hyprland headless output)


def ensure_headless():
    global X
    extra = [m['name'] for m in monitors() if m['name'].startswith('HEADLESS')]
    if not extra:
        u('hyprctl output create headless'); time.sleep(4)
        extra = [m['name'] for m in monitors() if m['name'].startswith('HEADLESS')]
    X = extra[0] if extra else None
    return X


def cursor():
    out = u('hyprctl cursorpos')
    m = re.search(r'^\s*(-?\d+),\s*(-?\d+)\s*$', out, re.M)
    return (int(m.group(1)), int(m.group(2))) if m else None


def click(x, y, what=''):
    ok = d.vm.click_at(x, y, cursor)
    say('click %s at %s %s' % (what, (x, y), 'ok' if ok else 'NOT REACHED'))
    return ok


def wheel(x, y, dz):
    """dz > 0: scroll the content DOWN by that many notches (QEMU's dz has the opposite sign: +1 is a wheel turned up)"""
    d.vm.move_to(x, y, cursor)
    for _ in range(abs(dz)):
        d.vm.monitor('mouse_move 0 0 %d' % (-1 if dz > 0 else 1), 0.15)
    time.sleep(0.5)


def key(k):
    d.vm.key(k)
    time.sleep(0.6)


def shot(name):
    return d.shot(name)


def file_text(path):
    return u("cat '%s' 2>/dev/null" % path)


def prefs():
    try:
        return json.loads(file_text('/home/user/.config/privos/settings.json'))
    except ValueError:
        return {}


def getopt(name):
    return u('hyprctl getoption %s' % name)


def restart_shell(extra_env=''):
    """the shell with its log in /tmp/qs.log (to look for QML errors)"""
    u('pkill -u user -x quickshell; sleep 1; echo killed')
    d.put('/tmp/qsrun.sh', ('. /tmp/qsenv\ncd /home/user\n%s\nexport QT_QUICK_BACKEND=software\nexec quickshell -p /usr/share/privos/shell > /tmp/qs.log 2>&1\n' % extra_env).encode(), '755')
    d.run("su user -c 'nohup sh /tmp/qsrun.sh >/dev/null 2>&1 &'; sleep 5; pgrep -u user -x quickshell | head -3", show=False)


QS_ERR = "ERROR|TypeError|ReferenceError|Cannot read|Unable to assign|is not a type|is not defined|Binding loop"


def qs_errors():
    # (the lock screen's "Relaying pam message: ... error: 0" lines are information, not errors)
    out = d.run("grep -iE '%s' /tmp/qs.log | grep -vc 'Relaying pam message'; true" % QS_ERR, show=False)
    m = re.search(r'^\d+$', out, re.M)
    return int(m.group(0)) if m else -1


def open_settings(page=None):
    u('privos-shell settings %s' % (page or ''))
    time.sleep(2.5)
    return settings_window()


def close_settings():
    if settings_window():
        u('privos-shell settings')
        time.sleep(1.5)


# the sidebar: 13 pages, the first entry's centre is 71 px below the top of the window, one entry every 38 px
PAGES = ['display', 'sound', 'power', 'appearance', 'input', 'notify', 'privacy', 'network', 'vpn', 'language', 'updates', 'system', 'shortcuts']


def page_click(win, name):
    i = PAGES.index(name)
    click(win['at'][0] + 100, win['at'][1] + 71 + 38 * i, 'page ' + name)
    time.sleep(0.8)


try:
    say('boot: %s' % d.boot())
    d.start_desktop(wait=16)
    restart_shell()
    say('quickshell: ' + d.run("pgrep -u user -x quickshell | wc -l", show=False).strip().splitlines()[-1])
    mons = monitors()
    say('monitors: %s' % mons)
    check('the shell loaded (one quickshell, no "Failed to load")', 'Failed to load' not in d.run('cat /tmp/qs.log', show=False))

    if 'tour' in steps:
        say('\n=== tour: the window and every page')
        win = open_settings()
        check('the Settings window exists', win is not None, str(win))
        if win:
            check('it floats', win['floating'] is True)
            m = mons[0]
            cx, cy = win['at'][0] + win['size'][0] / 2, win['at'][1] + win['size'][1] / 2
            check('it is centred on the screen', abs(cx - (m['x'] + m['w'] / 2)) < 40 and abs(cy - (m['y'] + m['h'] / 2)) < 60, 'centre (%d,%d) screen %dx%d' % (cx, cy, m['w'], m['h']))
            check('it fits on the screen', win['size'][0] <= m['w'] and win['size'][1] <= m['h'], str(win['size']))
            shot('tour-0-open')
            for i, p in enumerate(PAGES):
                page_click(win, p)
                shot('tour-%d-%s' % (i + 1, p))
            check('no QML errors while all pages were shown', qs_errors() == 0, '(%d)' % qs_errors())
            if qs_errors():
                say(d.run("grep -iE '%s' /tmp/qs.log | grep -v 'Relaying pam message' | head -20 | cut -c1-240" % QS_ERR, show=False))
            key('esc')
            check('Escape closes the window', settings_window() is None)
        # the key and the launcher entry
        u('privos-shell settings'); time.sleep(2)
        check('privos-shell settings opens it again', settings_window() is not None)
        u('privos-shell settings'); time.sleep(1.5)
        check('and a second call closes it (toggle)', settings_window() is None)

    if 'look' in steps:
        say('\n=== look: Appearance')
        win = open_settings('appearance')
        if win:
            ox, oy = win['at']
            shot('look-0')
            # accent colour: the 2nd swatch (blue)
            click(ox + 775, oy + 331, 'accent blue')
            time.sleep(3)
            check('accent saved', prefs().get('accent') == '#4c8dff', str(prefs().get('accent')))
            lua = file_text('/home/user/.config/privos/hypr-user.lua')
            check('hypr-user.lua written with the colour', '4c8dffee' in lua)
            errs = u('hyprctl configerrors').strip()
            check('Hyprland has no config errors', errs == '' or 'no errors' in errs.lower(), errs[:300])
            check('Hyprland uses the new border colour', 'ee4c8dff' in getopt('general:col.active_border').lower(), getopt('general:col.active_border').replace('\n', ' '))
            shot('look-1-blue')
            # gap slider: middle of the track
            click(ox + 814, oy + 431, 'gap slider')
            time.sleep(3)
            gi = prefs().get('gapsIn')
            check('gap between windows changed', isinstance(gi, (int, float)) and 6 <= gi <= 14, str(gi))
            check('Hyprland has the gap', isinstance(gi, (int, float)) and ('data: %d %d' % (gi, gi)) in getopt('general:gaps_in'), getopt('general:gaps_in').replace('\n', ' '))
            # animations on
            wheel(ox + 700, oy + 400, 6)
            shot('look-2-scrolled')
        close_settings()

    if 'input' in steps:
        say('\n=== input: keyboard and mouse')
        win = open_settings('input')
        if win:
            ox, oy = win['at']
            shot('input-0')
            click(ox + 936, oy + 601, 'natural scrolling')
            time.sleep(3)
            check('natural scrolling saved', prefs().get('naturalScroll') is True, str(prefs().get('naturalScroll')))
            check('Hyprland has natural scrolling', 'true' in getopt('input:natural_scroll'), getopt('input:natural_scroll').replace('\n', ' '))
            # and off again at once: with natural scrolling the wheel of the test machine would turn the other way for every later step
            click(ox + 936, oy + 601, 'natural scrolling, off again')
            time.sleep(3)
            check('natural scrolling off again', prefs().get('naturalScroll') is False, str(prefs().get('naturalScroll')))
            check('and Hyprland has it off', 'false' in getopt('input:natural_scroll'), getopt('input:natural_scroll').replace('\n', ' '))
            click(ox + 868, oy + 246, 'caps lock key dropdown')
            shot('input-1-caps-open')
            click(ox + 868, oy + 311, 'acts as escape')
            time.sleep(3)
            check('caps option saved', prefs().get('kbCaps') == 'caps:escape', str(prefs().get('kbCaps')))
            check('Hyprland has the keyboard option', 'caps:escape' in getopt('input:kb_options'), getopt('input:kb_options').replace('\n', ' '))
            click(ox + 838, oy + 146, 'add a layout')
            shot('input-2-layouts-open')
            click(ox + 800, oy + 295, 'German')
            time.sleep(3)
            check('layouts saved: us + de', [l.get('layout') for l in prefs().get('kbLayouts', [])] == ['us', 'de'], str(prefs().get('kbLayouts')))
            check('Hyprland has both layouts', 'us,de' in getopt('input:kb_layout'), getopt('input:kb_layout').replace('\n', ' '))
            check('and the key that switches them', 'grp:alt_shift_toggle' in getopt('input:kb_options'), getopt('input:kb_options').replace('\n', ' '))
            errs = u('hyprctl configerrors').strip()
            check('Hyprland has no config errors', errs == '' or 'no errors' in errs.lower(), errs[:300])
            shot('input-3-after')
            key('alt-shift')
            kb = jq("hyprctl devices -j | python3 -c \"import json,sys; print(json.dumps([k['active_keymap'] for k in json.load(sys.stdin)['keyboards']]))\"") or []
            check('Alt+Shift switches to German', any('German' in k for k in kb), str(kb))
            key('alt-shift')
        close_settings()

    if 'notify' in steps:
        say('\n=== notifications')
        win = open_settings('notify')
        if win:
            ox, oy = win['at']
            click(ox + 928, oy + 166, 'Test button')
            time.sleep(1.5)
            shown = u("hyprctl layers -j | grep -c privos-notifications; true").strip().splitlines()[-1]
            check('the test notification shows up', shown not in ('0', ''), shown)
            shot('notify-0-popup')
            time.sleep(8)
            click(ox + 936, oy + 119, 'do not disturb')
            time.sleep(1)
            check('do not disturb saved', prefs().get('dnd') is True, str(prefs().get('dnd')))
            click(ox + 928, oy + 166, 'Test button')
            time.sleep(1.5)
            shown = u("hyprctl layers -j | grep -c privos-notifications; true").strip().splitlines()[-1]
            check('with do not disturb nothing shows up', shown in ('0', ''), shown)
            shot('notify-1-dnd')
            click(ox + 936, oy + 119, 'do not disturb off')
            time.sleep(1)
        close_settings()

    if 'privacy' in steps:
        say('\n=== privacy: auto-lock')
        win = open_settings('privacy')
        if win:
            ox, oy = win['at']
            click(ox + 868, oy + 126, 'idle dropdown')
            shot('privacy-0-open')
            click(ox + 868, oy + 191, '1 minute')
            time.sleep(1.5)
            check('auto-lock saved: 1 minute', prefs().get('autolock') == 1, str(prefs().get('autolock')))
        close_settings()
        say('waiting 70 s without input ...')
        time.sleep(70)
        shot('privacy-1-locked')
        locked = bar_pixels('privacy-1-grim')
        check('after 70 s without input the screen is locked (no bar on it)', locked == 0, 'light pixels where it was: %d' % locked)
        # unlock with the throwaway password of the test image
        d.vm.type(PW); key('ret'); time.sleep(3)
        shot('privacy-2-unlocked')
        back = bar_pixels('privacy-2-grim')
        check('the password unlocks it (the bar is back)', back > 60, 'light pixels in the bar: %d' % back)

    if 'wall' in steps:
        say('\n=== wallpaper')
        u('mkdir -p ~/Pictures; cp /usr/share/backgrounds/privos/gateway.png ~/Pictures/test-wall.png')
        win = open_settings('appearance')
        if win:
            ox, oy = win['at']
            shot('wall-0')
            click(ox + 470, oy + 166, 'second tile')
            time.sleep(3)
            wp = file_text('/home/user/.config/privos/wallpaper')
            check('wallpaper file has the picture', wp.startswith('/home/user/Pictures/test-wall.png'), wp.replace('\n', ' | '))
            sw = u('pgrep -a swaybg').strip()
            check('swaybg runs with the picture', 'test-wall.png' in sw and '-m fill' in sw, sw)
            click(ox + 798, oy + 230, 'stretch')
            time.sleep(3)
            sw = u('pgrep -a swaybg').strip()
            check('and with the new mode', '-m stretch' in sw, sw)
            shot('wall-1-stretch')
            click(ox + 328, oy + 166, 'default tile')
            time.sleep(3)
            sw = u('pgrep -a swaybg').strip()
            check('back to the default picture', 'default.png' in sw, sw)
            check('exactly one swaybg', len([l for l in sw.splitlines() if 'swaybg' in l]) == 1, sw)
        close_settings()

    if 'keys' in steps:
        say('\n=== keys')
        key('meta_l-comma'); time.sleep(2)
        check('Super+comma opens the Settings', settings_window() is not None)
        key('esc')
        check('Escape closes it', settings_window() is None)

    if 'display' in steps:
        say('\n=== display: two screens (a headless output)')
        ensure_headless()
        mons = monitors()
        say('monitors: %s' % mons)
        check('two monitors', len(mons) == 2)
        lay = layers()
        say('layers: %s' % lay)
        check('every screen has a bar', all('privos-bar' in v for v in lay.values()) and len(lay) == 2)
        check('and a wallpaper', all('wallpaper' in v for v in lay.values()))
        win = open_settings('display')
        check('the Settings window is on the focused screen', win is not None and win['monitor'] == 0, str(win))
        if win:
            ox, oy = win['at']
            shot('disp-0')
            click(ox + 437, oy + 421, 'chip: 2nd screen')
            shot('disp-1-chip2')
            click(ox + 536, oy + 421, 'identify')
            time.sleep(1)
            lay = layers()
            check('Identify shows a number on every screen', sum('privos-identify' in v for v in lay.values()) == 2, str(lay))
            shot('disp-2-identify')
            time.sleep(4.5)
            lay = layers()
            check('and it goes away by itself', sum('privos-identify' in v for v in lay.values()) == 0, str(lay))

            def scale_of(name):
                for m in monitors():
                    if m['name'] == name:
                        return m['scale']
                return None

            def confirm_count():
                return sum('privos-display-confirm' in v for v in layers().values())

            # screen 2 to 150 %: tried live, "keep?" on every screen, Esc goes back, nothing was saved
            click(ox + 802, oy + 593, 'scale 150 %')
            shot('disp-3-scale-footer')
            click(ox + 282, oy + 652, 'Apply')
            time.sleep(3)
            # the question gives up after 15 s and every look into the VM costs a second or two (more on a busy host): one look each,
            # then answer; with a look more than this, Esc came after the countdown and closed the Settings window instead
            mons, lay, pf = monitors(), layers(), prefs()
            sc = next((m['scale'] for m in mons if m['name'] == X), None)
            check('the new scale is tried live', abs((sc or 0) - 1.5) < 0.01, str(sc))
            check('"Keep these settings?" is on every screen', sum('privos-display-confirm' in v for v in lay.values()) == 2, str(lay))
            check('nothing is saved before the answer', 'monitors' not in pf, str(pf.get('monitors')))
            shot('disp-4-confirm')
            key('esc')
            time.sleep(3)
            check('Esc goes back', abs((scale_of(X) or 0) - 1.0) < 0.01, str(scale_of(X)))
            check('and the question is gone', confirm_count() == 0)
            check('and still nothing was saved', 'monitors' not in prefs(), str(prefs().get('monitors')))
            shot('disp-5-back')

            # again, and keep it with Enter
            click(ox + 802, oy + 593, 'scale 150 %')
            click(ox + 282, oy + 652, 'Apply')
            time.sleep(3)
            key('ret')
            time.sleep(3)
            check('Enter keeps it: scale 1.5', abs((scale_of(X) or 0) - 1.5) < 0.01, str(scale_of(X)))
            check('and the question is gone', confirm_count() == 0)
            mcfg = prefs().get('monitors') or {}
            check('the choice is saved for both screens', set(mcfg.keys()) == {'Virtual-1', X}, str(mcfg))
            lua = file_text('/home/user/.config/privos/hypr-user.lua')
            check('hypr-user.lua has the monitor lines', X in lua and 'scale = 1.5' in lua, lua[:300].replace('\n', ' | '))
            errs = u('hyprctl configerrors').strip()
            check('no config errors', errs == '' or 'no errors' in errs.lower(), errs[:300])
            u('hyprctl reload'); time.sleep(4)
            check('after a reload of Hyprland the scale is still 1.5', abs((scale_of(X) or 0) - 1.5) < 0.01, str(scale_of(X)))
            check('and the screens stay where they were', [(m['name'], m['x'], m['y']) for m in monitors()] == [('Virtual-1', 0, 0), (X, 1280, 0)], str(monitors()))

            # nobody answers: back by itself after 15 s
            click(ox + 924, oy + 593, 'scale 200 %')
            click(ox + 282, oy + 652, 'Apply')
            time.sleep(3)
            check('200 % is tried live', abs((scale_of(X) or 0) - 2.0) < 0.01, str(scale_of(X)))
            time.sleep(15)
            check('nobody answered: back to 1.5 after the countdown', abs((scale_of(X) or 0) - 1.5) < 0.01, str(scale_of(X)))
            check('and the question is gone', confirm_count() == 0)
            check('and the saved scale is still 1.5', ((prefs().get('monitors') or {}).get(X) or {}).get('scale') == 1.5)
            shot('disp-5b-after-timeout')
            # the footer still offers the unanswered change: "Reset" throws it away (and the footer goes, so the rows below show again)
            click(ox + 358, oy + 652, 'Reset')
            time.sleep(1.5)
            shot('disp-5c-after-reset')

            # rotation of screen 2: 90 degrees, kept
            click(ox + 826, oy + 644, 'rotate 90')
            click(ox + 282, oy + 652, 'Apply')
            time.sleep(3)
            key('ret'); time.sleep(3)
            m2 = [m for m in monitors() if m['name'] == X][0]
            check('screen 2 is rotated by 90 degrees (and the scale is still 1.5)', m2['transform'] == 1 and abs(m2['scale'] - 1.5) < 0.01, str(m2))
            shot('disp-5d-rotated')
            click(ox + 785, oy + 644, 'rotate 0')
            click(ox + 282, oy + 652, 'Apply')
            time.sleep(3)
            key('ret'); time.sleep(3)
            m2 = [m for m in monitors() if m['name'] == X][0]
            check('and back to 0', m2['transform'] == 0, str(m2))

            # switch screen 2 off and on again
            click(ox + 936, oy + 460, 'use this screen: off')
            click(ox + 282, oy + 652, 'Apply')
            time.sleep(3)
            key('ret'); time.sleep(3)
            m2 = [m for m in monitors() if m['name'] == X][0]
            check('screen 2 is switched off', m2['disabled'] is True, str(m2))
            lay = layers()
            check('and its bar is gone, the other screen keeps its bar', X not in lay and 'privos-bar' in lay.get('Virtual-1', []), str(lay))
            shot('disp-6-off')
            click(ox + 936, oy + 460, 'use this screen: on')
            click(ox + 282, oy + 652, 'Apply')
            time.sleep(3)
            key('ret'); time.sleep(4)
            m2 = [m for m in monitors() if m['name'] == X][0]
            check('screen 2 is back, where it was, with its scale', m2['disabled'] is False and (m2['x'], m2['y']) == (1280, 0) and abs(m2['scale'] - 1.5) < 0.01, str(m2))
            lay = layers()
            check('with a bar again', 'privos-bar' in lay.get(X, []), str(lay))
        close_settings()

    if 'mirror' in steps:
        say('\n=== mirror: screen 2 shows what screen 1 shows')
        ensure_headless()
        win = open_settings('display')
        check('Settings opened', win is not None)
        if win:
            ox, oy = win['at']
            click(ox + 437, oy + 421, 'chip: 2nd screen')
            wheel(ox + 700, oy + 400, 10)
            row = oy + 294                              # (at the end of the page: below it are the night light and the graphics card)
            shot('mirror-0-scrolled')
            click(ox + 868, row, 'mirror: open the list')
            time.sleep(1)
            shot('mirror-1-list')
            click(ox + 820, row + 63, 'mirror: Virtual-1')
            time.sleep(1)
            shot('mirror-2-picked')
            click(ox + 282, oy + 652, 'Apply')
            time.sleep(3)
            shot('mirror-3-confirm')
            key('ret'); time.sleep(4)
            shot('mirror-4-kept')
            m2 = [m for m in monitors() if m['name'] == X]
            say('monitor after: %s' % m2)
            check('screen 2 mirrors screen 1 (hyprctl gives the id of the mirrored one)', bool(m2) and str(m2[0]['mirrorOf']) == '0', str(m2))
            mcfg = (prefs().get('monitors') or {}).get(X) or {}
            check('saved as a mirror', mcfg.get('mirror') == 'Virtual-1', str(mcfg))
            lua = file_text('/home/user/.config/privos/hypr-user.lua')
            check('hypr-user.lua says mirror', 'mirror = "Virtual-1"' in lua, lua[:400].replace('\n', ' | '))
            errs = u('hyprctl configerrors').strip()
            check('no config errors', errs == '' or 'no errors' in errs.lower(), errs[:300])
            wheel(ox + 700, oy + 400, 10)
            shot('mirror-5-after-keep')
            # and back to "Off": screen 2 returns to its place on the right
            click(ox + 868, row, 'mirror: open the list')
            time.sleep(1)
            click(ox + 820, row + 34, 'mirror: Off')
            time.sleep(1)
            click(ox + 282, oy + 652, 'Apply')
            time.sleep(3)
            key('ret'); time.sleep(4)
            shot('mirror-6-off-again')
            m2 = [m for m in monitors() if m['name'] == X]
            check('screen 2 shows its own picture again', bool(m2) and str(m2[0]['mirrorOf']) == 'none', str(m2))
            check('and stands where it stood (to the right of screen 1)', bool(m2) and (m2[0]['x'], m2[0]['y']) == (1280, 0), str(m2))
            check('and nothing is left of the mirror in the saved settings', ((prefs().get('monitors') or {}).get(X) or {}).get('mirror') == '', str((prefs().get('monitors') or {}).get(X)))
        close_settings()

    if 'screens' in steps:
        say('\n=== screens: keys, windows, bars (a headless output)')
        ensure_headless()
        mons = monitors()
        check('two monitors', len(mons) == 2, str([m['name'] for m in mons]))
        focused = lambda: [m['name'] for m in monitors() if m['focused']]
        check('screen 1 has the focus', focused() == ['Virtual-1'], str(focused()))
        key('meta_l-ctrl-right')
        check('Super+Ctrl+Right focuses the next screen', focused() == [X], str(focused()))
        key('meta_l-ctrl-left')
        check('Super+Ctrl+Left goes back', focused() == ['Virtual-1'], str(focused()))
        u("hyprctl dispatch 'hl.dsp.exec_cmd(\"foot -T onwin\")'"); time.sleep(5)
        cl = [c for c in clients() if c['title'] == 'onwin']
        check('a window opens on screen 1', len(cl) == 1 and cl[0]['monitor'] == 0, str(cl))
        key('meta_l-ctrl-shift-right'); time.sleep(1.5)
        cl = [c for c in clients() if c['title'] == 'onwin']
        check('Super+Ctrl+Shift+Right takes it to screen 2', len(cl) == 1 and cl[0]['monitor'] == 1, str(cl))
        check('and the focus goes with it', focused() == [X], str(focused()))
        shot('screens-0-screen1')
        try:
            p = d.grim('screens-1-screen2', output=X, scale=0.4)
            say('screen 2: %s %d' % (p, os.path.getsize(p)))
        except Exception as e:
            say('grim failed: %s' % e)
        # the launcher comes up on the screen that has the focus
        u('privos-shell launcher'); time.sleep(2)
        lay = layers()
        check('the launcher is on the focused screen (2) only', 'privos-launcher' in lay.get(X, []) and 'privos-launcher' not in lay.get('Virtual-1', []), str(lay))
        u('privos-shell launcher'); time.sleep(1.5)
        # the lock covers every screen (nothing of the desktop may show on the other one)
        before = {n: bar_pixels('unlocked-' + n, n) for n in ('Virtual-1', X)}
        say('light pixels in the bars before the lock: %s' % before)
        check('both screens show their bar before the lock', all(v > 60 for v in before.values()), str(before))
        u('privos-shell lock'); time.sleep(3)
        after = {n: bar_pixels('locked-' + n, n) for n in ('Virtual-1', X)}
        say('light pixels there while locked: %s' % after)
        check('the lock covers both screens (no bar, no desktop on either)', all(v == 0 for v in after.values()), str(after))
        d.vm.type(PW); key('ret'); time.sleep(3)
        again = {n: bar_pixels('unlocked2-' + n, n) for n in ('Virtual-1', X)}
        check('after the password both screens show the desktop again', all(v > 60 for v in again.values()), str(again))
        # a screen goes away
        u('hyprctl output remove %s' % X); time.sleep(4)
        mons = monitors()
        check('screen 2 removed: one monitor', len(mons) == 1, str([m['name'] for m in mons]))
        check('the shell is still there (one process, bar on screen 1)', u('pgrep -u user -x quickshell | wc -l').strip().splitlines()[-1] == '1' and 'privos-bar' in layers().get('Virtual-1', []))
        cl = [c for c in clients() if c['title'] == 'onwin']
        check('the window moved to the remaining screen', len(cl) == 1 and cl[0]['monitor'] == 0, str(cl))
        check('no QML errors', qs_errors() == 0, '(%d)' % qs_errors())
        if qs_errors():
            say(d.run("grep -iE '%s' /tmp/qs.log | grep -v 'Relaying pam message' | head -20 | cut -c1-240" % QS_ERR, show=False))

    if 'lang' in steps:
        say('\n=== language and time zone')
        pid0 = u('pgrep -u user -x quickshell | head -1').strip().splitlines()[-1]
        win = open_settings('language')
        if win:
            ox, oy = win['at']
            click(ox + 918, oy + 127, 'Deutsch')
            time.sleep(8)
            pid1 = u('pgrep -u user -x quickshell | head -1').strip().splitlines()[-1]
            check('the shell restarted', pid1 != pid0 and pid1.isdigit(), '%s -> %s' % (pid0, pid1))
            n = u('pgrep -u user -x quickshell | wc -l').strip().splitlines()[-1]
            check('and there is exactly one shell', n == '1', n)
            lc = file_text('/home/user/.config/locale.conf')
            check('locale.conf says German', 'de' in lc, lc.replace('\n', ' '))
            env = u("tr '\\0' '\\n' < /proc/%s/environ | grep '^LANG='" % pid1)
            check('the new shell runs with LANG=de', 'de_DE' in env, env.strip())
            shot('lang-0-german-bar')
            win = open_settings('language')
            if win:
                shot('lang-1-german-page')
                # the Time zone card is the last one, below the Clock and the Automatic clock cards and out of view: scroll to the end of
                # the page, where it always sits at the same place (search field and list near the bottom edge of the window)
                wheel(ox + 700, oy + 400, 40)
                shot('lang-1b-scrolled')
                click(ox + 838, oy + 570, 'time zone search')
                d.vm.type('Berlin'); time.sleep(1)
                click(ox + 838, oy + 613, 'time zone list')
                shot('lang-2-list')
                click(ox + 838, oy + 650, 'Europe/Berlin')
                time.sleep(8)
                tz = file_text('/home/user/.config/privos/timezone').strip()
                check('timezone file', tz == 'Europe/Berlin', tz)
                pid2 = u('pgrep -u user -x quickshell | head -1').strip().splitlines()[-1]
                env = u("tr '\\0' '\\n' < /proc/%s/environ | grep '^TZ='" % pid2)
                check('the shell has TZ=Europe/Berlin', 'Europe/Berlin' in env, env.strip())
                shot('lang-3-berlin-bar')

finally:
    say('\nproblems: %s' % problems)
    d.close()
sys.exit(1 if problems else 0)
