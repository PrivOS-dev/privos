#!/usr/bin/env python3
"""Leitet alle PrivOS-Branding-Dateien aus assets/logo/privos-original.png ab.

    python3 -I assets/make-assets.py

Ausgabe: lfs/branding/   (wird von lfs/stage2.sh ins System kopiert)
  privos-mark-<N>.png     nur Vogel+Bogen, quadratisch (Icons, hicolor-Theme)
  privos-logo.png         Vogel+Schriftzug, zugeschnitten
  logo.ansi               Truecolor-Halbblock-Banner fuer /etc/issue
  kernel-logo.ppm         224-Farben-PPM fuer drivers/video/logo (Kernel-Bootlogo)
  fastfetch/logo*.txt     ASCII-Logo (gross/klein) fuer fastfetch
Das Original wird nie veraendert. Nur Pillow noetig. (Die Hintergrundbilder macht assets/make-wallpaper.py.)
"""
import os
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, 'logo', 'privos-original.png')
OUT = os.path.normpath(os.path.join(HERE, '..', 'lfs', 'branding'))
os.makedirs(OUT, exist_ok=True)

im = Image.open(SRC).convert('RGBA')
W, H = im.size
alpha = im.getchannel('A')
solid = alpha.point(lambda v: 255 if v > 40 else 0)
full_box = solid.getbbox()
mark_box = solid.crop((0, 0, W, 660)).getbbox()      # Luecke Vogel/Schrift liegt bei y 644-674


def pad(box, m):
    return (max(0, box[0] - m), max(0, box[1] - m), min(W, box[2] + m), min(H, box[3] + m))


logo = im.crop(pad(full_box, 28))
mark = im.crop(pad(mark_box, 10))
logo.save(os.path.join(OUT, 'privos-logo.png'), optimize=True)

