#!/usr/bin/env python3
"""Test of the 16 and 24 bits per pixel framebuffer support of the start screen (fbui.ConvertedMap), on the host, without a VM.

The scenes of the start screen are drawn on a 32-bit FakeFB (the reference) and on surfaces whose map converts to RGB565, RGB555 (with a
transparency bit), BGR565, RGB888 and BGR888. The converted buffers must equal an independent pixel-by-pixel conversion of the
reference, bit for bit. Needs Pillow only for the optional picture of one converted scene.

    python3 -I tools/fbdepthtest.py [OUTDIR]"""
import array
import os
import random
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
UIDIR = os.path.normpath(os.path.join(HERE, '..', 'branding', 'ui'))
sys.path.insert(0, UIDIR)
import fbui                      # noqa: E402
fbui.DATA = os.path.join(UIDIR, 'data')
import start                     # noqa: E402

# name: (bytes per pixel, red (offset, length), green, blue, transparency)
FORMATS = {
    'RGB565': (2, (11, 5), (5, 6), (0, 5), (0, 0)),
    'BGR565': (2, (0, 5), (5, 6), (11, 5), (0, 0)),
    'ARGB1555': (2, (10, 5), (5, 5), (0, 5), (15, 1)),
    'RGB888': (3, (16, 8), (8, 8), (0, 8), (0, 0)),
    'BGR888': (3, (0, 8), (8, 8), (16, 8), (0, 0)),
}
problems = []


def check(ok, what, detail=''):
    print('  %s %s%s' % ('ok  ' if ok else 'FAIL', what, (' -- ' + detail) if (detail and not ok) else ''))
    if not ok:
        problems.append(what)


