"""The colours of the PrivOS shell, read from branding/shell/Theme.qml: for the tests that look for them on the screen."""
import os
import re

_QML = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'branding', 'shell', 'Theme.qml'), encoding='utf-8').read()


def rgb(name):
    """('green') -> (r, g, b)"""
    h = re.search(r'property color %s: "#([0-9a-fA-F]{6})"' % name, _QML).group(1)
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def over(name, alpha, back='bg'):
    """that colour, laid over another one so that it shines through (what Qt.rgba(..., alpha) looks like)"""
    return tuple(round(alpha * a + (1 - alpha) * b) for a, b in zip(rgb(name), rgb(back)))


EDGE = tuple(round(0.2 * 240 + 0.8 * v) for v in rgb('bgAlt'))          # Theme.edge with the accent colour of a new PrivOS, on a card


def status(png, box, least=12):
    """'green' | 'amber' | 'red' | 'none': the colour the Tor display in the bar has. The letters are thin and lie on black, so most of
    their pixels are darker than the colour itself: each one is made as bright as the colour before the two are compared"""
    from PIL import Image
    b = Image.open(png).convert('RGB').crop(box).tobytes()
    n = {}
    for name in ('green', 'amber', 'red'):
        c = rgb(name)
        n[name] = 0
        for i in range(0, len(b), 3):
            light = max(b[i:i + 3]) / max(c)
            if 0.4 < light < 1.1 and sum(abs(v / light - w) for v, w in zip(b[i:i + 3], c)) < 40:
                n[name] += 1
    best = max(n, key=n.get)
    return best if n[best] > least else 'none'


def bar_items(png, height=22):
    """[x of the middle] of everything in the bar at the top, from left to right: what is less than 10 pixels apart is one thing.
    Left: the logo, the numbers of the workspaces. Right, from the end: power, clock, lock, language, sound or memory ..."""
    from PIL import Image
    im = Image.open(png).convert('L')
    im = im.crop((0, 1, im.width, height - 1))
    b, w, h = im.tobytes(), im.width, im.height
    lit = [x for x in range(w) if max(b[y * w + x] for y in range(h)) > 40]          # (the numbers of unused workspaces are 63)
    groups = []
    for x in lit:
        if groups and x - groups[-1][1] < 10:
            groups[-1][1] = x
        else:
            groups.append([x, x])
    return [(a + c) // 2 for a, c in groups]


def fields(png, x, top, bottom, width=300, apart=31, colour='line'):
    """the text fields of a settings page, by their borders (two lines right across, 31 pixels apart), seen at x and 300 pixels to the right
    -> [y of the middle]. The pointer must not lie on one. (Buttons: apart=29, colour=EDGE)"""
    from PIL import Image
    im = Image.open(png).convert('RGB')
    px, line = im.load(), rgb(colour) if isinstance(colour, str) else colour
    ys = {y for y in range(top, bottom) if all(sum(abs(a - b) for a, b in zip(px[i, y], line)) < 20 for i in range(x, x + width, 7))}
    return [y + apart // 2 for y in sorted(ys) if y + apart in ys]
