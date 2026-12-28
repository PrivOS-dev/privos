#!/usr/bin/env python3
"""Builds the data files of the PrivOS start screen (splash, first-start setup, Desktop/Terminal/Gateway menu).

    python3 -I assets/make-ui-assets.py

Output: lfs/branding/ui/data/
  glyphs.bin   zlib: anti-aliased glyph masks of JetBrains Mono (regular + bold, several sizes) and a few icons
  logo-N.bin   zlib: the PrivOS logo (N px high) with its violet glow, already blended onto the flat background colour,
               as raw BGRX rows - the start screen only has to copy rows into the framebuffer
Only Pillow is needed (the image itself has no imaging library: everything is pre-rendered here).
The original logo is never modified.
"""
import os, struct, zlib
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
LFS = os.path.normpath(os.path.join(HERE, '..', 'lfs'))
OUT = os.path.join(LFS, 'branding', 'ui', 'data')
LOGO = os.path.join(LFS, 'branding', 'privos-logo.png')          # derived from assets/logo/privos-original.png
FONTS = [os.path.join(LFS, 'rootfs/usr/share/fonts/TTF/JetBrainsMonoNerdFont-Regular.ttf'),
         '/usr/share/fonts/TTF/JetBrainsMonoNerdFont-Regular.ttf']
FONTS_BOLD = [os.path.join(LFS, 'rootfs/usr/share/fonts/TTF/JetBrainsMonoNerdFont-Bold.ttf'),
              '/usr/share/fonts/TTF/JetBrainsMonoNerdFont-Bold.ttf']

BG = (0, 0, 0)                   # black, the same as the Hyprland background and the shell
PURPLE = (115, 63, 229)          # the logo stays violet, so does the glow behind it
TEXT_SIZES = [12, 14, 16, 18, 20, 24, 28, 32, 40, 48, 64]
ICON_SIZES = [32, 48, 64, 80, 96, 128]
ICONS = {                         # Nerd Font (Material Design Icons) code points
    'desktop': 0xF0379, 'terminal': 0xF018D, 'gateway': 0xF1087, 'private': 0xF02A0, 'power': 0xF0425, 'restart': 0xF0709,
    'lock': 0xF033E, 'check': 0xF012C, 'alert': 0xF0026, 'shield': 0xF0498, 'harddisk': 0xF02CA,
}
LOGO_HEIGHTS = [96, 128, 160, 200, 256, 320, 400]
EXTRA = [0x2022, 0x2026, 0x2013, 0x2014, 0x2190, 0x2191, 0x2192, 0x2193, 0x2713, 0x2717, 0x25CF, 0x25CB, 0x23CE, 0x2318]
CHARS = list(range(0x20, 0x7F)) + list(range(0xA1, 0x100)) + EXTRA


def font_path(paths):
    for p in paths:
        if os.path.exists(p):
            return p
    raise SystemExit('font not found: ' + paths[0])


def glyph(font, cp):
    """(xoff, yoff, w, h, adv64, mask) of one glyph; origin = left end of the baseline."""
    ch = chr(cp)
    x0, y0, x1, y1 = font.getbbox(ch, anchor='ls')
    adv = int(round(font.getlength(ch) * 64))
    if x1 <= x0 or y1 <= y0:
        return (0, 0, 0, 0, adv, b'')
    img = Image.new('L', (x1 - x0, y1 - y0), 0)
    ImageDraw.Draw(img).text((-x0, -y0), ch, font=font, fill=255, anchor='ls')
    return (x0, y0, img.width, img.height, adv, img.tobytes())


def table(kind, px, font, cps):
    """-> (kind, px, ascent, descent, nglyphs, blob)"""
    out = []
    for cp in cps:
        xo, yo, w, h, adv, mask = glyph(font, cp)
        if w == 0 and cp not in (0x20, 0xA0):
            continue                                              # glyph missing in the font
        out.append(struct.pack('<IhhHHI', cp, xo, yo, w, h, adv) + mask)
    asc, desc = font.getmetrics()
    return (kind, px, asc, desc, len(out), b''.join(out))


def build_glyphs():
    reg, bold = font_path(FONTS), font_path(FONTS_BOLD)
    tables = []
    for px in TEXT_SIZES:
        tables.append(table(0, px, ImageFont.truetype(reg, px), CHARS))
        tables.append(table(1, px, ImageFont.truetype(bold, px), CHARS))
    for px in ICON_SIZES:
        tables.append(table(2, px, ImageFont.truetype(reg, px), list(ICONS.values())))
    names = '\n'.join('%s=%d' % kv for kv in ICONS.items()).encode()
    # file: PGL2 | u16 ntables | u16 len(names) | names | directory | blobs
    #   directory entry: kind px ascent descent nglyphs (u16 each) offset length (u32 each, offset inside the blob area)
    directory, blobs, off = b'', b'', 0
    for kind, px, asc, desc, n, blob in tables:
        directory += struct.pack('<HHHHHII', kind, px, asc, desc, n, off, len(blob))
        blobs += blob
        off += len(blob)
    data = b'PGL2' + struct.pack('<HH', len(tables), len(names)) + names + directory + blobs
    path = os.path.join(OUT, 'glyphs.bin')
    with open(path, 'wb') as f:
        f.write(zlib.compress(data, 9))
    print('glyphs.bin  %d tables, %d bytes raw, %d bytes compressed' % (len(tables), len(data), os.path.getsize(path)))


def logo_composite(logo, lh):
    """The logo lh px high, with its violet glow, blended onto the flat background."""
    lw = int(round(logo.width * lh / logo.height))
    lg = logo.resize((lw, lh), Image.LANCZOS)
    m = int(lh * 0.30)                                            # room for the glow
    w, h = lw + 2 * m, lh + 2 * m
    layer = Image.new('L', (w, h), 0)
    layer.paste(lg.getchannel('A').point(lambda v: 150 if v > 40 else 0), (m, m))
    layer = layer.filter(ImageFilter.GaussianBlur(lh * 0.09))
    base = Image.new('RGBA', (w, h), BG + (255,))
    glow = Image.new('RGBA', (w, h), PURPLE + (0,))
    glow.putalpha(layer.point(lambda v: int(v * 0.55)))
    base.alpha_composite(glow)
    base.alpha_composite(lg, (m, m))
    rgb = base.convert('RGB').tobytes()
    bgrx = bytearray(w * h * 4)
    bgrx[0::4] = rgb[2::3]
    bgrx[1::4] = rgb[1::3]
    bgrx[2::4] = rgb[0::3]
    bgrx[3::4] = b'\xff' * (w * h)
    return w, h, m, bytes(bgrx)


def build_logos():
    logo = Image.open(LOGO).convert('RGBA')
    for lh in LOGO_HEIGHTS:
        w, h, m, raw = logo_composite(logo, lh)
        data = b'PIM1' + struct.pack('<HHH', w, h, m) + raw
        path = os.path.join(OUT, 'logo-%d.bin' % lh)
        with open(path, 'wb') as f:
            f.write(zlib.compress(data, 9))
        print('logo-%d.bin  %dx%d, %d bytes' % (lh, w, h, os.path.getsize(path)))


if __name__ == '__main__':
    os.makedirs(OUT, exist_ok=True)
    build_glyphs()
    build_logos()
