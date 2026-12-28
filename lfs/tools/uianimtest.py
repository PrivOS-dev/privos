#!/usr/bin/env python3
"""Test of the movements of the start screen on the host (no VM): the logo fades in, the cards come in one after the other, the
highlight glides from card to card - and none of it happens when the screen is slow or the kernel command line says privos.noanim.

    python3 -I tools/uianimtest.py

The start screen draws straight onto the framebuffer, so a "movement" is a series of frames that each differ a little from the one
before. The test draws the screens onto a fake framebuffer, takes a copy of it at every pause the code makes between two frames
(time.sleep is replaced) and checks: there are enough frames, each one differs from the one before, the series goes steadily
towards the picture where it ends, and the last frame is the settled screen. It also checks the two ways out: no frames at all with
animations off, and a screen on which the first frame takes too long switches them off by itself. Exit status 1 when a check fails."""
import os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
UIDIR = os.path.normpath(os.path.join(HERE, '..', 'branding', 'ui'))
sys.path.insert(0, UIDIR)
import fbui
fbui.DATA = os.path.join(UIDIR, 'data')
import start

problems = []
W, H = 1280, 800
fb = fbui.FakeFB(W, H, fbui.Font())
ui = start.UI(fb, None, 'en')
frames = []
real_sleep, real_time = time.sleep, time.time
clock = [None]                                  # None: the real clock; a list element when a slow screen is made up


def check(what, ok, extra=''):
    print('CHECK %-100s %s %s' % (what, 'OK' if ok else 'FAILED', extra), flush=True)
    if not ok:
        problems.append(what)


def snap(seconds=0):
    frames.append(bytes(fb.map))


def run(fn):
    del frames[:]
    time.sleep = snap
    try:
        fn()
    finally:
        time.sleep = real_sleep
    return list(frames)


def dist(a, b):
    """mean difference of two frames, sampled (0..255)"""
    return sum(abs(x - y) for x, y in zip(a[::61], b[::61])) / len(a[::61])


def steady(series, final, what, minimum, still=0):
    """enough frames, every one different from its predecessor (still: this many may repeat the one before, when an easing curve has
    arrived early), and the series approaches the final picture without turning back"""
    check('%s: at least %d frames (%d)' % (what, minimum, len(series)), len(series) >= minimum)
    if len(series) < 2:
        return
    steps = [dist(a, b) for a, b in zip(series, series[1:])]
    check('%s: every frame differs from the one before%s' % (what, ' (but %d)' % still if still else ''),
          sum(1 for s in steps if s <= 0.001) <= still, ['%.2f' % s for s in steps])
    to_end = [dist(f, final) for f in series]
    check('%s: the frames come steadily closer to the settled screen' % what, all(b <= a + 0.05 for a, b in zip(to_end, to_end[1:])),
          ['%.2f' % v for v in to_end])
    check('%s: the first frame is clearly not the settled screen' % what, to_end[0] > 0.2, '%.2f' % to_end[0])


def menu():
    m = start.Menu(ui, 0)
    m.tor_at = real_time() + 999                # no control socket on the host
    m.refresh_state = lambda: None
    m.mode = 'standalone'
    return m


try:
    print('== the logo fades in on the loading screen')
    ui.animate = True
    sp = start.Splash(ui)
    series = run(sp.draw)
    settled = bytes(fb.map)
    check('the animation stayed on (this host draws a frame fast enough)', ui.animate)
    steady(series, settled, 'logo fade-in', 10)
    levels = [sum(f[::997]) for f in series]
    check('the logo only gets brighter while it fades in', all(b >= a for a, b in zip(levels, levels[1:])))

    print('== the cards come in one after the other')
    ui.animate = True
    m = menu()
    series = run(m.draw)
    settled = bytes(fb.map)
    steady(series, settled, 'cards coming in', 8, still=2)
    m2 = menu()
    m2.entered = True
    m2.draw()
    check('after the entrance the screen is the same as a screen drawn without it', dist(bytes(fb.map), settled) < 0.01, '%.4f' % dist(bytes(fb.map), settled))

    print('== the highlight glides from one card to the next')
    m.sel = 0
    m.draw_card(0)
    m.draw_card(1)
    before = bytes(fb.map)
    m.sel = 1                                    # the key handler moves the selection first, then glides
    series = run(lambda: m.glide(0, 1))
    settled = bytes(fb.map)
    steady(series, settled, 'highlight glide', 4)
    check('the glide ends on a different screen than it began', dist(before, settled) > 0.05, '%.2f' % dist(before, settled))

    print('== animations off (privos.noanim)')
    ui.animate = False
    sp = start.Splash(ui)
    check('the loading screen draws without a single pause between frames', len(run(sp.draw)) == 0)
    m = menu()
    check('the menu draws without a single pause between frames', len(run(m.draw)) == 0)
    check('moving the highlight is a jump', len(run(lambda: m.glide(0, 1))) == 0)

    print('== a slow screen switches the movements off by itself')
    ui.animate = True
    clock[0] = 0.0
    slow_logo = ui.logo

    def slow(*a, **k):
        clock[0] += 0.3                          # every logo frame "takes" 0.3 s
        return slow_logo(*a, **k)

    ui.logo = slow
    time.time = lambda: clock[0]
    try:
        sp = start.Splash(ui)
        series = run(sp.draw)
    finally:
        time.time = real_time
        ui.logo = slow_logo
    check('the logo fade stops after the second frame and animations are off', ui.animate is False and len(series) <= 2, '%d frames, animate=%s' % (len(series), ui.animate))
finally:
    time.sleep = real_sleep
    time.time = real_time

print()
print('uianimtest: %d problem(s)' % len(problems))
for p in problems:
    print('  - ' + p)
sys.exit(1 if problems else 0)
