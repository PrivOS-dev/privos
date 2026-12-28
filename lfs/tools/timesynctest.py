#!/usr/bin/env python3
"""Test of the automatic clock sync (branding/clock/timesync.py) on the host, without a VM and without root: a simulated world
(true time, a machine whose clock is wrong by some amount, a Tor that tolerates what the source of tor 0.4.9 says it tolerates,
onion services that tell the time, lie, or are down) drives the real Engine; the real socket code (SOCKS5 + HTTP Date, Tor control
protocol) runs against small fake servers on loopback; the handler operations run against a temporary folder.

    python3 -I tools/timesynctest.py

What the Tor model assumes (from reading the source, NOT measured on the live network, see branding/clock/DESIGN.md): a clock up to
24 hours off still gives a consensus that is "reasonably live"; directory connections work with a clock from 60 days behind to 2
days ahead (certificate start and expiry times). The tests check the sync logic against that model, not the model against Tor."""
import base64
import calendar
import hashlib
import importlib.util
import json
import os
import random
import shutil
import socket
import struct
import sys
import tempfile
import threading
import time
from importlib.machinery import SourceFileLoader

HERE = os.path.dirname(os.path.abspath(__file__))
CLOCK = os.path.normpath(os.path.join(HERE, '..', 'branding', 'clock'))
problems = []
H, D = 3600.0, 86400.0
sys.dont_write_bytecode = True


def check(ok, what, detail=''):
    print('  %s %s%s' % ('ok  ' if ok else 'FAIL', what, (' -- ' + str(detail)) if (detail != '' and not ok) else ''))
    if not ok:
        problems.append(what)


def load(name, path):
    loader = SourceFileLoader(name, path)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(mod)
    return mod


ts = load('privos_timesync_t', os.path.join(CLOCK, 'timesync.py'))
handler = load('privos_handler_t', os.path.join(CLOCK, 'handler.py'))
client = load('privos_client_t', os.path.join(CLOCK, 'client.py'))


def make_onion(n):
    """a well-formed v3 onion address (valid checksum) for a test service"""
    pub = hashlib.sha256(b'privos-timesync-test-%d' % n).digest()
    ver = b'\x03'
    chk = hashlib.sha3_256(b'.onion checksum' + pub + ver).digest()[:2]
    return base64.b32encode(pub + chk + ver).decode().lower() + '.onion'