def reference_pixel(p, fmt):
    """One 32-bit pixel (B | G << 8 | R << 16 | X << 24) -> the framebuffer's bytes, by the book."""
    bpp, (ro, rl), (go, gl), (bo, bl), (to, tl) = fmt
    r, g, b = (p >> 16) & 255, (p >> 8) & 255, p & 255
    if bpp == 3:
        v = [0, 0, 0]
        v[bo // 8], v[go // 8], v[ro // 8] = b, g, r
        return bytes(v)
    v = ((r >> (8 - rl)) << ro) | ((g >> (8 - gl)) << go) | ((b >> (8 - bl)) << bo)
    if tl:
        v |= ((1 << tl) - 1) << to
    return bytes((v & 255, v >> 8))


class Conv(fbui.Surface):
    """A drawing surface on a converting map; `real` is the bytearray that plays the framebuffer (with padding at the end of each row)."""

    def __init__(self, w, h, font, fmt, pad=16):
        bpp, red, green, blue, transp = fmt
        self.w, self.h, self.stride, self.base, self.order = w, h, w * 4, 0, (0, 1, 2)
        self.rstride = w * bpp + pad
        self.real = bytearray(self.rstride * h)
        self.map = fbui.ConvertedMap(self.real, self.stride, self.rstride, bpp, (red, green, blue, transp))
        self.fmt = fmt
        self.init_draw(font)


def expected(ref, fmt):
    """The reference FakeFB converted pixel by pixel -> the bytes the converted surface must hold (padding stays zero)."""
    bpp = fmt[0]
    w, h = ref.w, ref.h
    rstride = w * bpp + 16
    out = bytearray(rstride * h)
    cache = {}
    for y in range(h):
        row = array.array('I')
        row.frombytes(bytes(ref.map[y * ref.stride:y * ref.stride + w * 4]))
        parts = []
        for p in row:
            p &= 0xFFFFFF
            e = cache.get(p)
            if e is None:
                e = cache[p] = reference_pixel(p, fmt)
            parts.append(e)
        out[y * rstride:y * rstride + w * bpp] = b''.join(parts)
    return out


def first_difference(a, b, rstride, bpp):
    for i in range(len(a)):
        if a[i] != b[i]:
            y, rem = divmod(i, rstride)
            return 'first difference at row %d, byte %d (pixel %d): %02x, wanted %02x' % (y, rem, rem // bpp, a[i], b[i])
    return ''


def scenes(ui, fb):
    """Draws the scenes of the start screen one after the other on fb and yields a name after each one."""
    start.Splash(ui).draw()
    yield 'splash'
    start.Welcome(ui).draw()
    yield 'welcome'
    pp = start.PasswordPage(ui, 'root')
    pp.f[0].value = 'hunter22'
    pp.draw()
    yield 'password'
    m = start.Menu(ui, 1)
    m.tor_at = time.time() + 999
    m.refresh_state = lambda: None
    m.mode, m.role = 'standalone', ''
    m.draw()
    yield 'menu'
    ui.message(ui.T('starting_private'))
    yield 'message'


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else None
    font = fbui.Font()

    print('== single rows against the by-the-book conversion (random pixels, odd start and length, rows that touch the edge)')
    rnd = random.Random(7)
    for name, fmt in FORMATS.items():
        w, h = 64, 6
        c = Conv(w, h, font, fmt)
        want = bytearray(len(c.real))
        ok = True
        for _ in range(300):
            y, x0 = rnd.randrange(h), rnd.randrange(w)
            n = rnd.randrange(1, w - x0 + 1)
            data = bytes(rnd.randrange(256) for _ in range(4 * n))
            o = y * c.stride + 4 * x0
            c.map[o:o + 4 * n] = data
            for i in range(n):
                p = int.from_bytes(data[4 * i:4 * i + 4], 'little') & 0xFFFFFF
                at = y * c.rstride + (x0 + i) * fmt[0]
                want[at:at + fmt[0]] = reference_pixel(p, fmt)
        check(c.real == want, '%s: 300 random row pieces' % name, first_difference(c.real, want, c.rstride, fmt[0]))
        # a write that runs over the end of a row goes on in the next one
        c2 = Conv(w, h, font, fmt)
        data = bytes(rnd.randrange(256) for _ in range(4 * 100))
        c2.map[4 * 50:4 * 150] = data                                          # starts in row 0 at pixel 50, ends in row 2
        want2 = bytearray(len(c2.real))
        for i in range(100):
            idx = 50 + i
            y, x = divmod(idx, w)
            p = int.from_bytes(data[4 * i:4 * i + 4], 'little') & 0xFFFFFF
            at = y * c2.rstride + x * fmt[0]
            want2[at:at + fmt[0]] = reference_pixel(p, fmt)
        check(c2.real == want2, '%s: a write over the end of a row' % name, first_difference(c2.real, want2, c2.rstride, fmt[0]))

    print('== the scenes of the start screen, 1024x768 and 1366x768')
    for (w, h) in ((1024, 768), (1366, 768)):
        ref = fbui.FakeFB(w, h, font)
        ref_ui = start.UI(ref, None, 'en')
        surfaces = {name: Conv(w, h, font, fmt) for name, fmt in FORMATS.items()}
        uis = {name: start.UI(s, None, 'en') for name, s in surfaces.items()}
        gens = {name: scenes(u, s) for (name, u), s in zip(uis.items(), surfaces.values())}
        ref_gen = scenes(ref_ui, ref)
        for scene in ref_gen:
            for name, fmt in FORMATS.items():
                got = next(gens[name])
                assert got == scene
                want = expected(ref, fmt)
                s = surfaces[name]
                check(s.real == want, '%dx%d %s: %s' % (w, h, name, scene), first_difference(s.real, want, s.rstride, fmt[0]))
        if out and w == 1024:
            try:
                from PIL import Image
                os.makedirs(out, exist_ok=True)
                s = surfaces['RGB565']
                rows = []
                for y in range(h):
                    row = bytes(s.real[y * s.rstride:y * s.rstride + w * 2])
                    px = bytearray()
                    for i in range(0, len(row), 2):
                        v = row[i] | row[i + 1] << 8
                        px += bytes((((v >> 11) & 31) << 3, ((v >> 5) & 63) << 2, (v & 31) << 3))
                    rows.append(bytes(px))
                Image.frombytes('RGB', (w, h), b''.join(rows)).save(os.path.join(out, 'menu-rgb565.png'))
                print('  picture: %s' % os.path.join(out, 'menu-rgb565.png'))
            except ImportError:
                print('  (no Pillow: no picture)')

    print('== speed: a full-screen clear at 1920x1080')
    for name in ('RGB565', 'RGB888'):
        s = Conv(1920, 1080, font, FORMATS[name])
        t = time.time()
        s.clear((13, 13, 16))
        dt = time.time() - t
        check(dt < 0.5, '%s: clearing the screen took %.0f ms' % (name, dt * 1000), 'more than 0.5 s')

    print('fbdepthtest: %d problem(s)' % len(problems))
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
