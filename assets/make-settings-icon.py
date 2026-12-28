#!/usr/bin/env python3
"""Draws the icon of the PrivOS Settings app (a white gear on a grey tile) as an SVG:

    python3 -I assets/make-settings-icon.py

writes lfs/branding/session/privos-settings.svg, which stage2/40-session.sh installs into the icon theme (hicolor/scalable/apps).
Only plain shapes and a gradient: no masks or filters, so Qt's small SVG renderer draws it exactly like any other."""
import math, os

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.normpath(os.path.join(HERE, '..', 'lfs', 'branding', 'session', 'privos-settings.svg'))

C = 64.0                       # centre of the 128 x 128 picture
TEETH = 8
TIP, ROOT, HOLE = 37.0, 29.0, 11.5
TIP_HALF, ROOT_HALF = 7.5, 12.0    # half the angular width of a tooth at the tip and at the foot, in degrees


def pt(radius, deg):
    a = math.radians(deg - 90)
    return C + radius * math.cos(a), C + radius * math.sin(a)


points = []
for i in range(TEETH):
    mid = i * 360.0 / TEETH
    points += [pt(ROOT, mid - ROOT_HALF), pt(TIP, mid - TIP_HALF), pt(TIP, mid + TIP_HALF), pt(ROOT, mid + ROOT_HALF)]

gear = 'M ' + ' L '.join('%.2f %.2f' % p for p in points) + ' Z'
hole = 'M %.2f %.2f a %.2f %.2f 0 1 0 %.2f 0 a %.2f %.2f 0 1 0 %.2f 0 Z' % (C - HOLE, C, HOLE, HOLE, 2 * HOLE, HOLE, HOLE, -2 * HOLE)

svg = '''<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" width="128" height="128" viewBox="0 0 128 128">
  <defs>
    <linearGradient id="tile" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#8e909e"/>
      <stop offset="1" stop-color="#4a4b56"/>
    </linearGradient>
  </defs>
  <rect x="6" y="6" width="116" height="116" rx="28" ry="28" fill="url(#tile)"/>
  <path d="%s %s" fill="#f4f4f7" fill-rule="evenodd"/>
</svg>
''' % (gear, hole)

with open(OUT, 'w', encoding='utf-8') as f:
    f.write(svg)
print('wrote', OUT)