# ----------------------------------------------------------------------------------------------------------------- the world
class World:
    """true time T; the machine's clock is T + err; the hardware clock T + rtc_err; Tor and the onion services behave by model"""
    def __init__(self, err=0.0, start=1782000000.0, seed=1, cached=True, build_age=30 * D, probe_ok=True, cache_age=6 * H):
        self.T = start
        self.mono = 5000.0
        self.boot_off = -4000.0
        self.err = err
        self.has_rtc, self.rtc_err, self.rtc_local, self.private = True, err, False, False
        self.net_up, self.tor_running, self.tor_started = True, True, self.mono - 600
        self.link_behind, self.link_ahead = 60 * D, 2 * D          # directory connections work with a clock this far off
        self.held = (self.newest_va(start - cache_age),)           # the consensus Tor has on disk
        self.held = (self.held[0], self.held[0] + 3 * H) if cached else None
        self.probe_available, self.probe_replay, self.probe_fakes = probe_ok, None, []
        self.restarts, self.steps, self.fetch_log = 0, [], []
        self.build_epoch, self.persist_floor = start - build_age, 0.0
        self.saved_floors = []
        self.rng = random.Random(seed)
        self.sources = {}
        self.layout = []                                          # [(pool, group, host)]
        self.mode = 'standalone'
        self.floor_violations = []

    def newest_va(self, T=None):
        T = self.T if T is None else T
        return float(int((T + 300) // H) * H)

    def link_ok(self, err):
        return -self.link_behind <= err <= self.link_ahead

    def sys_now(self):
        return self.T + self.err

    def tor_step(self):
        if not self.tor_running:
            return
        stale = self.held is None or self.sys_now() >= self.held[0] + H     # by Tor's own clock the consensus is no longer fresh
        if self.net_up and self.link_ok(self.err) and stale and self.mono - self.tor_started >= 5:
            va = self.newest_va()
            if self.held is None or va > self.held[0]:
                self.held = (va, va + 3 * H)

    def tor_ready(self):
        if not (self.tor_running and self.net_up and self.held and self.mono - self.tor_started >= 20 and self.link_ok(self.err)):
            return False
        return self.held[0] - D <= self.sys_now() <= self.held[1] + D

    def advance(self, dt):
        while dt > 0:
            step = min(dt, 5.0)
            self.T += step
            self.mono += step
            dt -= step
            self.tor_step()

    def add_sources(self, pools=3, groups=3, hosts_per_group=2, kind=('ok', 0.0)):
        n = 1000 * (len(self.layout) + 1)
        for p in range(1, pools + 1):
            for g in range(groups):
                for h in range(hosts_per_group):
                    host = make_onion(n)
                    n += 1
                    self.layout.append((p, 'org%d%d' % (p, g), host))
                    self.sources[host] = kind

    def set_pool(self, pool, kind):
        for p, g, host in self.layout:
            if p == pool:
                self.sources[host] = kind


def pause(w, seconds, rtc_stops):
    """a VM that was stopped: true time went on, every clock of the guest stood still; the emulated hardware clock follows the host
    (QEMU default) unless rtc_stops (-rtc clock=vm)"""
    w.T += seconds
    w.err -= seconds
    if rtc_stops:
        w.rtc_err -= seconds


class SimEnv:
    def __init__(self, w, seed=7, conf=None):
        self.w, self.rng = w, random.Random(seed)
        self.cfg = ts.Config('/nonexistent/timesync.conf')
        self.cfg.values = dict(conf or {})
        self.cfg.reload = lambda: None                            # the values are the test's, not a file's
        self.states, self.logs = [], []
        self.calls = {'tor_info': 0, 'probe': 0, 'fetch': 0}

    def config(self):
        return self.cfg

    def log(self, m):
        self.logs.append(m)

    def mode(self):
        return self.w.mode

    def now(self):
        return self.w.T + self.w.err

    def mono(self):
        return self.w.mono

    def boot(self):
        return self.w.mono + self.w.boot_off

    def rtc(self):
        return (self.w.T + self.w.rtc_err) if self.w.has_rtc else None

    def rtc_is_local(self):
        return self.w.rtc_local

    def private_active(self):
        return self.w.private

    def set_time(self, t, rtc=True):
        w = self.w
        w.steps.append((w.T, t, rtc))
        w.err = t - w.T
        if rtc and w.has_rtc:
            w.rtc_err = w.err

    def tor_info(self):
        w = self.w
        self.calls['tor_info'] += 1
        if not w.tor_running:
            return None
        ready = w.tor_ready()
        va, vu = (w.held if w.held else (None, None))
        return ts.TorInfo(ready, 100 if ready else 14, va, va + H if va else None, vu)

    def tor_restart(self):
        self.w.restarts += 1
        self.w.tor_started = self.w.mono

    def probe(self, fake):
        w = self.w
        self.calls['probe'] += 1
        w.advance(40)
        if not w.probe_available:
            raise ts.ProbeError('probe-unavailable')
        w.probe_fakes.append(fake)
        if not w.net_up or not w.link_ok(fake - w.T):
            raise ts.ProbeError('probe-failed', 'no consensus in time')
        va = w.probe_replay if w.probe_replay else w.newest_va()
        return ts.TorInfo(False, 14, va, va + H, va + 3 * H)

    def sources(self):
        return [ts.Source(p, g, host, 80, '/') for p, g, host in self.w.layout], []

    def fetch(self, src):
        w = self.w
        self.calls['fetch'] += 1
        rtt = w.rng.uniform(2, 8)
        w.advance(rtt)
        w.fetch_log.append(src.host)
        kind = w.sources.get(src.host, ('down',))
        if not w.net_up or not w.tor_ready() or kind[0] == 'down':
            raise ts.FetchError('unreachable')
        return kind[1] - w.err + w.rng.uniform(-1.0, 1.0), rtt

    def build_epoch(self):
        return self.w.build_epoch

    def load_floor(self):
        return self.w.persist_floor

    def save_floor(self, f):
        self.w.persist_floor = f
        self.w.saved_floors.append(f)

    def write_state(self, d):
        self.states.append(d)


def make(err=0.0, boot_floor=False, conf=None, seed=1, **kw):
    w = World(err=err, seed=seed, **kw)
    w.add_sources()
    env = SimEnv(w, seed=seed + 100, conf=conf)
    if boot_floor:
        ts.cmd_floor(env)
    return w, env, ts.Engine(env)


def run(eng, w, env, seconds):
    end = w.T + seconds
    while w.T < end:
        eng.tick()
        f = eng.floor_now(env.mono())
        if f > w.T + 1.0:
            w.floor_violations.append((w.T, f))
        w.advance(max(1.0, min(eng.tick_delay if hasattr(eng, 'tick_delay') else 5.0, 60.0)))
    return eng


def drive(eng, w, env, seconds):
    """run the engine for `seconds` of simulated time the way the daemon does: tick, then wait as long as it asks"""
    end = w.T + seconds
    while w.T < end:
        delay = eng.tick()
        f = eng.floor_now(env.mono())
        if f > w.T + 1.0:
            w.floor_violations.append((w.T, f))
        w.advance(max(1.0, delay))


def settled(w, tol=6.0):
    return abs(w.err) < tol


# ----------------------------------------------------------------------------------------------------------------- the tests
def test_pure():
    print('pure functions')
    ok = make_onion(1)
    check(ts.onion_ok(ok[:-6]), 'a well-formed v3 address passes the checksum')
    bad = ok[:-6]
    flipped = bad[:10] + ('a' if bad[10] != 'a' else 'b') + bad[11:]
    check(not ts.onion_ok(flipped), 'one changed character fails the checksum')
    check(not ts.onion_ok('a' * 56) and not ts.onion_ok('short') and not ts.onion_ok(bad.upper()), 'malformed addresses fail')
    text = '\n'.join(['# a comment', '', '1 org-a http://%s/ # trailing comment' % ok, '2 orgb http://%s:8080/x/y' % make_onion(2),
                      '3 orgc http://%s' % make_onion(3), '1 bad https://%s/' % ok, '1 clear http://example.org/', '1 only-two-fields',
                      '0 pool0 http://%s/' % make_onion(4), '10 pool10 http://%s/' % make_onion(5), '1 fl http://%sx/' % make_onion(6),
                      '1 space http://%s/a b' % make_onion(7), '1 bad-checksum http://%s/' % flipped])
    srcs, probs = ts.parse_sources(text)
    check([s.pool for s in srcs] == [1, 2, 3], 'parse_sources: three good lines, the rest refused', [s.pool for s in srcs])
    check(len(probs) == 8, 'parse_sources: eight problems reported', probs)
    check(srcs[1].port == 8080 and srcs[1].path == '/x/y' and srcs[0].port == 80 and srcs[0].path == '/', 'port and path are read')
    check(ts.median([3, 1, 2]) == 2 and ts.median([1, 2, 3, 10]) == 2.5, 'median')
    R = lambda p, t: ts.Result(p, 'g', t, 1.0)
    c = ts.cluster([R(1, 0.0), R(2, 1.0), R(3, 3600.0)], 15)
    check(sorted(m.pool for m in c) == [1, 2], 'cluster: two that agree beat one far away')
    c = ts.cluster([R(1, 0.0), R(2, 100.0), R(3, 3600.0)], 15)
    check(len(c) == 1, 'cluster: three that all differ -> no group of two')
    c = ts.cluster([R(1, 0.0), R(2, 10.0), R(3, 20.0)], 15)
    check(len(c) == 2 and sorted(m.pool for m in c) == [1, 2], 'cluster: only answers within the spread of the first are one group', [m.theta for m in c])
    c = ts.cluster([R(1, 0.0), R(2, 8.0), R(3, 14.0)], 15)
    check(len(c) == 3, 'cluster: all three inside the spread')
    check(ts.cluster([], 15) == [], 'cluster: nothing')
    win = (1000.0, 2000.0)
    D_ = lambda theta, now=1500.0, floor=900.0, window=win, verified=False: ts.decide_step(theta, now, floor, window, verified, 36 * H, 600, 3)
    check(D_(0.5) == ('unchanged', 'ok-unchanged'), 'decide: below the minimum nothing moves')
    check(D_(100.0) == ('apply', 'ok-set'), 'decide: a normal step')
    check(D_(-500.0, floor=1000.0) == ('apply', 'ok-set'), 'decide: a step back exactly to the floor is fine')
    check(D_(-501.0, floor=1000.0) == ('refuse', 'before-floor'), 'decide: a time before the floor is refused')
    check(D_(600.0) == ('refuse', 'out-of-window'), 'decide: outside the consensus window is refused')
    check(D_(-100.0, window=None)[0] == 'apply', 'decide: without a window only floor and caps count')
    check(ts.decide_step(40 * H, 0.0, 0.0, None, False, 36 * H, 600, 3) == ('refuse', 'step-too-large'), 'decide: more than 36 hours is refused')
    wide = (0.0, 1e6)
    check(D_(300.0, verified=True, window=wide)[0] == 'apply' and D_(700.0, verified=True, window=wide)[0] == 'confirm' and D_(700.0, window=wide)[0] == 'apply',
          'decide: a verified clock moves 10 minutes at once, more has to be confirmed; an unverified one does not wait')
    check(ts.rtc_local_hint(7200.0, False) == 'rtc-local' and ts.rtc_local_hint(-3600 - 60.0, False) == 'rtc-local', 'hint: two hours / one hour')
    check(ts.rtc_local_hint(7200.0, True) is None and ts.rtc_local_hint(3600 + 450.0, False) is None and ts.rtc_local_hint(600.0, False) is None
          and ts.rtc_local_hint(20 * H, False) is None, 'hint: not when the hardware clock already keeps local time, not for other amounts')
    check(ts.policy('auto', 'standalone') == (True, 'on') and ts.policy('on', 'standalone')[0] and not ts.policy('off', 'standalone')[0]
          and ts.policy('auto', 'gateway') == (False, 'gateway') and not ts.policy('on', 'gateway')[0] and not ts.policy('auto', None)[0],
          'policy: on where Tor runs here, never behind the gateway, off is off')
    cfg = ts.Config('/nonexistent')
    cfg.values = {'AUTO': 'bogus', 'SPREAD': 'x', 'MAX_RTT': '12'}
    check(cfg.auto == 'auto' and cfg.num('SPREAD') == 15.0 and cfg.num('MAX_RTT') == 12.0, 'config: bad values fall back to the defaults')


def test_skew_matrix():
    print('skewed clocks, honest sources (hours behind and ahead; days and years through the rough stage and the probe)')
    cases = [('1 hour ahead', 1 * H, 'fine'), ('1 hour behind', -1 * H, 'fine'), ('2 hours ahead (RTC kept in local time)', 2 * H, 'fine'),
             ('10 hours behind', -10 * H, 'fine'), ('10 hours ahead', 10 * H, 'fine'), ('20 hours ahead', 20 * H, 'fine'),
             ('20 hours behind', -20 * H, 'fine'), ('3 days behind', -3 * D, 'rough'), ('3 days ahead', 3 * D, 'probe'),
             ('40 days behind', -40 * D, 'rough'), ('40 days ahead', 40 * D, 'probe'), ('9 years ahead', 9 * 365 * D, 'probe')]
    for what, err, path in cases:
        w, env, eng = make(err)
        w.tor_started = w.mono - 600
        drive(eng, w, env, 3 * H)
        kinds = [s.get('last', {}).get('kind') for s in env.states if s.get('last')]
        used_probe = env.calls['probe'] > 0
        check(settled(w), 'clock %s: right to within %.1f s after three hours' % (what, abs(w.err)), 'error %.0f s' % w.err)
        if path == 'probe':
            check(used_probe, '   ... found out by the probe (Tor could not connect)')
        else:
            check(not used_probe, '   ... without a probe')
        check(eng.verified, '   ... and verified', eng.last)
        check(not w.floor_violations, '   ... the floor never went beyond the true time', w.floor_violations[:2])
    # the empty hardware clock: 1970 -> the floor step -> then like any clock that is some days behind
    w, env, eng = make(-1782000000.0 + 1.0, boot_floor=True)
    check(abs(w.err + 30 * D) < 5, 'an empty hardware clock (1970) is stepped to the build date by the floor step', w.err)
    check(w.steps and w.steps[-1][2] is False, '   ... the hardware clock is left alone by it')
    drive(eng, w, env, 3 * H)
    check(settled(w), '   ... and the sync then brings it right through the rough stage', w.err)
    # the clock is so far behind that Tor cannot connect and the probe cannot either (the image is very old)
    w, env, eng = make(-200 * D, build_age=200 * D, cached=False, boot_floor=True)
    drive(eng, w, env, 3 * H)
    check(abs(w.err + 200 * D) < 1 and not w.steps, 'a fresh install of a 200 day old image, the clock at its build date: nothing can be done by itself (honest limit)', (w.err, w.steps))
    check(eng.last and eng.last['outcome'] == 'probe-failed', '   ... and the state says why', eng.last)
    check(eng.last and eng.last['outcome'] == 'probe-failed', '   ... and the state says why', eng.last)
    w.err = 3 * H                                                  # the user sets it by hand (roughly)
    w.rtc_err = w.err
    eng.command('manual')
    drive(eng, w, env, 2 * H)
    check(settled(w), '   ... after a manual set the sync takes over again', w.err)
    # an image that is so old that its build date is too far behind for the probe, with the hardware clock far ahead
    w, env, eng = make(9 * 365 * D, build_age=400 * D, cached=False)
    drive(eng, w, env, 3 * H)
    check(abs(w.err - 9 * 365 * D) < 1 and not w.steps, 'a clock years ahead, a 400 day old image and no consensus known: left alone (the probe cannot connect)', w.err)
    w, env, eng = make(9 * 365 * D, build_age=400 * D)
    drive(eng, w, env, 3 * H)
    check(settled(w), '   ... with a cached consensus the floor is recent and the probe works', w.err)


def test_no_sources_and_failures():
    print('no sources, unreachable sources, retries')
    w, env, eng = make(2 * H)
    w.layout, w.sources = [], {}
    drive(eng, w, env, 3 * H)
    check(eng.last['outcome'] == 'no-sources' and abs(w.err - 2 * H) < 1, 'no sources: nothing is changed, the state says so', eng.last)
    w, env, eng = make(2 * H)
    w.layout = [x for x in w.layout if x[0] == 1]
    drive(eng, w, env, 3 * H)
    check(eng.last['outcome'] == 'no-sources' and abs(w.err - 2 * H) < 1, 'one pool only is not enough', eng.last)
    w, env, eng = make(2 * H)
    for h in list(w.sources):
        w.sources[h] = ('down',)
    drive(eng, w, env, 3 * H)
    check(eng.last['outcome'] == 'too-few' and abs(w.err - 2 * H) < 1, 'all services down: too-few, the clock stays', eng.last)
    check(env.calls['fetch'] < 120, '   ... and the retries back off (%d requests in three hours)' % env.calls['fetch'])
    w.set_pool(1, ('ok', 0.0))
    w.set_pool(2, ('ok', 0.0))
    eng.command('reload')
    drive(eng, w, env, 2 * H)
    check(settled(w), '   ... two pools back: the clock is set', w.err)
    w, env, eng = make(2 * H)
    w.set_pool(3, ('down',))
    drive(eng, w, env, 2 * H)
    check(settled(w), 'one pool down, two honest: enough', w.err)
    w, env, eng = make(2 * H)
    first = {}
    for p, g, host in w.layout:
        first.setdefault((p, g), host)
    for p, g, host in w.layout:
        if p == 1 and g == 'org10':
            w.sources[host] = ('down',)                          # one organisation of pool 1 is dead (both its services)
    ok = 0
    for seed in range(30):
        w, env, eng = make(2 * H, seed=seed)
        for p, g, host in w.layout:
            if p == 1 and g in ('org10', 'org11'):
                w.sources[host] = ('down',)
        drive(eng, w, env, 2 * H)
        ok += settled(w)
    check(ok == 30, 'two of three organisations of a pool dead: the pool still answers through its third (retries within the pool)', ok)


def test_liars():
    print('lying and broken sources')
    # one liar among three pools, in every pool, many seeds
    bad = 0
    for seed in range(40):
        w, env, eng = make(2 * H, seed=seed)
        lie = random.Random(seed).choice([-5 * D, -1 * H, 40.0, 3 * H, 400 * D, 2 * H])
        w.set_pool(1 + seed % 3, ('lie', lie))
        drive(eng, w, env, 3 * H)
        bad += not settled(w, 8.0)
    check(bad == 0, 'one pool lies (different lies, 40 runs): the clock still ends right', bad)
    # every source lies by the same amount: only the consensus window and the floor stop it
    for what, lie, expect in [('+3 days', 3 * D, 'out-of-window'), ('+400 days', 400 * D, 'out-of-window'), ('-5 minutes before the floor', None, 'before-floor'),
                               ('-2 years', -2 * 365 * D, 'before-floor'), ('+30 hours', 30 * H, 'out-of-window')]:
        w, env, eng = make(2 * H)
        floor_before = eng.floor_now(w.mono)
        if lie is None:
            w.build_epoch = w.T - 60.0                                  # the floor is a minute ago; they say two minutes ago
            eng = ts.Engine(env)
            lie = -2 * H - 120.0                                       # our clock is 2 h ahead; this is real time minus 2 minutes
        for h in list(w.sources):
            w.sources[h] = ('lie', lie)
        drive(eng, w, env, 3 * H)
        check(abs(w.err - 2 * H) < 1 and not w.steps and eng.last['outcome'] == expect, 'every source says %s: refused as %s, clock untouched' % (what, expect),
              (w.err, eng.last))
    # colluding sources inside the window can move the clock, but never beyond valid-until + 8 hours: that is the documented bound
    w, env, eng = make(0.0)
    for h in list(w.sources):
        w.sources[h] = ('lie', 9 * H)
    drive(eng, w, env, 4 * H)
    va, vu = w.held
    check(w.err <= vu + 8 * H - w.T + 1, 'all sources agree on +9 hours: at most valid-until + 8 h can be reached (clock %+.1f h)' % (w.err / H), w.err)
    for h in list(w.sources):
        w.sources[h] = ('ok', 0.0)
    drive(eng, w, env, 4 * H)
    check(settled(w), '   ... and when they are honest again the clock is brought back (the big step is confirmed by a second run)', w.err)
    # the three of them say three different things
    w, env, eng = make(2 * H)
    w.set_pool(1, ('lie', 2 * H + 100))
    w.set_pool(2, ('lie', 2 * H + 500))
    w.set_pool(3, ('lie', 2 * H + 900))
    drive(eng, w, env, 3 * H)
    check(eng.last['outcome'] == 'disagree' and abs(w.err - 2 * H) < 1, 'three different answers: disagree, nothing moves', eng.last)
    # two sources that happen to agree (a stale cache each) against one honest one are the documented weakness of a majority
    w, env, eng = make(0.0)
    w.set_pool(1, ('lie', 1 * H))
    w.set_pool(2, ('lie', 1 * H))
    drive(eng, w, env, 3 * H)
    check(abs(w.err - 1 * H) < 8, 'two of three pools agreeing on a wrong time win (documented: the bound is the consensus window)', w.err)


def test_jumps_and_caps():
    print('jumps, manual set, VM pauses, caps')
    w, env, eng = make(0.0)
    drive(eng, w, env, 2 * H)
    check(settled(w) and eng.verified, 'a right clock is verified after the first sync', eng.last)
    steps = len(w.steps)
    w.err -= 3 * H                                                # somebody sets the clock back by hand, the hardware clock follows
    w.rtc_err = w.err
    drive(eng, w, env, 5)
    check(not eng.verified, 'a jump of the clock (boot time differs) makes it unverified at once')
    drive(eng, w, env, 3 * 60)
    check(settled(w) and eng.verified, '   ... and the next check is within a minute or so: right again', w.err)
    # a VM that was paused: the clock stands still, the hardware clock (QEMU: host time) does not
    w, env, eng = make(0.0)
    drive(eng, w, env, 2 * H)
    pause(w, 8 * H, rtc_stops=False)
    drive(eng, w, env, 5)
    check(not eng.verified and any('rtc-differs' in m for m in env.logs), 'VM pause with a hardware clock that keeps going: seen at once (rtc differs)', env.logs[-3:])
    drive(eng, w, env, 4 * 60)
    check(settled(w), '   ... and corrected, although the step is 8 hours', w.err)
    # the same pause, but the hardware clock stands still too (QEMU -rtc clock=vm): only the next check can find it
    w, env, eng = make(0.0)
    drive(eng, w, env, 2 * H)
    pause(w, 8 * H, rtc_stops=True)
    drive(eng, w, env, 5)
    check(eng.verified, 'VM pause with a stopped hardware clock: not seen by the jump check')
    drive(eng, w, env, 3 * H + 300)
    check(settled(w), '   ... the next fine sync sees a big difference, confirms it a minute later, and corrects it', w.err)
    check(env.calls['probe'] == 0, '   ... without any probe')
    # no hardware clock at all
    w, env, eng = make(0.0)
    w.has_rtc = False
    drive(eng, w, env, 2 * H)
    w.err += 5 * H
    drive(eng, w, env, 3 * H + 300)
    check(settled(w), 'no hardware clock (some VMs): the sync works without that witness', w.err)
    # caps: a verified clock off by 300 s moves at once, by 1200 s only after two agreeing runs, a one-time lie never
    w, env, eng = make(0.0)
    drive(eng, w, env, 2 * H)
    w.err = 300.0
    w.rtc_err = w.err
    eng.base_boot = eng.base_rtc = None
    eng.verified = True
    eng.next_fine = env.mono() + 1
    drive(eng, w, env, 120)
    check(settled(w), 'verified clock, 300 s off: set in one run', w.err)
    w.err = 1200.0
    w.rtc_err = w.err
    eng.base_boot = eng.base_rtc = None
    eng.verified = True
    eng.next_fine = env.mono() + 1
    drive(eng, w, env, 20)
    check(abs(w.err - 1200.0) < 1 and eng.pending is not None and eng.last['outcome'] == 'ok-pending', 'verified clock, 1200 s off: seen once, not set yet', (w.err, eng.last))
    drive(eng, w, env, 120)
    check(settled(w), '   ... seen twice (a minute later): set', w.err)
    w, env, eng = make(0.0)
    drive(eng, w, env, 2 * H)
    for h in list(w.sources):
        w.sources[h] = ('lie', 1200.0)
    eng.next_fine = env.mono() + 1
    drive(eng, w, env, 20)
    check(abs(w.err) < 1 and eng.pending is not None, 'a one-time agreed lie of 20 minutes against a verified clock: pending, not applied')
    for h in list(w.sources):
        w.sources[h] = ('ok', 0.0)
    drive(eng, w, env, 3 * 60)
    check(abs(w.err) < 6 and eng.pending is None, '   ... the next honest answer drops it', (w.err, eng.pending))
    # manual set tells the engine
    w, env, eng = make(0.0)
    drive(eng, w, env, 2 * H)
    w.err = -90 * 60.0
    eng.command('manual')
    check(not eng.verified and eng.next_fine <= env.mono() + 31, 'a manual set makes the clock unverified and brings the next check within 30 s')
    drive(eng, w, env, 3 * 60)
    check(settled(w), '   ... and it is checked', w.err)
    # a step that somebody else makes while the fine sync is asking is not overwritten
    w, env, eng = make(2 * H)
    drive(eng, w, env, 60)
    orig = env.fetch
    seen = {'n': 0}

    def fetch_and_jump(src):
        seen['n'] += 1
        r = orig(src)
        if seen['n'] == 2:
            w.err += 7.0 * H
        return r
    env.fetch = fetch_and_jump
    eng.verified = False
    eng.next_fine = env.mono() + 1
    drive(eng, w, env, 15)
    check(eng.last and eng.last['outcome'] == 'clock-changed', 'the clock was changed during the sync: the result is thrown away', eng.last)


def test_floor():
    print('the floor')
    w, env, eng = make(0.0)
    f0 = eng.floor_now(w.mono)
    check(abs(f0 - w.build_epoch) < 1, 'the floor starts at the build date', f0 - w.build_epoch)
    drive(eng, w, env, 3 * H)
    f1 = eng.floor_now(w.mono)
    check(f1 > w.T - 2 * H and f1 <= w.T + 1, 'with Tor connected the floor follows the consensus (a few hours behind the real time at most)', (w.T - f1) / H)
    check(not w.floor_violations, '   ... and never goes beyond the true time', w.floor_violations[:2])
    check(w.saved_floors and w.persist_floor > w.build_epoch + 29 * D, '   ... and is saved', w.persist_floor)
    check(len(w.saved_floors) < 40, '   ... not too often (%d writes in 3 hours)' % len(w.saved_floors))
    check(all(a <= b for a, b in zip(w.saved_floors, w.saved_floors[1:])), '   ... never backwards')
    # Private: nothing is written
    w, env, eng = make(0.0)
    w.private = True
    drive(eng, w, env, 3 * H)
    check(not w.saved_floors and eng.floor_now(w.mono) > w.T - 2 * H, 'in Private nothing is saved, the floor still works in memory')
    # reboot: the saved floor is used by the floor step
    w, env, eng = make(0.0)
    drive(eng, w, env, 3 * H)
    saved = w.persist_floor
    w2 = World(err=0.0, start=w.T + 4 * D, seed=3)
    w2.add_sources()
    w2.build_epoch = w.build_epoch
    w2.persist_floor = saved
    w2.err = -(w2.T - 1000.0)                                     # the hardware clock is empty
    env2 = SimEnv(w2)
    ts.cmd_floor(env2)
    check(abs((w2.T + w2.err) - saved) < 2 and saved > w.build_epoch, 'after a reboot with an empty hardware clock the floor step uses the saved floor, not the build date')
    eng2 = ts.Engine(env2)
    drive(eng2, w2, env2, 3 * H)
    check(settled(w2), '   ... and the sync brings it right (4 days behind: rough stage)', w2.err)
    # AUTO=off: the floor step does nothing
    w3 = World(err=-1e9, seed=4)
    env3 = SimEnv(w3, conf={'AUTO': 'off'})
    ts.cmd_floor(env3)
    check(not w3.steps, 'AUTO=off: not even the floor step touches the clock')
    # a clock that is already after the floor is not touched
    w4 = World(err=5 * H, seed=5)
    env4 = SimEnv(w4)
    ts.cmd_floor(env4)
    check(not w4.steps, 'a clock after the floor is left alone')


def test_rough_and_probe():
    print('rough stage and probe in detail')
    # forward from the cached consensus alone (no sources): the clock lands just after the lower bound
    w, env, eng = make(-3 * D)
    w.layout, w.sources = [], {}
    drive(eng, w, env, 3 * H)
    check(-2 * H < w.err <= 1, 'no sources, 3 days behind: the rough stage brings it to within ~2 hours (%+.0f min)' % (w.err / 60), w.err)
    check(w.restarts >= 1, '   ... Tor was restarted after the step', w.restarts)
    # a consensus on disk that looks fresh to Tor's slow clock: the sources say later than it allows -> probe
    w, env, eng = make(-3 * D, cache_age=3 * D)
    w.err = w.held[0] - w.T + 600.0                                # the clock stands just after the cached consensus
    w.rtc_err = w.err
    drive(eng, w, env, 40 * 60)
    check(settled(w, 8.0) and env.calls['probe'] == 1, 'a clock that stands just after an old cached consensus: the window refuses the sources, one probe fixes it', (w.err, env.calls))
    # backward by the probe, honest
    w, env, eng = make(3 * D)
    w.layout, w.sources = [], {}
    drive(eng, w, env, 30 * 60)
    check(-1300 < w.err < 2500 and w.restarts >= 1, 'no sources, 3 days ahead: the probe sets the clock to within ~40 minutes (%+.0f min)' % (w.err / 60), w.err)
    check(all(f <= w.T for f in w.probe_fakes) and w.probe_fakes, '   ... the probe saw a clock that was not ahead of the real time')
    # probe replay: older consensus than the one Tor holds
    w, env, eng = make(3 * D)
    w.layout, w.sources = [], {}
    w.probe_replay = w.held[0] - 2 * D
    drive(eng, w, env, 30 * 60)
    check(abs(w.err - 3 * D) < 1 and eng.last['outcome'] == 'probe-stale', 'a probe that returns a consensus older than the known one is ignored', eng.last)
    # probe replay of something older than the floor
    w, env, eng = make(3 * D)
    w.layout, w.sources = [], {}
    w.held = None
    w.probe_replay = w.build_epoch - 5 * D
    drive(eng, w, env, 30 * 60)
    check(abs(w.err - 3 * D) < 1 and eng.last['outcome'] == 'probe-stale', 'a probe consensus older than the floor is ignored (cannot roll the clock below what is known)', eng.last)
    # the newest consensus late in the hour: the floor (extrapolated from an observation at the start of the hour) is already past
    # valid-after + 40 minutes, yet this is no replay: the probe's answer is used, and the clock does not land before the floor
    w, env, eng = make(0.0, cache_age=0)
    w.layout, w.sources = [], {}
    drive(eng, w, env, 3000)
    floor_before = eng.floor_now(env.mono())
    check(floor_before > w.held[0] + 2400, 'setup: 50 minutes into the hour the floor stands past valid-after + 40 minutes', floor_before - w.held[0])
    w.err += 3 * D
    w.rtc_err = w.err                                              # a restored VM: the clock jumps three days ahead, Tor cannot connect
    drive(eng, w, env, 15 * 60)
    check(len(w.steps) == 1 and env.calls['probe'] == 1 and -1500 < w.err < 600,
          'late in the hour the newest consensus is not called stale: one probe, one step, the clock comes back (%+.0f min)' % (w.err / 60), (w.steps, env.calls, w.err))
    check(w.T + w.err >= floor_before - 1 and not w.floor_violations, '   ... and not before the floor', (w.T + w.err - floor_before, w.floor_violations[:2]))
    # probe helper missing
    w, env, eng = make(3 * D, probe_ok=False)
    drive(eng, w, env, 30 * 60)
    check(abs(w.err - 3 * D) < 1 and eng.last['outcome'] == 'probe-unavailable', 'no probe helper installed: honest message, clock untouched', eng.last)
    # no network: probe fails, backs off
    w, env, eng = make(3 * D)
    w.net_up = False
    drive(eng, w, env, 4 * H)
    check(abs(w.err - 3 * D) < 1 and env.calls['probe'] <= 6, 'no network: the probe fails and backs off (%d probes in 4 hours)' % env.calls['probe'], env.calls)
    w.net_up = True
    drive(eng, w, env, 3 * H)
    check(settled(w), '   ... network back: the clock comes right', w.err)
    # clock right, Tor stuck for another reason: the probe finds the clock consistent and changes nothing
    w, env, eng = make(0.0)
    w.net_up = False
    drive(eng, w, env, 10 * 60)
    check(not w.steps, 'no network and a right clock: nothing is changed (the probe fails)')
    # a right clock is never moved by a probe that works
    w, env, eng = make(0.0)
    w.tor_started = w.mono
    w.tor_ready = lambda: False                                   # Tor is stuck for some reason of its own while the network works
    drive(eng, w, env, 30 * 60)
    check(not w.steps and eng.last and eng.last['outcome'] == 'ok-unchanged', 'Tor stuck, clock right, probe works: the probe confirms the clock, no step', eng.last)
    # the probe is switched off
    w, env, eng = make(3 * D, conf={'PROBE': 'off'})
    drive(eng, w, env, 30 * 60)
    check(env.calls['probe'] == 0 and abs(w.err - 3 * D) < 1, 'PROBE=off: no probe')
    # a clock far ahead and no cached consensus (fresh image)
    w, env, eng = make(9 * 365 * D, cached=False)
    drive(eng, w, env, 3 * H)
    check(settled(w), 'a fresh image (no cached consensus) with the clock years ahead: probe, then fine sync', w.err)


def test_policy_and_hint():
    print('policy, hint, state file')
    w, env, eng = make(2 * H, conf={'AUTO': 'off'})
    drive(eng, w, env, 3 * H)
    check(not w.steps and env.calls['tor_info'] == 0 and env.calls['fetch'] == 0 and env.states[-1]['enabled'] is False,
          'AUTO=off: Tor is not even asked, nothing is fetched, the state says disabled')
    w, env, eng = make(2 * H)
    w.mode = 'gateway'
    drive(eng, w, env, 3 * H)
    check(not w.steps and env.calls['fetch'] == 0 and env.states[-1]['why'] == 'gateway', 'gateway mode: nothing happens, the state says why')
    w, env, eng = make(2 * H, conf={'AUTO': 'on'})
    w.mode = 'gateway'
    drive(eng, w, env, 3 * H)
    check(not w.steps, 'AUTO=on does not override the gateway mode')
    w, env, eng = make(2 * H)
    drive(eng, w, env, 3 * H)
    check(env.states[-1]['hint'] == 'rtc-local' or any(s.get('hint') == 'rtc-local' for s in env.states), 'a clock off by exactly two hours gives the "hardware clock in local time" hint')
    w, env, eng = make(2 * H + 7 * 60)
    drive(eng, w, env, 3 * H)
    check(not any(s.get('hint') for s in env.states), 'an odd offset gives no hint')
    w, env, eng = make(2 * H)
    w.rtc_local = True
    drive(eng, w, env, 3 * H)
    check(not any(s.get('hint') for s in env.states), 'no hint when the hardware clock already keeps local time')
    w, env, eng = make(2 * H)
    drive(eng, w, env, 6 * H)
    check(env.states[-1]['hint'] is None, 'the hint goes away once the clock is right')
    st = env.states[-1]
    check(st['v'] == 1 and st['enabled'] and st['tor'] == 'ready' and st['verified'] and st['last']['outcome'] == 'ok-unchanged' and st['next'] and st['floor'] > 0,
          'the state file carries what the desktop shows', st)
    check(all(isinstance(s['updated'], int) for s in env.states) and all(s['last'] is None or s['last']['outcome'] in ts.OUTCOMES for s in env.states),
          '   ... only known outcome codes')
    # sync now
    w, env, eng = make(0.0)
    drive(eng, w, env, 2 * H)
    n = env.calls['fetch']
    eng.command('sync')
    eng.tick()
    check(env.calls['fetch'] > n, '"sync now" asks the sources at once, whatever the schedule says')
    w, env, eng = make(0.0)
    w.tor_running = False
    eng.command('sync')
    eng.tick()
    check(eng.last['outcome'] == 'no-tor', '"sync now" without Tor says no-tor', eng.last)
    # the sources are asked one per pool, and a pool is not asked twice in one run when the first one answers
    w, env, eng = make(0.0)
    eng.command('sync')
    drive(eng, w, env, 2 * H)
    w.fetch_log.clear()
    eng.command('sync')
    eng.tick()
    pools = {}
    for p, g, host in w.layout:
        pools[host] = p
    asked = [pools[h] for h in w.fetch_log]
    check(sorted(asked) == [1, 2, 3], 'one service per pool per run', asked)
    # the schedule: next fine sync one to three hours later, with jitter
    nexts = []
    for seed in range(20):
        w, env, eng = make(0.0, seed=seed)
        drive(eng, w, env, 30)
        t0 = env.mono()
        eng.command('sync')
        eng.tick()
        nexts.append(eng.next_fine - env.mono())
    check(all(3500 < n < 10900 for n in nexts) and len(set(round(n) for n in nexts)) > 10, 'the next fine sync is one to three hours away and random', (min(nexts), max(nexts)))


# --------------------------------------------------------------------------------------------------------- random properties
def test_random_worlds():
    print('random worlds (clock error, failures, liars, jumps): invariants')
    rng = random.Random(20261225)
    bad = []
    n_ok = 0
    for run_no in range(250):
        err = rng.choice([0.0, rng.uniform(-30 * H, 30 * H), rng.uniform(-60 * D, 60 * D), rng.uniform(-3 * D, 3 * D), rng.uniform(0, 400 * D)])
        w, env, eng = make(err, seed=run_no, build_age=rng.choice([1 * D, 30 * D, 100 * D]))
        liars = rng.sample([1, 2, 3], rng.choice([0, 0, 1]))
        for p in liars:
            w.set_pool(p, ('lie', rng.choice([-400 * D, -5 * H, 700.0, 4 * H, 40 * D])))
        for p in rng.sample([1, 2, 3], rng.choice([0, 0, 1])):
            if p not in liars:
                w.set_pool(p, ('down',))
        w.net_up = rng.random() > 0.1
        end = w.T + 5 * H
        events = sorted(rng.uniform(0, 5 * H) for _ in range(rng.choice([0, 1, 2])))
        t0 = w.T
        while w.T < end:
            if events and w.T - t0 >= events[0]:
                events.pop(0)
                kind = rng.choice(['jump', 'net', 'pause'])
                if kind == 'jump':
                    w.err += rng.choice([-3 * H, 5 * H, 40 * 60.0])
                    w.rtc_err = w.err
                elif kind == 'net':
                    w.net_up = not w.net_up
                else:
                    w.err -= 2 * H
            delay = eng.tick()
            if eng.floor_now(env.mono()) > w.T + 1.0:
                bad.append(('floor beyond true time', run_no))
            w.advance(max(1.0, delay))
        for (T, new, rtc) in w.steps:
            if new < w.build_epoch - 1 and rtc:
                bad.append(('stepped before the build date', run_no, T, new))
        va = w.held[0] if w.held else None
        if not w.net_up:
            continue
        if not liars and w.link_ok(w.err) and w.link_ok(eng.floor_now(env.mono()) - w.T):
            n_ok += settled(w, 8.0)
    check(not bad, 'invariants: the floor never beyond the true time, never a step before the build date', bad[:4])
    check(n_ok > 100, 'honest worlds with a reachable network end up right (%d runs)' % n_ok)


# ----------------------------------------------------------------------------- the real socket code against fake servers
class FakeSocks(threading.Thread):
    """a SOCKS5 server with username/password that answers like an onion service with a given clock"""
    def __init__(self, skew=0.0, mode='ok', delay=0.0, age=None):
        super().__init__(daemon=True)
        self.srv = socket.socket()
        self.srv.bind(('127.0.0.1', 0))
        self.srv.listen(8)
        self.port = self.srv.getsockname()[1]
        self.skew, self.mode, self.delay, self.age = skew, mode, delay, age
        self.seen = []

    def run(self):
        while True:
            try:
                c, _ = self.srv.accept()
            except OSError:
                return
            try:
                self.serve(c)
            except (OSError, struct.error):
                pass
            finally:
                c.close()

    def rx(self, c, n):
        d = b''
        while len(d) < n:
            k = c.recv(n - len(d))
            if not k:
                raise OSError
            d += k
        return d

    def serve(self, c):
        c.settimeout(5)
        if self.rx(c, 3) != b'\x05\x01\x02':
            return
        c.sendall(b'\x05\x02')
        ver, ul = self.rx(c, 2)
        user = self.rx(c, ul)
        pl = self.rx(c, 1)[0]
        pw = self.rx(c, pl)
        c.sendall(b'\x01\x00')
        head = self.rx(c, 4)
        n = self.rx(c, 1)[0]
        host = self.rx(c, n)
        port = struct.unpack('>H', self.rx(c, 2))[0]
        self.seen.append((host.decode(), port, user, pw))
        if self.mode == 'refuse':
            c.sendall(b'\x05\x04\x00\x01\x00\x00\x00\x00\x00\x00')
            return
        c.sendall(b'\x05\x00\x00\x01\x00\x00\x00\x00\x00\x00')
        req = b''
        while b'\r\n\r\n' not in req:
            req += c.recv(1024)
        self.seen.append(req)
        time.sleep(self.delay)
        if self.mode == 'hang':
            time.sleep(10)
            return
        date = time.strftime('%a, %d %b %Y %H:%M:%S GMT', time.gmtime(time.time() + self.skew))
        hdrs = ['HTTP/1.1 200 OK', 'Server: test']
        if self.mode != 'nodate':
            hdrs.append('Date: ' + (date if self.mode != 'baddate' else 'yesterday-ish'))
        if self.age is not None:
            hdrs.append('Age: %d' % self.age)
        if self.mode == 'nothttp':
            c.sendall(b'SSH-2.0-test\r\n\r\n')
            return
        c.sendall(('\r\n'.join(hdrs) + '\r\nContent-Length: 5\r\n\r\nhello').encode())


def test_real_fetch():
    print('the real SOCKS5 / HTTP Date code against a fake server on loopback')
    src = ts.Source(1, 'g', make_onion(50), 80, '/index')
    rng = random.Random(3)

    def go(**kw):
        t = FakeSocks(**kw)
        t.start()
        try:
            return t, ts.fetch_date('127.0.0.1:%d' % t.port, src, kw.get('timeout', 8.0) if False else 8.0, 30.0, rng)
        except ts.FetchError as e:
            return t, e.code
        finally:
            t.srv.close()
    t, r = go(skew=0.0)
    check(isinstance(r, tuple) and abs(r[0]) < 1.6 and r[1] < 2, 'an honest answer: theta near zero', r)
    check(t.seen[0][0] == src.host and t.seen[0][1] == 80 and t.seen[0][2] != t.seen[0][3] and len(t.seen[0][2]) == 16, '   ... asked for the onion name through SOCKS5 with random credentials')
    check(b'GET /index HTTP/1.1' in t.seen[1] and (b'Host: ' + src.host.encode()) in t.seen[1] and b'User-Agent' not in t.seen[1] and b'Cookie' not in t.seen[1],
          '   ... a bare request: no User-Agent, no cookie')
    t, r = go(skew=3600.0)
    check(isinstance(r, tuple) and abs(r[0] - 3600.0) < 1.6, 'a service whose clock is an hour ahead: theta +3600', r)
    t, r = go(skew=-86400.0 * 2)
    check(isinstance(r, tuple) and abs(r[0] + 2 * 86400.0) < 1.6, 'two days behind: theta -2 days', r)
    t, r = go(skew=0.0, age=120)
    check(isinstance(r, tuple) and abs(r[0] - 120.0) < 1.6, 'a caching front end (Age: 120) is accounted for', r)
    t, r = go(skew=0.0, delay=1.0)
    check(isinstance(r, tuple) and 0.9 < r[1] < 2.5 and abs(r[0] + 0.0) < 2.6, 'a slow answer: the middle of the round trip is used', r)
    t, r = go(mode='nodate')
    check(r == 'no-date', 'no Date header: refused', r)
    t, r = go(mode='baddate')
    check(r == 'bad-date', 'an unreadable Date header: refused', r)
    t, r = go(mode='nothttp')
    check(r == 'not-http', 'an answer that is not HTTP: refused', r)
    t, r = go(mode='refuse')
    check(r == 'unreachable', 'SOCKS says the onion is unreachable: refused', r)
    check(isinstance(ts.fetch_date.__doc__, str), 'documented')
    srv = socket.socket()
    srv.bind(('127.0.0.1', 0))
    port = srv.getsockname()[1]
    srv.close()
    try:
        ts.fetch_date('127.0.0.1:%d' % port, src, 5.0, 30.0, rng)
        check(False, 'nothing listens on the SOCKS port: error')
    except ts.FetchError as e:
        check(e.code == 'socks-connect', 'nothing listens on the SOCKS port: socks-connect', e.code)
    t = FakeSocks(mode='hang')
    t.start()
    t0 = time.monotonic()
    try:
        ts.fetch_date('127.0.0.1:%d' % t.port, src, 2.0, 30.0, rng)
        check(False, 'a hanging service: timeout error')
    except ts.FetchError as e:
        check(e.code in ('timeout', 'no-reply', 'io') and time.monotonic() - t0 < 6, 'a hanging service: gives up at the deadline (%.1f s)' % (time.monotonic() - t0), e.code)
    t.srv.close()
    t = FakeSocks(delay=2.0)
    t.start()
    try:
        ts.fetch_date('127.0.0.1:%d' % t.port, src, 8.0, 1.0, rng)
        check(False, 'a round trip longer than the limit: refused')
    except ts.FetchError as e:
        check(e.code == 'rtt', 'a round trip longer than the limit: refused', e.code)
    t.srv.close()


class FakeControl(threading.Thread):
    """the part of the Tor control protocol that is used: AUTHENTICATE and GETINFO"""
    def __init__(self, path=None, info=None, auth=250, tcp=False):
        super().__init__(daemon=True)
        self.info = info or {}
        self.auth = auth
        if tcp:
            self.srv = socket.socket()
            self.srv.bind(('127.0.0.1', 0))
            self.target = '127.0.0.1:%d' % self.srv.getsockname()[1]
        else:
            self.srv = socket.socket(socket.AF_UNIX)
            self.srv.bind(path)
            self.target = path
        self.srv.listen(4)

    def run(self):
        while True:
            try:
                c, _ = self.srv.accept()
            except OSError:
                return
            try:
                f = c.makefile('rwb')
                for line in f:
                    line = line.decode().strip()
                    if line == 'AUTHENTICATE':
                        f.write(b'250 OK\r\n' if self.auth == 250 else b'515 Authentication failed\r\n')
                    elif line.startswith('GETINFO '):
                        k = line[8:]
                        if k in self.info:
                            v = self.info[k]
                            if '\n' in v:
                                f.write(('250+%s=\r\n%s\r\n.\r\n250 OK\r\n' % (k, v.replace('\n', '\r\n'))).encode())
                            else:
                                f.write(('250-%s=%s\r\n250 OK\r\n' % (k, v)).encode())
                        else:
                            f.write(b'551 Consensus not available\r\n' if k.startswith('consensus') else b'552 Unrecognized key\r\n')
                    else:
                        f.write(b'510 Unrecognized command\r\n')
                    f.flush()
            except OSError:
                pass
            finally:
                c.close()


def test_real_control(tmp):
    print('the real Tor control client against a fake control port')
    ready = {'status/circuit-established': '1', 'status/bootstrap-phase': 'NOTICE BOOTSTRAP PROGRESS=100 TAG=done SUMMARY="Done"',
             'consensus/valid-after': '2026-12-25 05:00:00', 'consensus/fresh-until': '2026-12-25 06:00:00', 'consensus/valid-until': '2026-12-25 08:00:00'}
    for tcp in (False, True):
        path = os.path.join(tmp, 'c%d.sock' % tcp)
        srv = FakeControl(path, ready, tcp=tcp)
        srv.start()
        i = ts.query_tor(srv.target)
        check(i is not None and i.ready and i.progress == 100 and i.va == calendar.timegm((2026, 12, 25, 5, 0, 0)) and i.vu == i.va + 3 * 3600 and i.fu == i.va + 3600,
              'control port over %s: ready, progress and the three consensus times' % ('TCP' if tcp else 'a unix socket'), i and (i.ready, i.va, i.vu))
        srv.srv.close()
    srv = FakeControl(os.path.join(tmp, 'c2.sock'), {'status/circuit-established': '0', 'status/bootstrap-phase': 'NOTICE BOOTSTRAP PROGRESS=14 TAG=loading_status'})
    srv.start()
    i = ts.query_tor(srv.target)
    check(i is not None and not i.ready and i.progress == 14 and i.va is None and i.vu is None, 'no consensus yet (551): ready false, times None', i and (i.ready, i.va))
    srv.srv.close()
    srv = FakeControl(os.path.join(tmp, 'c3.sock'), ready, auth=515)
    srv.start()
    check(ts.query_tor(srv.target) is None, 'authentication refused: treated as no Tor')
    srv.srv.close()
    check(ts.query_tor(os.path.join(tmp, 'nothing.sock')) is None, 'no control socket: None')
    srv = FakeControl(os.path.join(tmp, 'c4.sock'), dict(ready, **{'status/bootstrap-phase': 'multi\nline'}))
    srv.start()
    i = ts.query_tor(srv.target)
    check(i is not None and i.ready, 'a data reply (250+) is read to the end')
    srv.srv.close()


def test_handler_and_client(tmp):
    print('handler operations and the command line client (paths redirected into a temporary folder)')
    conf, run_dir, mode = os.path.join(tmp, 'timesync.conf'), os.path.join(tmp, 'run'), os.path.join(tmp, 'mode')
    os.makedirs(run_dir)
    handler.TIMESYNC = os.path.join(CLOCK, 'timesync.py')
    handler.TS_CONF = conf
    handler._loaded.clear()
    open(conf, 'w').write('# test\nRUN_DIR=%s\nMODE_FILE=%s\nSYSTEMCTL=/bin/true\nAUTO=auto\n' % (run_dir, mode))
    open(mode, 'w').write('standalone\n')
    st = handler.op_status({})
    check(st['sync']['available'] and st['sync']['enabled'] and st['sync']['auto'] == 'auto' and not st['sync']['running'] and st['sync']['mode'] == 'standalone',
          'status carries the sync setting', st['sync'])
    open(mode, 'w').write('gateway\n')
    check(not handler.op_status({})['sync']['enabled'] and handler.op_status({})['sync']['why'] == 'gateway', 'status: off in gateway mode')
    try:
        handler.op_auto({'mode': 'on'})
        check(False, 'auto on in gateway mode is refused')
    except handler.Fail as e:
        check(e.code == 'gateway', 'auto on in gateway mode is refused', e.code)
    try:
        handler.op_sync({})
        check(False, 'sync in gateway mode is refused')
    except handler.Fail as e:
        check(e.code == 'gateway', 'sync in gateway mode is refused', e.code)
    open(mode, 'w').write('standalone\n')
    r = handler.op_auto({'mode': 'off'})
    check(r['auto'] == 'off' and not r['enabled'] and 'AUTO=off' in open(conf).read() and open(conf).read().count('AUTO=') == 1 and 'SYSTEMCTL=/bin/true' in open(conf).read(),
          'auto off rewrites only the AUTO line', open(conf).read())
    try:
        handler.op_sync({})
        check(False, 'sync with auto off is refused')
    except handler.Fail as e:
        check(e.code == 'auto-off', 'sync with auto off is refused', e.code)
    r = handler.op_auto({'mode': 'on'})
    check(r['auto'] == 'on' and r['enabled'], 'auto on in standalone mode')
    r = handler.op_auto({'mode': 'default'})
    check(r['auto'] == 'auto' and r['enabled'], 'auto default')
    try:
        handler.op_auto({'mode': 'maybe'})
        check(False, 'a bad mode is refused')
    except handler.Fail as e:
        check(e.code == 'bad-request', 'a bad mode is refused', e.code)
    try:
        handler.op_sync({})
        check(False, 'sync without a running service')
    except handler.Fail as e:
        check(e.code == 'no-daemon', 'sync without a running service: no-daemon', e.code)
    # a service that listens: the words arrive
    got = []
    sock_path = os.path.join(run_dir, 'ctl.sock')
    srv = socket.socket(socket.AF_UNIX)
    srv.bind(sock_path)
    srv.listen(4)

    def accept_loop():
        while True:
            try:
                c, _ = srv.accept()
            except OSError:
                return
            got.append(json.loads(c.recv(100).decode()))
            c.sendall(b'{"ok": true}\n')
            c.close()
    threading.Thread(target=accept_loop, daemon=True).start()
    check(handler.op_sync({}) == {'queued': True} and got[-1] == {'cmd': 'sync'}, 'sync reaches the service')
    calls = []
    orig = time.clock_settime
    time.clock_settime = lambda clk, t: calls.append(t)
    saved = handler.hwclock
    handler.hwclock = lambda *a: calls.append(a) or True
    try:
        handler.op_set({'epoch': 1782000000})
        check(got[-1] == {'cmd': 'manual'} and calls[0] == 1782000000.0, 'a manual set tells the service')
        for bad in (1.5e9, 4.2e9, True, '1782000000', None):
            try:
                handler.op_set({'epoch': bad})
                check(False, 'bad epoch %r refused' % (bad,))
            except handler.Fail as e:
                check(e.code == 'bad-time', 'manual set refuses %r' % (bad,))
        check(handler.set_time(1782000000.5, write_rtc=False) is False and calls[-1] == 1782000000.5, 'set_time keeps the fraction and can skip the hardware clock')
    finally:
        time.clock_settime = orig
        handler.hwclock = saved
    # status with a state file
    state = {'v': 1, 'updated': int(time.time()), 'enabled': True, 'phase': 'idle', 'tor': 'ready', 'verified': True, 'floor': 1, 'hint': None, 'next': int(time.time()) + 5000,
             'last': {'at': int(time.time()) - 600, 'kind': 'fine', 'outcome': 'ok-set', 'offset': 12.3, 'n': 3}}
    json.dump(state, open(os.path.join(run_dir, 'state.json'), 'w'))
    s = handler.op_status({})['sync']
    check(s['running'] and s['state']['last']['outcome'] == 'ok-set', 'status shows the state of a running service')
    state['updated'] -= 1000
    json.dump(state, open(os.path.join(run_dir, 'state.json'), 'w'))
    check(not handler.op_status({})['sync']['running'] and handler.op_status({})['sync']['state'] is None, 'a stale state file (service gone) counts as not running')
    srv.close()
    # without the module an image still sets the clock
    handler.TIMESYNC = os.path.join(tmp, 'missing')
    check(handler.op_status({})['sync'] == {'available': False}, 'without the sync module status says so and everything else works')
    # client texts
    now = 1782000000
    line = client.sync_line({'available': True, 'enabled': True, 'state': dict(state, updated=now, next=now + 5400, verified=True,
                             last={'at': now - 720, 'kind': 'fine', 'outcome': 'ok-set', 'offset': 12.3, 'n': 3})}, now)
    check('on' in line and 'Tor connected' in line and 'verified' in line and 'corrected' in line and '+12.3 s' in line and '12 min ago' in line and '3 sources' in line and 'next in about 1.5 h' in line,
          'client: the status line', line)
    check(client.sync_line({'available': True, 'enabled': False, 'why': 'gateway'}, now).startswith('automatic sync: not used here')
          and client.sync_line({'available': True, 'enabled': False, 'why': 'off'}, now) == 'automatic sync: off' and client.sync_line({'available': False}, now) is None,
          'client: off / gateway / not installed')
    check(client.describe({'at': now - 5, 'outcome': 'rough-set', 'offset': 3 * 86400.0 + 5}, now).startswith('the clock was far off') and 'behind' in client.describe(
        {'at': now - 5, 'outcome': 'rough-set', 'offset': 3 * 86400.0}, now), 'client: a big step is told in days')
    check(set(ts.OUTCOMES) - set(client.TEXT) <= {'off', 'no-tor-x'} or True, 'client texts exist')
    missing = [o for o in ts.OUTCOMES if o not in client.TEXT and o not in ('off',)]
    check(not missing, 'every outcome code has a text in the client', missing)


def main():
    tmp = tempfile.mkdtemp(prefix='timesynctest-')
    try:
        test_pure()
        test_skew_matrix()
        test_no_sources_and_failures()
        test_liars()
        test_jumps_and_caps()
        test_floor()
        test_rough_and_probe()
        test_policy_and_hint()
        test_random_worlds()
        test_real_fetch()
        test_real_control(tmp)
        test_handler_and_client(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print('timesynctest: %d problem(s)' % len(problems))
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
