#!/usr/bin/env python3
"""Makes the pictures of the website in site/assets/ (needs Pillow; build.py itself does not).

    python3 -I site/make-assets.py [--shot NAME=FILE.png ...]

Always: the icons and the link-preview picture (og.png) from the logo files in lfs/branding/. For every --shot: assets/shots/NAME.webp,
a lossless WebP of a 1280x800 screenshot (text stays sharp; no metadata is written), or one of high quality when the wallpaper makes that
larger than the 400 KB that the check of the site allows. The shots of the website come from
  * lfs/tools/sitepics.py        the desktop in a test VM (grim inside the VM, a made-up CPU name, no mouse pointer)
  * lfs/tools/starttest.py       the start screen (menu-0.png)
  * lfs/tools/installpreview.py  the installer pages (host render of the real code)
  * lfs/tools/shellpreview.py    the Gateway and Private (host render of the real shell, with sample data)
Look at every picture before you publish it: no names, no host data, no mouse pointer."""
import os
import sys

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
BRAND = os.path.join(ROOT, 'lfs', 'branding')
OUT = os.path.join(HERE, 'assets')
BG = (0, 0, 0)
FONTS = ['/usr/share/fonts/TTF/JetBrainsMonoNerdFontMono-Bold.ttf', '/usr/share/fonts/TTF/DejaVuSansMono-Bold.ttf',
         '/usr/share/fonts/dejavu/DejaVuSansMono-Bold.ttf', '/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf']


def font(size):
    for f in FONTS:
        if os.path.isfile(f):
            return ImageFont.truetype(f, size)
    return ImageFont.load_default()


def icons():
    os.makedirs(OUT, exist_ok=True)
    mark = Image.open(os.path.join(BRAND, 'privos-mark-64.png')).convert('RGBA')
    mark.save(os.path.join(OUT, 'mark.png'), optimize=True)
    mark.save(os.path.join(OUT, 'favicon.png'), optimize=True)
    big = Image.open(os.path.join(BRAND, 'privos-mark-512.png')).convert('RGBA')
    icon = Image.new('RGBA', (180, 180), BG + (255,))
    small = big.resize((132, 132), Image.LANCZOS)
    icon.alpha_composite(small, (24, 24))
    icon.convert('RGB').save(os.path.join(OUT, 'apple-touch-icon.png'), optimize=True)


def og():
    """the picture that link previews show: 1200x630"""
    w, h = 1200, 630
    im = Image.new('RGB', (w, h), BG)
    d = ImageDraw.Draw(im)
    for r in range(380, 0, -4):                                   # a soft violet glow behind the logo (the logo stays violet)
        a = int(26 * (1 - r / 380.0) ** 1.6)
        d.ellipse((330 - r, 300 - r, 330 + r, 300 + r), fill=(a * 3 // 2, a // 2, a * 3))
    logo = Image.open(os.path.join(BRAND, 'privos-logo.png')).convert('RGBA')
    scale = 400.0 / logo.height
    logo = logo.resize((int(logo.width * scale), 400), Image.LANCZOS)
    im.paste(logo, (70, 115), logo)
    d = ImageDraw.Draw(im)
    x = 590
    for i, line in enumerate(('A Linux that', 'sends everything', 'through Tor.')):
        d.text((x, 150 + i * 70), line, font=font(56), fill=(198, 198, 198))
    d.text((x, 395), 'Built from scratch. Free software.', font=font(26), fill=(155, 155, 155))
    d.text((x, 450), 'Early access beta, tested in VMs.', font=font(22), fill=(216, 179, 106))
    im.save(os.path.join(OUT, 'og.png'), optimize=True)


def shot(name, path):
    im = Image.open(path).convert('RGB')
    if im.size != (1280, 800):
        sys.exit('%s is %dx%d, not 1280x800' % (path, im.size[0], im.size[1]))
    os.makedirs(os.path.join(OUT, 'shots'), exist_ok=True)
    target = os.path.join(OUT, 'shots', name + '.webp')
    im.save(target, 'WEBP', lossless=True, quality=100, method=6)
    if os.path.getsize(target) > 390 * 1024:
        im.save(target, 'WEBP', quality=94, method=6)
    print('%-22s %6d KB' % (name + '.webp', os.path.getsize(target) // 1024))


def main(argv):
    pairs = []
    i = 0
    while i < len(argv):
        if argv[i] == '--shot' and i + 1 < len(argv) and '=' in argv[i + 1]:
            pairs.append(argv[i + 1].split('=', 1))
            i += 2
        else:
            print(__doc__)
            return 2
    icons()
    og()
    for name, path in pairs:
        shot(name, path)
    print('assets written to %s' % OUT)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
