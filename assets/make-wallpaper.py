#!/usr/bin/env python3
"""Makes the desktop pictures of PrivOS: an angel of stone, praying in a foggy graveyard, with the PrivOS bird on the pedestal.

    python3 -I assets/make-wallpaper.py [--quick] [desktop|gateway|private ...]

The picture is computed, not photographed: assets/wallpaper/scene.c holds every shape and tree and follows the light, assets/wallpaper/grade.c
is the darkroom. So there is no foreign picture in PrivOS whose licence somebody would have to ask about.

The word on the pedestal and the tint say which kind of session this is, so nobody mistakes one for another:
    desktop   PRIVOS   grey     lfs/branding/wallpaper-<W>x<H>.png           (installed by lfs/stage2/30-branding.sh)
    gateway   GATEWAY  teal     lfs/branding/wallpaper-gateway-<W>x<H>.png   (lfs/stage2/83-gateway.sh)
    private   PRIVATE  rose     lfs/branding/wallpaper-private-<W>x<H>.png   (lfs/stage2/84-private.sh)

Needs gcc and Pillow; every picture takes some minutes on all processors (--quick: a rough one in a minute)."""
import os
import subprocess
import sys
import tempfile
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
LFS = os.path.normpath(os.path.join(HERE, '..', 'lfs'))
OUT = os.path.join(LFS, 'branding')
FONTS = [os.path.join(LFS, 'rootfs/sources/TerminessNerdFontMono-3.5.1-Bold.ttf'), os.path.join(LFS, 'rootfs/usr/share/fonts/TTF/DejaVuSansMono-Bold.ttf')]
SIZES = ((2560, 1440), (1920, 1080))
#            file name    word       the colour of the light parts
KINDS = {
    'desktop': ('', 'PRIVOS', (1.00, 1.00, 1.00)),
    'gateway': ('gateway-', 'GATEWAY', (0.50, 1.00, 0.94)),
    'private': ('private-', 'PRIVATE', (1.00, 0.55, 0.76)),
}


def bird():
    a = Image.open(os.path.join(OUT, 'privos-mark-512.png')).convert('RGBA').getchannel('A')
    a = a.crop(a.getbbox())
    n = max(a.size)
    q = Image.new('L', (n, n), 0)
    q.paste(a, ((n - a.width) // 2, (n - a.height) // 2))
    return q.resize((256, 256), Image.LANCZOS)


def word(text, gap=26):
    im = Image.new('L', (800, 80), 0)
    d = ImageDraw.Draw(im)
    f = ImageFont.truetype(next(p for p in FONTS if os.path.exists(p)), 74)
    x = (800 - sum(d.textlength(c, font=f) for c in text) - gap * (len(text) - 1)) / 2
    top, bottom = f.getbbox('H')[1::2]
    for c in text:
        d.text((x, 40 - (top + bottom) / 2), c, font=f, fill=255)
        x += d.textlength(c, font=f) + gap
    return im.filter(ImageFilter.GaussianBlur(1.2))


def palette(tint):
    """grey level -> colour: the light parts get the tint, the lightest a little less of it"""
    return [round(v * (t + (1 - t) * 0.25 * v / 255)) for v in range(256) for t in tint]


def main(args):
    quick = '--quick' in args
    kinds = [a for a in args if not a.startswith('-')] or list(KINDS)
    w, h, samples = (1280, 720, 16) if quick else (2560, 1440, 72)
    with tempfile.TemporaryDirectory() as tmp:
        for name, extra in (('scene', ['-march=native', '-ffast-math', '-fopenmp']), ('grade', [])):
            subprocess.run(['gcc', '-O3', *extra, '-o', os.path.join(tmp, name), os.path.join(HERE, 'wallpaper', name + '.c'), '-lm'], check=True)
        for kind in kinds:
            part, text, tint = KINDS[kind]
            cut, raw = os.path.join(tmp, 'cut.raw'), os.path.join(tmp, 'scene.pgm')
            with open(cut, 'wb') as f:
                f.write(bird().tobytes() + word(text).tobytes())
            subprocess.run(['nice', '-n', '19', os.path.join(tmp, 'scene'), raw, str(w), str(h), str(samples), cut], check=True)
            for sw, sh in SIZES:
                grey = os.path.join(tmp, 'grey.pgm')
                subprocess.run([os.path.join(tmp, 'grade'), raw, grey, str(sw), str(sh)], check=True)
                im = Image.open(grey)
                if tint != (1, 1, 1):
                    p = Image.frombytes('P', im.size, im.tobytes())
                    p.putpalette(palette(tint))
                    im = p
                name = 'wallpaper-%s%dx%d.png' % (part, sw, sh)
                im.save(os.path.join(OUT, name), optimize=True)
                print('%s  %d KB' % (name, os.path.getsize(os.path.join(OUT, name)) // 1024), flush=True)


if __name__ == '__main__':
    main(sys.argv[1:])
