#!/usr/bin/env python3
"""A program that pretends to play music: it speaks MPRIS on the session bus, like a browser or a music player (for shellpreview.py and the VM tests).

    python3 fakeplayer.py NAME TITLE ARTIST LENGTH_S POSITION_S [paused] [log=FILE]     every order it gets (Next, PlayPause, ...) goes into FILE"""
import os
import sys
import time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from minibus import Bus, CALL, V

name, title, artist, length, position = sys.argv[1], sys.argv[2], sys.argv[3], float(sys.argv[4]), float(sys.argv[5])
log = next((a[4:] for a in sys.argv[6:] if a.startswith('log=')), None)
state = {'status': 'Paused' if 'paused' in sys.argv[6:] else 'Playing', 'at': position, 'since': time.monotonic(), 'track': 1}
PATH, BASE, PLAYER, PROPS = '/org/mpris/MediaPlayer2', 'org.mpris.MediaPlayer2', 'org.mpris.MediaPlayer2.Player', 'org.freedesktop.DBus.Properties'
NAMES = {BASE: ['Identity', 'DesktopEntry', 'CanQuit', 'CanRaise', 'HasTrackList', 'SupportedUriSchemes', 'SupportedMimeTypes'],
         PLAYER: ['PlaybackStatus', 'Rate', 'Metadata', 'Volume', 'Position', 'MinimumRate', 'MaximumRate', 'CanGoNext', 'CanGoPrevious', 'CanPlay', 'CanPause', 'CanSeek', 'CanControl']}


def now():
    return min(length, state['at'] + (time.monotonic() - state['since'] if state['status'] == 'Playing' else 0))


def prop(p):
    if p == 'Metadata':
        return V('a{sv}', {'mpris:trackid': V('o', '/fake/track%d' % state['track']), 'mpris:length': V('x', int(length * 1e6)),
                           'xesam:title': V('s', title if state['track'] == 1 else '%s (%d)' % (title, state['track'])), 'xesam:artist': V('as', [artist] if artist else [])})
    if p == 'Position':
        return V('x', int(now() * 1e6))
    if p in ('Identity', 'DesktopEntry', 'PlaybackStatus'):
        return V('s', {'Identity': name, 'DesktopEntry': name.lower().split(' ')[0], 'PlaybackStatus': state['status']}[p])
    if p in ('Rate', 'Volume', 'MinimumRate', 'MaximumRate'):
        return V('d', 1.0)
    if p.startswith('Supported'):
        return V('as', [])
    return V('b', p.startswith('Can') and p not in ('CanQuit', 'CanRaise'))


def order(method, args):
    if log:
        with open(log, 'a') as f:
            f.write(method + '\n')
    at = now()
    if method in ('PlayPause', 'Play', 'Pause', 'Stop'):
        state['status'] = {'Play': 'Playing', 'Pause': 'Paused', 'Stop': 'Stopped'}.get(method) or ('Paused' if state['status'] == 'Playing' else 'Playing')
    if method in ('Next', 'Previous'):
        state['track'] = max(1, state['track'] + (1 if method == 'Next' else -1))
        at = 0
    if method == 'SetPosition':
        at = args[1] / 1e6
    state.update(at=at, since=time.monotonic())
    bus.signal(PATH, PROPS, 'PropertiesChanged', 'sa{sv}as', (PLAYER, {'PlaybackStatus': prop('PlaybackStatus'), 'Metadata': prop('Metadata')}, []))
    if method == 'SetPosition':
        bus.signal(PATH, PLAYER, 'Seeked', 'x', (int(at * 1e6),))


bus = Bus()
if not bus.own(BASE + '.fake' + ''.join(c for c in name if c.isalnum())):
    sys.exit('no name')
while True:
    m = bus.next()
    if m.kind != CALL:
        continue
    if m.iface == PROPS and m.member == 'GetAll' and m.args[0] in NAMES:
        bus.answer(m, 'a{sv}', ({p: prop(p) for p in NAMES[m.args[0]]},))
    elif m.iface == PROPS and m.member == 'Get' and m.args[1] in NAMES.get(m.args[0], []):
        bus.answer(m, 'v', (prop(m.args[1]),))
    elif m.iface == PROPS and m.member == 'Set':
        bus.answer(m)
    elif m.iface in (BASE, PLAYER) and m.path == PATH:
        bus.answer(m)
        order(m.member, m.args)
    else:
        bus.refuse(m, text='%s.%s' % (m.iface, m.member))
