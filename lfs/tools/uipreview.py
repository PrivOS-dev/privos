#!/usr/bin/env python3
"""Renders the scenes of the PrivOS start screen to PNG files on a fake framebuffer - no VM needed.

    python3 -I tools/uipreview.py OUTDIR [WIDTHxHEIGHT] [de]

Fast loop for the layout: edit branding/ui/start.py, run this, look at the PNGs."""
import os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
UIDIR = os.path.normpath(os.path.join(HERE, '..', 'branding', 'ui'))
sys.path.insert(0, UIDIR)
import fbui
fbui.DATA = os.path.join(UIDIR, 'data')
import start


BAD = []


def check_corners(fb, menu, what):
    """Every card is a plain rectangle with a thin line: the corner pixel belongs to the line, the pixel next to it outside is the background."""
    img = fb.image()
    cw, ch, gap, x0, y0 = menu.geometry()
    for i in range(len(menu.entries)):
        x = x0 + i * (cw + gap)
        line = start.ACCENT if i == menu.sel else start.LINE
        for (px, py) in ((x, y0), (x + cw - 1, y0), (x, y0 + ch - 1), (x + cw - 1, y0 + ch - 1)):
            got, out = img.getpixel((px, py))[:3], img.getpixel((px + (-1 if px == x else 1), py))[:3]
            if got != line or out != start.BG:
                BAD.append('%s: card %d corner (%d,%d) is %s, outside %s' % (what, i, px, py, got, out))


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else '.'
    size = sys.argv[2] if len(sys.argv) > 2 and 'x' in sys.argv[2] else '1280x800'
    lang = 'de' if 'de' in sys.argv[2:] else 'en'
    w, h = (int(v) for v in size.split('x'))
    os.makedirs(out, exist_ok=True)
    font = fbui.Font()
    fb = fbui.FakeFB(w, h, font)
    ui = start.UI(fb, None, lang)

    def save(name):
        fb.image().save(os.path.join(out, '%s-%s-%dx%d.png' % (name, lang, w, h)))

    t = time.time()
    sp = start.Splash(ui)
    sp.draw()
    sp.tick()
    save('splash')
    print('splash drawn in %.2fs' % (time.time() - t))

    start.Welcome(ui).draw()
    save('welcome')

    pp = start.PasswordPage(ui, 'root')
    pp.draw()
    save('pw-empty')
    pp.f[0].value = 'hunter22'
    pp.f[1].value = 'hunt'
    pp.focus = 1
    pp.draw()
    save('pw-typing')
    pp.f[0].value = 'Correct-horse-battery-9'
    pp.f[1].value = ''
    pp.error = 'mismatch'
    pp.focus = 1
    pp.draw()
    save('pw-error')
    pu = start.PasswordPage(ui, 'user')
    pu.f[0].value = 'abc'
    pu.error = 'short'
    pu.draw()
    save('pw-user-short')

    start.Welcome(ui, 'done', 'done_a', '').draw()
    save('done')

    def menu(sel, mode='standalone'):
        m = start.Menu(ui, sel)
        m.tor_at = time.time() + 999            # no control socket on the host
        m.refresh_state = lambda: None
        m.mode = mode
        return m

    for sel in range(4):
        m = menu(sel)
        m.draw()
        save('menu-%d' % sel)
        check_corners(fb, m, 'menu-%d' % sel)
    for name, sel, mode in (('behind-gateway', 2, 'gateway'), ('private', 3, 'standalone')):
        m = menu(sel, mode)
        m.draw()
        save('menu-' + name)
        check_corners(fb, m, 'menu-' + name)

    a = start.Auth(ui, ui.T('auth_title'), ui.T('auth_sub'))
    a.field.value = 'secret'
    a.draw()
    save('auth')
    a.error = True
    a.field.value = ''
    a.draw()
    save('auth-wrong')
    start.Ask(ui, ui.T('ask_restart')).draw()
    save('ask')
    ui.message(ui.T('starting_private'))
    save('message')


if __name__ == '__main__':
    main()
    if BAD:
        print('\n'.join(BAD[:20]))
        print('CORNER CHECK FAILED (%d)' % len(BAD))
        sys.exit(1)
    print('corner check ok')