# --- quadratische Icons ------------------------------------------------------
side = max(mark.size) + 36
sq = Image.new('RGBA', (side, side), (0, 0, 0, 0))
sq.alpha_composite(mark, ((side - mark.width) // 2, (side - mark.height) // 2))
for n in (16, 22, 24, 32, 48, 64, 96, 128, 256, 512):
    sq.resize((n, n), Image.LANCZOS).save(os.path.join(OUT, f'privos-mark-{n}.png'), optimize=True)


# --- Banner fuer /etc/issue (Halbbloecke, Truecolor) -------------------------
def lift_black(c):
    """Das Schwarz des Vogels verschwaende auf schwarzem Terminal: etwas anheben."""
    r, g, b = c
    if max(r, g, b) < 46:
        return (44, 38, 62)
    return c


def ansi_banner(cols=34):
    pw = cols
    ph = int(round(pw * mark.height / mark.width))
    ph += ph % 2
    small = mark.resize((pw, ph), Image.LANCZOS)
    px = small.load()
    out = []
    for y in range(0, ph, 2):
        line, last = '', None
        for x in range(pw):
            t, b = px[x, y], px[x, y + 1]
            to, bo = t[3] >= 110, b[3] >= 110
            if to and bo:
                code, ch = (lift_black(t[:3]), lift_black(b[:3])), '▀'
            elif to:
                code, ch = (lift_black(t[:3]), None), '▀'
            elif bo:
                code, ch = (lift_black(b[:3]), None), '▄'
            else:
                code, ch = (None, None), ' '
            if code != last:
                fg, bgc = code
                seq = '\x1b[0m'
                if fg:
                    seq += '\x1b[38;2;%d;%d;%dm' % fg
                if bgc:
                    seq += '\x1b[48;2;%d;%d;%dm' % bgc
                line += seq
                last = code
            line += ch
        out.append(line + '\x1b[0m')
    return out


rows = ansi_banner()
pad_l = ' ' * 22
text = [
    '',
    pad_l + '\x1b[1;97mPriv\x1b[0m\x1b[1;38;2;115;63;229mO\x1b[1;97mS\x1b[0m \x1b[2m0.1\x1b[0m',
    '',
]
with open(os.path.join(OUT, 'logo.ansi'), 'w', encoding='utf-8') as f:
    f.write('\n'.join(pad_l + r for r in rows) + '\n' + '\n'.join(text) + '\n')


# --- Kernel-Bootlogo (224 Farben, ASCII-PPM) ---------------------------------
def kernel_logo(height=92):
    wd = int(round(mark.width * height / mark.height))
    s = mark.resize((wd, height), Image.LANCZOS)
    flat = Image.new('RGB', s.size, (0, 0, 0))
    flat.paste(s, mask=s.getchannel('A'))
    px = flat.load()
    for y in range(height):
        for x in range(wd):
            px[x, y] = lift_black(px[x, y])
    q = flat.quantize(colors=200, method=Image.MEDIANCUT, dither=Image.NONE).convert('RGB')
    cols = len(set(q.get_flattened_data()))
    with open(os.path.join(OUT, 'kernel-logo.ppm'), 'w') as f:
        f.write('P3\n# PrivOS\n%d %d\n255\n' % (wd, height))
        for y in range(height):
            f.write(' '.join('%d %d %d' % q.getpixel((x, y)) for x in range(wd)) + '\n')
    return wd, height, cols


# --- ASCII-Logo fuer fastfetch (reines ASCII, $1..$4 = Farbcodes von fastfetch) ---------------------
def ascii_logo(cols, name):
    """Bogen + Vogel als Text. $1 Bogen (violett), $2 Bauch/Auge (weiss), $3 Koerper (grau), $4 Umriss (hell)."""
    import colorsys
    ss = 4                                              # Unterpunkte pro Zeichenzelle (je Richtung)
    m = sq.crop(sq.getchannel('A').point(lambda v: 255 if v > 40 else 0).getbbox())
    rows = max(1, round(cols * (m.height / m.width) / 2.0))     # ein Zeichen ist etwa doppelt so hoch wie breit
    px = m.resize((cols * ss, rows * ss), Image.BOX).load()

    def klass(r, g, b):
        h, s_, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
        if v < 0.30: return 'K'
        if s_ > 0.30 and 0.62 < h < 0.84: return 'P'
        if v > 0.72 and s_ < 0.30: return 'W'
        return 'W' if v > 0.5 else 'K'

    cell = [[None] * cols for _ in range(rows)]
    for cy in range(rows):
        for cx in range(cols):
            cnt = {'P': 0, 'W': 0, 'K': 0}; ink = 0
            for sy in range(ss):
                for sx in range(ss):
                    r, g, b, a = px[cx * ss + sx, cy * ss + sy]
                    if a >= 110:
                        ink += 1; cnt[klass(r, g, b)] += 1
            f = ink / (ss * ss)
            if f < 0.12: continue
            c = max(cnt, key=cnt.get)
            if c == 'K' and cnt['W'] >= 4: c = 'W'      # Auge und helle Kanten im dunklen Kopf bleiben sichtbar
            cell[cy][cx] = [c, f]

    def empty(y, x):
        return not (0 <= y < rows and 0 <= x < cols) or cell[y][x] is None

    num = {'P': 1, 'W': 2, 'K': 3, 'E': 4}
    lines = []
    for cy in range(rows):
        out, cur = '', None
        for cx in range(cols):
            e = cell[cy][cx]
            if e is None:
                out += ' '; continue
            c, f = e
            if c == 'K':                                # Koerper: Umriss, wo er an Hintergrund oder Bogen grenzt
                nb = [(cy + dy, cx + dx) for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dy or dx]
                if any(empty(y, x) or cell[y][x][0] == 'P' for y, x in nb):
                    c, ch = 'E', ('%' if f > 0.5 else '+')
                else:
                    ch = '#' if f > 0.85 else ':' if f > 0.4 else '.'
            elif c == 'W':
                ch = '@' if f > 0.85 else '%' if f > 0.6 else '+'
            else:
                ch = '#' if f > 0.8 else '*' if f > 0.55 else '+' if f > 0.35 else ':'
            if c != cur:
                out += '$%d' % num[c]; cur = c
            out += ch
        lines.append(out.rstrip())
    os.makedirs(os.path.join(OUT, 'fastfetch'), exist_ok=True)
    with open(os.path.join(OUT, 'fastfetch', name), 'w') as f:
        f.write('\n'.join(lines) + '\n')
    return cols, rows


print('ASCII-Logo gross %dx%d, klein %dx%d' % (ascii_logo(50, 'logo.txt') + ascii_logo(28, 'logo-small.txt')))
print('Logo-Box', full_box, 'Vogel-Box', mark_box)
print('Kernel-Logo %dx%d, %d Farben' % kernel_logo())
for n in sorted(os.listdir(OUT)):
    print('  %-28s %8d Bytes' % (n, os.path.getsize(os.path.join(OUT, n))))
