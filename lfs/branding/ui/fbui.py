"""fbui - a small framebuffer UI toolkit for the PrivOS start screen (splash, first-start setup, menu).

Standard library only. Everything is drawn with slice assignments into the mmap of /dev/fb0 (32 bits per pixel; framebuffers with
16 or 24 bits per pixel get the rows converted on the way, see ConvertedMap), text is blended with bytes.translate() from pre-rendered
glyph masks (see assets/make-ui-assets.py), so Python stays fast enough for animation. The same drawing code runs on a FakeFB (a
bytearray) for previews on the build host.
"""
import fcntl, mmap, os, select, signal, struct, termios, tty, zlib

DATA = '/usr/share/privos/ui'


def rgb(h):
    h = h.lstrip('#')
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


class Unsupported(Exception):
    pass


# --------------------------------------------------------------------------------------------------- glyph atlas
class Font:
    """Anti-aliased glyph masks of JetBrains Mono (regular and bold, several sizes) and the icons."""

    def __init__(self, path=None):
        raw = zlib.decompress(open(path or DATA + '/glyphs.bin', 'rb').read())
        if raw[:4] != b'PGL2':
            raise Unsupported('glyphs.bin')
        n, name_len = struct.unpack_from('<HH', raw, 4)
        pos = 8
        names = raw[pos:pos + name_len].decode()
        pos += name_len
        self.icons = {k: int(v) for k, v in (ln.split('=') for ln in names.split('\n') if ln)}
        self.dir = {}
        for _ in range(n):
            kind, px, asc, desc, ng, off, ln = struct.unpack_from('<HHHHHII', raw, pos)
            pos += 18
            self.dir[(kind, px)] = (asc, desc, ng, off, ln)
        self.raw, self.base = raw, pos
        self.tables, self.rendered = {}, {}

    def sizes(self, kind):
        return sorted(px for k, px in self.dir if k == kind)

    def pick(self, kind, px):
        """The available size nearest to px."""
        return min(self.sizes(kind), key=lambda s: abs(s - px))

    def table(self, kind, px):
        t = self.tables.get((kind, px))
        if t is None:
            asc, desc, ng, off, ln = self.dir[(kind, px)]
            pos, g = self.base + off, {}
            for _ in range(ng):
                cp, xo, yo, w, h, adv = struct.unpack_from('<IhhHHI', self.raw, pos)
                pos += 16
                g[cp] = (xo, yo, w, h, adv, self.raw[pos:pos + w * h])
                pos += w * h
            t = self.tables[(kind, px)] = (asc, desc, g)
        return t

    def render(self, s, px, bold=False):
        """-> (w, h, mask) of the string s: one byte (0..255 coverage) per pixel, rows of width w."""
        px = self.pick(1 if bold else 0, px)
        key = (s, px, bold)
        r = self.rendered.get(key)
        if r is not None:
            return r
        asc, desc, g = self.table(1 if bold else 0, px)
        x64, items = 0, []
        for ch in s:
            e = g.get(ord(ch)) or g.get(63)
            items.append((x64, e))
            x64 += e[4]
        minx, maxx = 0, (x64 + 63) >> 6
        for xp, (xo, yo, w, h, adv, mask) in items:
            gx = ((xp + 32) >> 6) + xo
            minx, maxx = min(minx, gx), max(maxx, gx + w)
        ox, W, H = -minx, maxx - minx, asc + desc
        line = bytearray(W * H)
        for xp, (xo, yo, w, h, adv, mask) in items:
            if not w:
                continue
            gx, gy = ((xp + 32) >> 6) + xo + ox, asc + yo
            for row in range(h):
                o = (gy + row) * W + gx
                line[o:o + w] = mask[row * w:(row + 1) * w]
        r = self.rendered[key] = (W, H, bytes(line))
        return r

    def icon(self, name, px):
        """-> (w, h, mask) of an icon, at the available size nearest to px."""
        px = self.pick(2, px)
        asc, desc, g = self.table(2, px)
        xo, yo, w, h, adv, mask = g[self.icons[name]]
        return (w, h, mask)


# --------------------------------------------------------------------------------------------------- drawing
class Surface:
    """Drawing on a 32 bits per pixel buffer: .map (mmap or bytearray), .stride, .w, .h, .base, .order (byte
    positions of blue, green, red). The subclasses FB (real) and FakeFB (preview) set those up."""

    def init_draw(self, font):
        self.font = font
        self._tabs, self._blends, self._corners = {}, {}, {}

    def alive(self):
        """False when the screen under us was replaced (see FB.alive); a preview buffer never is."""
        return True

    # colours: (r, g, b) tuples; pixel bytes in the buffer's own order
    def px(self, c):
        p = bytearray(4)
        p[self.order[0]], p[self.order[1]], p[self.order[2]] = c[2], c[1], c[0]
        spare = ({0, 1, 2, 3} - set(self.order)).pop()
        p[spare] = 255
        return bytes(p)

    def faded(self, data, bg, alpha):
        """Image rows (in this buffer's byte order) blended towards the colour bg: alpha 1 = the image, 0 = only bg."""
        a = int(max(0.0, min(1.0, alpha)) * 256)
        out = bytearray(data)
        for pos, c in zip(self.order, (bg[2], bg[1], bg[0])):            # byte positions of B, G, R; bg is (r, g, b)
            table = bytes(c + (((v - c) * a) >> 8) for v in range(256))
            out[pos::4] = bytes(out[pos::4]).translate(table)
        return bytes(out)

    def swizzle(self, bgrx):
        """Rows in the canonical order B, G, R, X (the data files) -> this buffer's order."""
        if self.order == (0, 1, 2):
            return bgrx
        out = bytearray(len(bgrx))
        out[self.order[0]::4] = bgrx[0::4]
        out[self.order[1]::4] = bgrx[1::4]
        out[self.order[2]::4] = bgrx[2::4]
        spare = ({0, 1, 2, 3} - set(self.order)).pop()
        out[spare::4] = b'\xff' * (len(bgrx) // 4)
        return bytes(out)

    def rect(self, x, y, w, h, c):
        x0, x1, y0, y1 = max(x, 0), min(x + w, self.w), max(y, 0), min(y + h, self.h)
        if x1 <= x0 or y1 <= y0:
            return
        row, n, m, s = self.px(c) * (x1 - x0), 4 * (x1 - x0), self.map, self.stride
        for yy in range(y0, y1):
            o = self.base + yy * s + 4 * x0
            m[o:o + n] = row

    def blit(self, x, y, w, h, data):
        """data: h rows of w pixels in this buffer's byte order."""
        x0, x1, y0, y1 = max(x, 0), min(x + w, self.w), max(y, 0), min(y + h, self.h)
        if x1 <= x0 or y1 <= y0:
            return
        m, s, n = self.map, self.stride, 4 * (x1 - x0)
        for yy in range(y0, y1):
            src = ((yy - y) * w + (x0 - x)) * 4
            o = self.base + yy * s + 4 * x0
            m[o:o + n] = data[src:src + n]

    def tables(self, fg, bg):
        k = (fg, bg)
        t = self._tabs.get(k)
        if t is None:
            t = self._tabs[k] = tuple(bytes(bg[i] + (fg[i] - bg[i]) * v // 255 for v in range(256)) for i in (2, 1, 0))
        return t

    def blend(self, mask, fg, bg):
        """A coverage mask -> pixels: fg where the mask is 255, bg where it is 0."""
        n = len(mask)
        tb, tg, tr = self.tables(fg, bg)
        out = bytearray(4 * n)
        out[self.order[0]::4] = mask.translate(tb)
        out[self.order[1]::4] = mask.translate(tg)
        out[self.order[2]::4] = mask.translate(tr)
        spare = ({0, 1, 2, 3} - set(self.order)).pop()
        out[spare::4] = b'\xff' * n
        return bytes(out)

    # ---- text
    def measure(self, s, px, bold=False):
        w, h, _ = self.font.render(s, px, bold)
        return w, h

    def text(self, x, y, s, px, fg, bg, bold=False, anchor='l'):
        """Draws s with its top at y; anchor 'l', 'c' or 'r' says what x means. Returns the width."""
        if not s:
            return 0
        w, h, mask = self.font.render(s, px, bold)
        if anchor == 'c':
            x -= w // 2
        elif anchor == 'r':
            x -= w
        key = (s, px, bold, fg, bg)
        data = self._blends.get(key)
        if data is None:
            data = self._blends[key] = self.blend(mask, fg, bg)
        self.blit(x, y, w, h, data)
        return w

    def icon(self, name, x, y, px, fg, bg, anchor='c'):
        """Draws an icon with its centre (anchor 'c') or top-left corner at (x, y)."""
        w, h, mask = self.font.icon(name, px)
        if anchor == 'c':
            x, y = x - w // 2, y - h // 2
        self.blit(x, y, w, h, self.blend(mask, fg, bg))

    # ---- rounded rectangles
    def _corner_masks(self, r):
        ss = 4
        cov = bytearray(r * r)
        for j in range(r):
            for i in range(r):
                n = 0
                for sj in range(ss):
                    for si in range(ss):
                        dx, dy = r - (i + (si + .5) / ss), r - (j + (sj + .5) / ss)
                        if dx * dx + dy * dy <= r * r:
                            n += 1
                cov[j * r + i] = n * 255 // (ss * ss)
        tl = bytes(cov)
        tr = b''.join(tl[j * r:(j + 1) * r][::-1] for j in range(r))
        bl = b''.join(tl[j * r:(j + 1) * r] for j in range(r - 1, -1, -1))
        br = b''.join(tl[j * r:(j + 1) * r][::-1] for j in range(r - 1, -1, -1))
        return tl, tr, bl, br

    def rrect(self, x, y, w, h, r, fill, bg):
        """A filled rectangle with rounded corners; bg is the colour behind the corners."""
        r = max(0, min(r, w // 2, h // 2))
        if r < 2:
            self.rect(x, y, w, h, fill)
            return
        key = (r, fill, bg)
        blocks = self._corners.get(key)
        if blocks is None:
            blocks = self._corners[key] = [self.blend(m, fill, bg) for m in self._corner_masks(r)]
        tl, tr, bl, br = blocks
        self.blit(x, y, r, r, tl)
        self.blit(x + w - r, y, r, r, tr)
        self.blit(x, y + h - r, r, r, bl)
        self.blit(x + w - r, y + h - r, r, r, br)
        self.rect(x + r, y, w - 2 * r, r, fill)
        self.rect(x, y + r, w, h - 2 * r, fill)
        self.rect(x + r, y + h - r, w - 2 * r, r, fill)

    def _card_corners(self, r, fill, border, bw, bg):
        """The four r*r corner blocks of a bordered card: outside = bg, ring = border, inside = fill (anti-aliased)."""
        key = ('card', r, fill, border, bw, bg)
        blocks = self._corners.get(key)
        if blocks is None:
            outer = self._corner_masks(r)
            ri = r - bw
            inner = self._corner_masks(ri) if ri >= 1 else None
            blocks = []
            for n in range(4):                                   # tl, tr, bl, br
                ox, oy = (bw if n in (0, 2) else 0), (bw if n in (0, 1) else 0)
                px = bytearray()
                for j in range(r):
                    for i in range(r):
                        a = outer[n][j * r + i]
                        ii, jj = i - ox, j - oy
                        b = inner[n][jj * ri + ii] if inner and 0 <= ii < ri and 0 <= jj < ri else 0
                        c = tuple(bg[k] + ((border[k] + (fill[k] - border[k]) * b // 255) - bg[k]) * a // 255 for k in range(3))
                        px += self.px(c)
                blocks.append(bytes(px))
            self._corners[key] = blocks
        return blocks

    def card(self, x, y, w, h, r, fill, border, bw, bg):
        """Rounded rectangle with a border of bw px; bg is the colour behind the corners."""
        r = max(0, min(r, w // 2, h // 2))
        if r < 2 or bw >= r:
            self.rect(x, y, w, h, border)
            self.rect(x + bw, y + bw, w - 2 * bw, h - 2 * bw, fill)
            return
        self.rect(x + r, y, w - 2 * r, h, border)
        self.rect(x, y + r, w, h - 2 * r, border)
        self.rect(x + r, y + bw, w - 2 * r, h - 2 * bw, fill)
        self.rect(x + bw, y + r, w - 2 * bw, h - 2 * r, fill)
        tl, tr, bl, br = self._card_corners(r, fill, border, bw, bg)
        self.blit(x, y, r, r, tl)
        self.blit(x + w - r, y, r, r, tr)
        self.blit(x, y + h - r, r, r, bl)
        self.blit(x + w - r, y + h - r, r, r, br)

    def clear(self, c):
        self.rect(0, 0, self.w, self.h, c)

    # ---- images (data files: zlib of PIM1 | u16 w | u16 h | u16 margin | BGRX rows)
    def load_image(self, name):
        raw = zlib.decompress(open('%s/%s.bin' % (DATA, name), 'rb').read())
        if raw[:4] != b'PIM1':
            raise Unsupported(name)
        w, h, m = struct.unpack_from('<HHH', raw, 4)
        return (w, h, m, self.swizzle(raw[10:]))


class FakeFB(Surface):
    """An off-screen buffer for previews on the build host."""

    def __init__(self, w, h, font):
        self.w, self.h, self.stride, self.base, self.order = w, h, w * 4, 0, (0, 1, 2)
        self.map = bytearray(w * h * 4)
        self.init_draw(font)

    def image(self):
        from PIL import Image
        raw = bytes(self.map)
        im = Image.frombuffer('RGB', (self.w, self.h), b''.join(
            raw[i * self.stride:i * self.stride + self.w * 4] for i in range(self.h)), 'raw', 'BGRX', 0, 1)
        return im


class ConvertedMap:
    """The `map` of a framebuffer with 16 or 24 bits per pixel. The drawing code works in 32 bits per pixel (rows of B, G, R, X);
    every row it writes (Surface.rect and Surface.blit write one slice inside one row) is converted to the framebuffer's own pixel
    format on the way. Some graphics drivers have no 32-bit mode (the QEMU Cirrus card gives 16 bits, RGB565) and a BIOS computer can
    come up in a 16- or 24-bit VESA mode. The conversion uses bytes.translate() and strided slices only, so a row of a thousand
    pixels takes a few microseconds. Nothing is ever read back."""

    def __init__(self, real, vstride, rstride, bytes_pp, fields, origin=0):
        """fields: ((offset, length) of red, green, blue, transparency) in bits, as the kernel reports them."""
        self.real, self.vstride, self.rstride, self.bytes_pp, self.origin = real, vstride, rstride, bytes_pp, origin
        (ro, rl), (go, gl), (bo, bl), (to, tl) = fields
        if bytes_pp == 3:
            self.pos = (bo // 8, go // 8, ro // 8)
        else:
            const = ((1 << tl) - 1) << to if tl else 0              # a transparency bit means "opaque" when set
            lo, hi = [], []
            for off, ln, extra in ((bo, bl, const), (go, gl, 0), (ro, rl, 0)):
                v = [((x >> (8 - ln)) << off) | extra for x in range(256)]
                lo.append(bytes(t & 255 for t in v))
                hi.append(bytes((t >> 8) & 255 for t in v))
            self.lo, self.hi = lo, hi

    def convert(self, data, n):
        b, g, r = data[0::4], data[1::4], data[2::4]
        out = bytearray(n * self.bytes_pp)
        if self.bytes_pp == 3:
            out[self.pos[0]::3], out[self.pos[1]::3], out[self.pos[2]::3] = b, g, r
            return out
        for tabs, at in ((self.lo, 0), (self.hi, 1)):
            v = (int.from_bytes(b.translate(tabs[0]), 'little') | int.from_bytes(g.translate(tabs[1]), 'little')
                 | int.from_bytes(r.translate(tabs[2]), 'little'))
            out[at::2] = v.to_bytes(n, 'little')
        return out

    def __setitem__(self, key, data):
        o = key.start
        y, rem = divmod(o, self.vstride)
        while len(data):
            room = self.vstride - rem
            part, data = data[:room], data[room:]
            n = len(part) // 4
            at = self.origin + y * self.rstride + (rem // 4) * self.bytes_pp
            self.real[at:at + n * self.bytes_pp] = self.convert(part, n)
            y, rem = y + 1, 0

    def close(self):
        self.real.close()


class FB(Surface):
    """The real framebuffer /dev/fb0. 32 bits per pixel are written directly; 16 and 24 bits per pixel through a ConvertedMap."""

    def __init__(self, font, dev='/dev/fb0'):
        self.fd = os.open(dev, os.O_RDWR | os.O_CLOEXEC)
        try:
            vi = fcntl.ioctl(self.fd, 0x4600, bytes(160))         # FBIOGET_VSCREENINFO
            fi = fcntl.ioctl(self.fd, 0x4602, bytes(80))          # FBIOGET_FSCREENINFO
            self.w, self.h, _vw, _vh, xo, yo, bpp = struct.unpack_from('7I', vi, 0)
            red, green, blue, transp = (struct.unpack_from('3I', vi, o) for o in (32, 44, 56, 68))   # (offset, length, msb_right)
            smem_len = struct.unpack_from('I', fi, 24)[0]
            rstride = struct.unpack_from('I', fi, 48)[0]
            self.bpp = bpp
            if bpp == 32:
                self.stride, self.base = rstride, yo * rstride + xo * 4
                self.map = mmap.mmap(self.fd, smem_len)
                self.order = (blue[0] // 8, green[0] // 8, red[0] // 8)
                if sorted(self.order) != sorted(set(self.order)) or max(self.order) > 3:
                    raise Unsupported('pixel format')
            elif bpp in (16, 24):
                if not all(1 <= c[1] <= 8 for c in (red, green, blue)) or (bpp == 24 and (
                        any(c[1] != 8 or c[0] % 8 for c in (red, green, blue)) or len({c[0] for c in (red, green, blue)}) != 3)):
                    raise Unsupported('pixel format of %d bits per pixel' % bpp)
                for c in (red, green, blue):
                    if c[0] + c[1] > bpp:
                        raise Unsupported('pixel format of %d bits per pixel' % bpp)
                self.stride, self.base, self.order = self.w * 4, 0, (0, 1, 2)
                self.map = ConvertedMap(mmap.mmap(self.fd, smem_len), self.stride, rstride, bpp // 8,
                                        ((red[0], red[1]), (green[0], green[1]), (blue[0], blue[1]), (transp[0], transp[1])),
                                        yo * rstride + xo * (bpp // 8))
            else:
                raise Unsupported('%d bits per pixel' % bpp)
        except BaseException:
            os.close(self.fd)
            raise
        self.init_draw(font)

    def alive(self):
        """False once another driver has taken the screen over. On a real computer the firmware framebuffer (simpledrm, from the
        UEFI GOP or the BIOS video mode) is replaced a few seconds into the boot by the native graphics driver (i915, amdgpu,
        nouveau, ...) when udev loads it: the old /dev/fb0 answers ENODEV from then on, and what we draw goes nowhere. The
        mode may differ too (the panel's native resolution)."""
        try:
            vi = fcntl.ioctl(self.fd, 0x4600, bytes(160))         # FBIOGET_VSCREENINFO
        except OSError:
            return False
        w, h, _vw, _vh, _xo, _yo, bpp = struct.unpack_from('7I', vi, 0)
        return (w, h, bpp) == (self.w, self.h, self.bpp)

    def close(self):
        try:
            self.map.close()
            os.close(self.fd)
        except (OSError, ValueError):
            pass


# --------------------------------------------------------------------------------------------------- keyboard and VT
KDSETMODE, KD_TEXT, KD_GRAPHICS = 0x4B3A, 0, 1
VT_SETMODE, VT_GETSTATE, VT_RELDISP = 0x5602, 0x5603, 0x5605
VT_AUTO, VT_PROCESS = 0, 1


class Console:
    """The Linux virtual console tty: raw keys in, graphics mode while we draw.

    With VT_PROCESS the kernel asks us before switching to another console (Ctrl+Alt+F2) and tells us when we are
    back, so we never draw over the text of another console and repaint when we return (self.dirty)."""

    def __init__(self, path='/dev/tty1'):
        self.fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_CLOEXEC)
        self.saved = termios.tcgetattr(self.fd)
        self.active, self.dirty, self.started, self.buf = True, False, False, b''

    def start(self):
        tty.setraw(self.fd)
        fcntl.ioctl(self.fd, KDSETMODE, KD_GRAPHICS)
        signal.signal(signal.SIGUSR1, self._release)
        signal.signal(signal.SIGUSR2, self._acquire)
        fcntl.ioctl(self.fd, VT_SETMODE, struct.pack('BBhhh', VT_PROCESS, 0, signal.SIGUSR1, signal.SIGUSR2, 0))
        self.started = True

    def _release(self, *_):
        self.active = False
        fcntl.ioctl(self.fd, VT_RELDISP, 1)

    def _acquire(self, *_):
        self.active, self.dirty = True, True
        fcntl.ioctl(self.fd, VT_RELDISP, 2)

    def stop(self):
        """Back to the normal text console."""
        if not self.started:
            return
        self.started = False
        try:
            fcntl.ioctl(self.fd, VT_SETMODE, struct.pack('BBhhh', VT_AUTO, 0, 0, 0, 0))
            fcntl.ioctl(self.fd, KDSETMODE, KD_TEXT)
            termios.tcsetattr(self.fd, termios.TCSAFLUSH, self.saved)
        except OSError:
            pass

    def close(self):
        self.stop()
        try:
            os.close(self.fd)
        except OSError:
            pass

    def read(self, timeout):
        """Waits up to timeout seconds for keys; returns a list of key names: 'up', 'down', 'left', 'right', 'enter',
        'esc', 'backspace', 'tab', 'delete', 'home', 'end', 'pageup', 'pagedown', 'ctrl-c', 'ctrl-d', 'ctrl-u', or one printable character."""
        r, _, _ = select.select([self.fd], [], [], timeout)
        if r:
            try:
                self.buf += os.read(self.fd, 256)
            except OSError:
                return []
        if self.buf.endswith(b'\x1b'):                          # a lone Esc, or the start of a sequence?
            r, _, _ = select.select([self.fd], [], [], 0.05)
            if r:
                try:
                    self.buf += os.read(self.fd, 256)
                except OSError:
                    pass
        return self._parse()

    def _parse(self):
        keys, b, i = [], self.buf, 0
        while i < len(b):
            c = b[i]
            if c == 0x1b:
                if i + 1 >= len(b):
                    keys.append('esc')
                    i += 1
                elif b[i + 1] in b'[O':
                    j = i + 2
                    if j < len(b) and b[j] == ord('['):          # linux console F1..F5: ESC [ [ A
                        j += 1
                    while j < len(b) and (0x30 <= b[j] <= 0x3f):
                        j += 1
                    if j >= len(b):
                        break                                    # incomplete: wait for more
                    final, params = chr(b[j]), b[i + 2:j].decode('latin-1')
                    name = {'A': 'up', 'B': 'down', 'C': 'right', 'D': 'left', 'H': 'home', 'F': 'end'}.get(final)
                    if final == '~':
                        name = {'3': 'delete', '1': 'home', '7': 'home', '4': 'end', '8': 'end', '5': 'pageup', '6': 'pagedown'}.get(params)
                    if name:
                        keys.append(name)
                    i = j + 1
                else:
                    keys.append('esc')
                    i += 1
            elif c in (0x0d, 0x0a):
                keys.append('enter'); i += 1
            elif c in (0x7f, 0x08):
                keys.append('backspace'); i += 1
            elif c == 0x09:
                keys.append('tab'); i += 1
            elif c == 0x03:
                keys.append('ctrl-c'); i += 1
            elif c == 0x04:
                keys.append('ctrl-d'); i += 1
            elif c == 0x15:
                keys.append('ctrl-u'); i += 1
            elif c >= 0x80:                                      # UTF-8
                n = 2 if c >> 5 == 6 else 3 if c >> 4 == 14 else 4 if c >> 3 == 30 else 1
                if i + n > len(b):
                    break
                try:
                    keys.append(b[i:i + n].decode())
                except UnicodeDecodeError:
                    pass
                i += n
            elif c >= 0x20:
                keys.append(chr(c)); i += 1
            else:
                i += 1
        self.buf = b[i:]
        return keys
