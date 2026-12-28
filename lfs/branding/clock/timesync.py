#!/usr/bin/python3 -I
"""privos-timesync: sets the clock through Tor, never through NTP (design and threat model: DESIGN.md next to this file).

    timesync daemon     the service privos-timesync.service (root)
    timesync floor      at boot, before Tor: never run with a clock before the floor (build date / last verified time)
    timesync policy     exit status 0 when automatic sync is on for this computer (ExecCondition of the service)

Two stages, both only while Tor is the way out (standalone mode; behind the Tor gateway the gateway has the clock):
  rough  the signed Tor consensus is an authenticated lower bound of the time (valid-after minus the voting delay). A clock behind
         it is stepped forward. A clock far ahead of reality (Tor cannot bootstrap) is found out by a throw-away "probe" Tor
         that sees a clock which is certainly not ahead (the floor, see timeshift.c): the consensus it fetches says what time it is
         to within about an hour, nobody but the Tor directory authorities is trusted.
  fine   the HTTP Date header of onion services of three pools of independent organisations: one random service per pool, only
         when at least two pools agree to a few seconds, inside what the consensus allows. Seconds, but trusts those services.
Everything is a pure decision function plus a small Engine around an Env object (the real one at the bottom of this file; the test
suite, tools/timesynctest.py, plugs in a simulated clock, Tor and network)."""
import base64
import calendar
import collections
import datetime
import email.utils
import fcntl
import hashlib
import importlib.util
import json
import os
import random
import re
import select
import shutil
import signal
import socket
import struct
import subprocess
import sys
import time
from importlib.machinery import SourceFileLoader

sys.dont_write_bytecode = True

EARLIEST, LATEST = 1704067200, 4102444800         # 2024-01-01 .. 2100-01-01, like the clock handler
CONSENSUS_EARLY = 360     # a signed consensus cannot exist before valid-after minus the voting delay (300 s) and one minute
HI_EXTRA = 8 * 3600       # the fine sync never sets a time later than valid-until plus this
BACK_SLACK = 300          # the clock counts as ahead of a consensus when it is more than this after valid-until
NEWEST_MAX_AGE = 4500     # the newest consensus is at most this old: one hour of freshness plus the time the next one needs to appear
DRIFT = 0.999             # a monotonic clock may run this much fast: the floor is extrapolated with it
PATHS = {                 # every one can be overridden in /etc/privos/timesync.conf (the tests do)
    'TOR_CONTROL': '/run/tor/control', 'TOR_SOCKS': '127.0.0.1:9050', 'TOR_BIN': '/usr/bin/tor', 'TOR_USER': 'tor',
    'STATE_DIR': '/var/lib/privos/timesync', 'RUN_DIR': '/run/privos/timesync',
    'SOURCES': '/etc/privos/timesync-sources.conf', 'SOURCES_DEFAULT': '/usr/share/privos/timesync-sources.conf',
    'BUILD_EPOCH': '/usr/share/privos/build-epoch', 'MODE_FILE': '/run/privos/mode', 'PRIVATE_MARK': '/run/privos/private-active',
    'SHIM': '/usr/lib/privos/timeshift.so', 'TORRC_BRIDGES': '/etc/tor/torrc.d/privos-bridges.conf',
    'HANDLER': '/usr/lib/privos/clock-handler', 'RTC_DEVICE': '/dev/rtc0', 'SYSTEMCTL': '/usr/bin/systemctl',
}
NUM = {                   # seconds unless said otherwise; overridable like PATHS
    'T_STUCK': 120,       # Tor is running but not ready for this long: start the probe
    'ROUGH': 2400,        # a fresh consensus says: now is about valid-after plus this
    'SPREAD': 15,         # two onion answers agree when they differ by at most this
    'MIN_APPLY': 3,       # a smaller difference is left alone
    'MAX_RTT': 30,        # an answer that took longer is not used
    'CAP_FIRST': 36 * 3600,   # largest fine step while the clock is not verified (boot, jump, manual set)
    'CAP_LATER': 600,     # largest fine step of a verified clock; a bigger one has to be seen twice
    'CONFIRM_WITHIN': 900,
    'FINE_MIN': 3600, 'FINE_MAX': 10800, 'FINE_DEADLINE': 240, 'HTTP_TIMEOUT': 75,
    'RETRY_MIN': 300, 'RETRY_MAX': 3600,
    'TICK_FAST': 5, 'TICK_IDLE': 60, 'HEARTBEAT': 600, 'FIRST_FINE': 10,
    'PROBE_TIMEOUT': 150, 'PROBE_SETTLE': 15, 'PROBE_RETRY': 600,
    'JUMP': 5, 'JUMP_RTC': 10,
}
OUTCOMES = ('ok-set', 'ok-unchanged', 'ok-pending', 'rough-set', 'floor-set', 'no-tor', 'tor-not-ready', 'no-sources', 'too-few',
            'disagree', 'out-of-window', 'before-floor', 'step-too-large', 'clock-changed', 'probe-failed', 'probe-unavailable',
            'probe-stale', 'off', 'error')

Source = collections.namedtuple('Source', 'pool group host port path')
Result = collections.namedtuple('Result', 'pool group theta rtt')


class FetchError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


class ProbeError(Exception):
    def __init__(self, code, detail=''):
        super().__init__(detail or code)
        self.code, self.detail = code, detail


class TorInfo:
    """what the control port says: ready = Tor has a circuit; va/fu/vu = valid-after, fresh-until, valid-until of the consensus
    Tor holds (seconds since 1970), None when it has none"""
    def __init__(self, ready=False, progress=0, va=None, fu=None, vu=None):
        self.ready, self.progress, self.va, self.fu, self.vu = ready, progress, va, fu, vu


# ---------------------------------------------------------------------------------------------------------------- pure helpers

def parse_iso(text):
    return calendar.timegm(time.strptime(text.strip(), '%Y-%m-%d %H:%M:%S'))


def onion_ok(host):
    """a v3 onion address: 56 base32 characters, version 3, checksum right (a typo is caught here, not by a timeout)"""
    if not re.fullmatch(r'[a-z2-7]{56}', host):
        return False
    raw = base64.b32decode(host.upper())
    pub, chk, ver = raw[:32], raw[32:34], raw[34:]
    return ver == b'\x03' and hashlib.sha3_256(b'.onion checksum' + pub + ver).digest()[:2] == chk


URL = re.compile(r'http://([a-z2-7]{56})\.onion(?::([0-9]{1,5}))?(/[!-~]*)?')


def parse_sources(text):
    """lines "POOL GROUP URL" (# starts a comment): POOL is a number, services of one organisation share a GROUP, URL is
    http://<v3 onion>[:port][/path]. -> (sources, problems). Clear-web addresses are refused on purpose: nothing but onion services
    is ever asked, and the time of day is never asked of a certificate."""
    out, problems = [], []
    for n, line in enumerate(text.splitlines(), 1):
        line = line.split('#', 1)[0].strip()
        if not line:
            continue
        parts = line.split()
        m = URL.fullmatch(parts[2]) if len(parts) == 3 else None
        port = int(m.group(2) or 80) if m else 0
        if not (m and parts[0].isdigit() and 1 <= int(parts[0]) <= 9 and re.fullmatch(r'[A-Za-z0-9._-]{1,32}', parts[1])
                and 1 <= port <= 65535 and onion_ok(m.group(1))):
            problems.append('line %d is not "POOL GROUP http://<v3 onion address>[:port][/path]"' % n)
            continue
        out.append(Source(int(parts[0]), parts[1], m.group(1) + '.onion', port, m.group(3) or '/'))
    return out, problems


def median(values):
    s = sorted(values)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2.0


def cluster(results, spread):
    """the largest set of answers that lie within `spread` seconds of each other (the tighter one on a tie): what an honest majority
    of services looks like. -> list of Result (empty when there are none)"""
    s = sorted(results, key=lambda r: r.theta)
    best = []
    for i in range(len(s)):
        grp = [s[i]]
        for j in range(i + 1, len(s)):
            if s[j].theta - s[i].theta <= spread:
                grp.append(s[j])
            else:
                break
        width = lambda g: g[-1].theta - g[0].theta
        if len(grp) > len(best) or (len(grp) == len(best) and width(grp) < width(best)):
            best = grp
    return best


def decide_step(theta, now, floor, window, verified, cap_first, cap_later, min_apply):
    """the fine sync: may the clock move by theta? -> (verdict, code); verdict "apply" | "unchanged" | "confirm" | "refuse".
    The new time must not be before the floor and inside the consensus window; an unverified clock may move a long way (it is
    all we have), a verified one only a little at once, a bigger move has to be seen twice (see Engine.fine)."""
    new = now + theta
    if new < floor:
        return 'refuse', 'before-floor'
    if window and not window[0] <= new <= window[1]:
        return 'refuse', 'out-of-window'
    a = abs(theta)
    if a < min_apply:
        return 'unchanged', 'ok-unchanged'
    if a > cap_first:
        return 'refuse', 'step-too-large'
    if verified and a > cap_later:
        return 'confirm', 'ok-pending'
    return 'apply', 'ok-set'


def rtc_local_hint(theta, rtc_is_local):
    """the clock was off by a whole number of quarter hours between 30 minutes and 14 hours: a hardware clock that keeps local
    time (Windows next to PrivOS) looks exactly like that"""
    a = abs(theta)
    if rtc_is_local or not 1800 <= a <= 14 * 3600 + 180:
        return None
    return 'rtc-local' if abs(a - round(a / 900.0) * 900) <= 180 else None


class Config:
    """/etc/privos/timesync.conf: KEY=VALUE lines; AUTO=auto|on|off and the optional overrides of PATHS and NUM"""
    def __init__(self, path):
        self.path = path
        self.values = {}
        self.reload()

    def reload(self):
        values = {}
        try:
            text = open(self.path, encoding='utf-8', errors='replace').read()
        except OSError:
            text = ''
        for line in text.splitlines():
            line = line.strip()
            if line and not line.startswith('#') and '=' in line:
                k, v = line.split('=', 1)
                values[k.strip()] = v.strip()
        self.values = values

    def get(self, name):
        return self.values.get(name, PATHS.get(name, ''))

    def num(self, name):
        try:
            return float(self.values[name]) if name in self.values else float(NUM[name])
        except ValueError:
            return float(NUM[name])

    @property
    def auto(self):
        a = self.values.get('AUTO', 'auto').lower()
        return a if a in ('auto', 'on', 'off') else 'auto'


def policy(auto, mode):
    """-> (enabled, why). Only where a local Tor is the way out (standalone): behind the Tor gateway the gateway has the clock."""
    if auto == 'off':
        return False, 'off'
    if mode == 'standalone':
        return True, 'on'
    return False, 'gateway' if mode == 'gateway' else 'no-mode'


def load_file(name, path):
    loader = SourceFileLoader(name, path)
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


# --------------------------------------------------------------------------------------------------------------------- engine

class Engine:
    """the state machine. tick() looks at everything once and returns after how many seconds it wants to be called again; it never
    sleeps (the real loop and the tests both drive it). All the world is behind self.env."""
    def __init__(self, env):
        self.env = env
        cfg = env.config()
        self.floor = max(env.build_epoch(), env.load_floor(), EARLIEST)
        self.floor_saved = self.floor
        self.anchor = None                 # (lower bound, monotonic time it was seen): the floor grows from there
        self.verified = False              # a fine sync agreed with the clock since the last jump / manual set / boot
        self.tor, self.phase = 'off', 'idle'
        self.enabled, self.why = True, 'on'
        self.stuck_since = self.ready_since = None
        self.next_fine = env.mono() + cfg.num('FIRST_FINE')
        self.fails = 0
        self.pending = None                # (theta, monotonic): a big step seen once
        self.next_probe = 0.0
        self.probe_fails = 0
        self.probe_wanted = False          # the fine sync found the consensus Tor holds too old for the time the sources agree on
        self.sync_requested = False
        self.hint = None
        self.last = None
        self.base_boot = self.base_rtc = None
        self.last_beat = env.mono()

    # --- the floor: a time the real time is certainly not before
    def floor_now(self, mono):
        f = self.floor
        if self.anchor:
            f = max(f, self.anchor[0] + (mono - self.anchor[1]) * DRIFT)
        return f

    def observe(self, info, mono):
        if info and info.va:
            lo = info.va - CONSENSUS_EARLY
            if lo > self.floor_now(mono):
                self.anchor = (lo, mono)

    def beat(self, mono, force=False):
        cfg = self.env.config()
        if not force and mono - self.last_beat < cfg.num('HEARTBEAT'):
            return
        self.last_beat = mono
        f = self.floor_now(mono)
        if f - self.floor_saved >= 60 and not self.env.private_active():
            self.env.save_floor(f)
            self.floor_saved = f
        self.floor = max(self.floor, f)

    # --- what the clock itself tells
    def rebaseline(self):
        self.base_boot = self.base_rtc = None

    def watch_clock(self, now, mono):
        """a jump of the system clock that nobody here made (manual set, VM restored or paused, hardware clock re-read): the clock
        counts as unverified again and a fine sync follows soon. Two witnesses: CLOCK_BOOTTIME (also runs while suspended) and the
        hardware clock (which a VM with the usual QEMU settings keeps in step with the host)."""
        cfg = self.env.config()
        d1 = now - self.env.boot()
        d2 = None
        rtc = self.env.rtc()
        if rtc is not None:
            d2 = now - rtc
        jumped = None
        if self.base_boot is not None and abs(d1 - self.base_boot) > cfg.num('JUMP'):
            jumped = 'clock-set'
        elif self.base_rtc is not None and d2 is not None and abs(d2 - self.base_rtc) > cfg.num('JUMP_RTC'):
            jumped = 'rtc-differs'
        self.base_boot, self.base_rtc = d1, d2
        if jumped:
            self.env.log('the clock jumped (%s): not verified any more' % jumped)
            self.verified = False
            self.pending = None
            self.next_fine = min(self.next_fine, mono + self.env.rng.uniform(5, 60))
        return jumped

    # --- bookkeeping
    def record(self, kind, outcome, theta=None, n=None):
        self.last = {'at': int(self.env.now()), 'kind': kind, 'outcome': outcome,
                     'offset': None if theta is None else round(theta, 1), 'n': n}

    def step(self, target, kind, outcome, restart_tor):
        """the one place that moves the clock"""
        env = self.env
        before = env.now()
        env.set_time(target)
        self.rebaseline()
        self.verified = False if kind != 'fine' else True
        self.pending = None
        env.log('%s step: %+.1f s' % (kind, target - before))
        self.record(kind, outcome, target - before)
        if restart_tor:
            env.tor_restart()
        self.beat(env.mono(), force=True)

    def schedule_ok(self, mono):
        cfg = self.env.config()
        self.fails = 0
        self.next_fine = mono + self.env.rng.uniform(cfg.num('FINE_MIN'), cfg.num('FINE_MAX'))

    def schedule_fail(self, mono, long=False):
        cfg = self.env.config()
        self.fails += 1
        wait = cfg.num('RETRY_MAX') if long else min(cfg.num('RETRY_MIN') * 2 ** (self.fails - 1), cfg.num('RETRY_MAX'))
        self.next_fine = mono + wait * self.env.rng.uniform(1.0, 1.2)

    # --- stage rough
    def rough(self, info, now, mono):
        """the clock is behind a signed consensus: the real time is certainly later. -> True when it was stepped"""
        lo = info.va - CONSENSUS_EARLY
        if now >= lo:
            return False
        target = max(lo + 60, self.floor_now(mono))
        self.step(target, 'rough', 'rough-set', restart_tor=not info.ready)
        return True

    def want_probe(self, info, mono):
        """why a probe: Tor runs but does not become ready (clock too far off for it), or the sources agree on a time that is later
        than the consensus Tor holds allows (the consensus is old: Tor still thinks it is fresh because its clock is behind)"""
        cfg = self.env.config()
        if info is None or mono < self.next_probe or cfg.get('PROBE') == 'off':
            return False
        if self.probe_wanted:
            return True
        return bool(not info.ready and self.stuck_since is not None and mono - self.stuck_since >= cfg.num('T_STUCK'))

    def probe(self, info, mono):
        """ask a throw-away Tor with a clock that is not ahead (the floor) what time the consensus says"""
        env, cfg = self.env, self.env.config()
        why = 'window' if self.probe_wanted else 'stuck'
        self.probe_wanted = False
        self.phase = 'probing'
        self.publish()
        floor = self.floor_now(mono)
        try:
            ev = env.probe(floor)
        except ProbeError as e:
            self.probe_fails += 1
            self.next_probe = env.mono() + min(cfg.num('PROBE_RETRY') * 2 ** (self.probe_fails - 1), 3600)
            env.log('probe: %s %s' % (e.code, e.detail))
            self.record('probe', e.code)
            return False
        mono = env.mono()
        self.next_probe = mono + cfg.num('PROBE_RETRY') * 3
        self.observe(ev, mono)
        if (info is not None and info.va and ev.va < info.va) or ev.va + NEWEST_MAX_AGE < floor:
            self.probe_fails += 1
            self.record('probe', 'probe-stale')          # older than what we already know: a replay or a broken path
            return False
        self.probe_fails = 0
        now = env.now()
        lo = ev.va - CONSENSUS_EARLY
        if lo <= now <= ev.vu + BACK_SLACK:              # the clock is consistent with the consensus: nothing to correct
            if why == 'stuck':                           # ... so the trouble is elsewhere
                self.record('probe', 'ok-unchanged')
            return False
        target = max(self.floor_now(mono), ev.va + cfg.num('ROUGH'))      # never before the floor, whatever the consensus says
        self.step(target, 'rough', 'rough-set', restart_tor=True)
        return True

    # --- stage fine
    def fine(self, info):
        env, cfg = self.env, self.env.config()
        self.phase = 'syncing'
        self.publish()
        mono = env.mono()
        self.sync_requested = False
        sources, problems = env.sources()
        for p in problems:
            env.log('sources: %s' % p)
        pools = {}
        for s in sources:
            pools.setdefault(s.pool, {}).setdefault(s.group, []).append(s)
        if len(pools) < 2:
            self.record('fine', 'no-sources')
            self.schedule_fail(mono, long=True)
            return
        d_start = env.now() - env.boot()
        deadline = mono + cfg.num('FINE_DEADLINE')
        results = []
        for pid in sorted(pools):
            tried = set()
            for _ in range(3):
                left = [g for g in sorted(pools[pid]) if g not in tried]
                if not left or env.mono() > deadline:
                    break
                g = env.rng.choice(left)
                tried.add(g)
                src = env.rng.choice(pools[pid][g])
                try:
                    theta, rtt = env.fetch(src)
                except FetchError as e:
                    env.log('pool %d group %s: %s' % (pid, g, e.code))
                    continue
                results.append(Result(pid, g, theta, rtt))
                break
        mono = env.mono()
        if len({r.pool for r in results}) < 2:
            self.record('fine', 'too-few', n=len(results))
            self.schedule_fail(mono)
            return
        members = cluster(results, cfg.num('SPREAD'))
        if len(members) < 2 or len({m.pool for m in members}) < 2:
            self.record('fine', 'disagree', n=len(results))
            self.schedule_fail(mono)
            return
        theta = median([m.theta for m in members])
        now = env.now()
        if abs((now - env.boot()) - d_start) > 1.0:           # somebody set the clock while we were asking
            self.record('fine', 'clock-changed')
            self.next_fine = mono + 30
            return
        window = (info.va - CONSENSUS_EARLY, info.vu + HI_EXTRA) if info and info.va and info.vu else None
        floor = self.floor_now(mono)
        verdict, code = decide_step(theta, now, floor, window, self.verified, cfg.num('CAP_FIRST'), cfg.num('CAP_LATER'),
                                    cfg.num('MIN_APPLY'))
        if verdict == 'confirm':                               # a big step of a verified clock: has to be seen twice
            p = self.pending
            if p and mono - p[1] <= cfg.num('CONFIRM_WITHIN') and abs(theta - p[0]) <= cfg.num('SPREAD'):
                verdict, code = 'apply', 'ok-set'
            else:
                self.pending = (theta, mono)
                self.next_fine = mono + 60
                self.record('fine', 'ok-pending', theta, len(members))
                return
        self.hint = rtc_local_hint(theta, env.rtc_is_local()) if verdict in ('apply', 'refuse') else self.hint
        if verdict == 'refuse':
            self.record('fine', code, theta, len(members))
            self.schedule_fail(mono)
            if code == 'out-of-window' and window and now + theta > window[1]:
                self.probe_wanted = True             # later than this consensus allows: is it just old?
            return
        if verdict == 'unchanged':
            self.verified = True
            self.pending = None
            if abs(theta) < 60:
                self.hint = None
            self.record('fine', code, theta, len(members))
            self.schedule_ok(mono)
            return
        self.step(now + theta, 'fine', 'ok-set', restart_tor=False)
        self.last['n'] = len(members)
        self.schedule_ok(env.mono())

    # --- the loop body
    def tick(self):
        env = self.env
        cfg = env.config()
        cfg.reload()
        mono, now = env.mono(), env.now()
        self.enabled, self.why = policy(cfg.auto, env.mode())
        if not self.enabled:
            self.phase, self.tor = 'disabled', 'off'
            self.publish()
            return cfg.num('TICK_IDLE')
        self.watch_clock(now, mono)
        info = env.tor_info()
        if info is None:
            self.tor, self.stuck_since, self.ready_since = 'off', None, None
        else:
            if info.ready:
                if self.ready_since is None:
                    self.ready_since = mono
                    if not self.verified:
                        self.next_fine = min(self.next_fine, mono + cfg.num('FIRST_FINE'))
                self.stuck_since = None
                self.tor = 'ready'
            else:
                self.ready_since = None
                if self.stuck_since is None:
                    self.stuck_since = mono
                self.tor = 'starting'
            self.observe(info, mono)
        self.beat(mono)
        self.phase = 'idle' if self.tor == 'ready' else 'waiting-tor'
        stepped = False
        if info is not None and info.va:
            stepped = self.rough(info, now, mono)
            if stepped:
                info = env.tor_info() or info
                mono = env.mono()
        if not stepped and self.want_probe(info, mono):
            stepped = self.probe(info, mono)
            info = env.tor_info() or info
            mono = env.mono()
            self.phase = 'waiting-tor'
        if info is not None and info.ready and (self.sync_requested or mono >= self.next_fine):
            self.fine(info)
            mono = env.mono()
            self.phase = 'idle'
        elif self.sync_requested:
            self.sync_requested = False
            self.record('fine', 'no-tor' if info is None else 'tor-not-ready')
        self.publish()
        if info is None:
            return min(cfg.num('TICK_IDLE'), 15.0)
        if not info.ready or self.sync_requested:
            return cfg.num('TICK_FAST')
        return max(1.0, min(cfg.num('TICK_IDLE'), self.next_fine - mono))

    def command(self, cmd):
        env, mono = self.env, self.env.mono()
        if cmd == 'sync':
            self.sync_requested = True
        elif cmd == 'manual':                    # somebody set the clock by hand
            self.rebaseline()
            self.verified = False
            self.pending = None
            self.next_fine = min(self.next_fine, mono + 30)
        elif cmd == 'reload':
            self.fails = 0
            self.next_fine = min(self.next_fine, mono + 5)
        env.log('command: %s' % cmd)

    def shutdown(self):
        self.beat(self.env.mono(), force=True)

    def publish(self):
        env = self.env
        now, mono = env.now(), env.mono()
        nxt = None
        if self.enabled and self.tor == 'ready':
            nxt = int(round((now + max(0.0, self.next_fine - mono)) / 60.0) * 60)
        env.write_state({'v': 1, 'updated': int(now), 'enabled': self.enabled, 'why': self.why, 'mode': env.mode(),
                         'phase': self.phase, 'tor': self.tor, 'verified': self.verified, 'last': self.last, 'next': nxt,
                         'floor': int(self.floor_now(mono)), 'hint': self.hint})


# ------------------------------------------------------------------------------------------------------------ the real world

class ControlError(Exception):
    pass


class Control:
    """the little of the Tor control protocol that is needed: GETINFO"""
    def __init__(self, target, timeout=5.0):
        if target.startswith('/'):
            self.s = socket.socket(socket.AF_UNIX)
            self.s.settimeout(timeout)
            self.s.connect(target)
        else:
            host, port = target.rsplit(':', 1)
            self.s = socket.create_connection((host, int(port)), timeout=timeout)
            self.s.settimeout(timeout)
        self.buf = b''
        if self.cmd('AUTHENTICATE')[0] != 250:
            raise ControlError('authentication refused')

    def close(self):
        try:
            self.s.close()
        except OSError:
            pass

    def line(self):
        while b'\r\n' not in self.buf:
            chunk = self.s.recv(4096)
            if not chunk:
                raise ControlError('closed')
            self.buf += chunk
            if len(self.buf) > 65536:
                raise ControlError('too long')
        line, self.buf = self.buf.split(b'\r\n', 1)
        return line.decode('utf-8', 'replace')

    def cmd(self, text):
        """-> (code, [data lines]); the data lines of the final "250 OK" are not kept"""
        self.s.sendall(text.encode('utf-8') + b'\r\n')
        data = []
        while True:
            line = self.line()
            if len(line) < 4 or not line[:3].isdigit():
                raise ControlError('bad reply')
            code, sep, rest = int(line[:3]), line[3], line[4:]
            if sep == '+':                                 # a data reply: lines up to a single dot
                body = [rest]
                while True:
                    more = self.line()
                    if more == '.':
                        break
                    body.append(more)
                data.append('\n'.join(body))
            elif sep == '-':
                data.append(rest)
            elif sep == ' ':
                if code != 250:
                    return code, [rest]
                return code, data
            else:
                raise ControlError('bad reply')

    def getinfo(self, key):
        code, data = self.cmd('GETINFO ' + key)
        if code != 250 or not data:
            return None
        first = data[0]
        return first.split('=', 1)[1] if first.startswith(key + '=') else None


def query_tor(target, timeout=5.0):
    """-> TorInfo, or None when nothing answers on the control port"""
    try:
        c = Control(target, timeout)
    except (OSError, ControlError, ValueError):
        return None
    try:
        ready = c.getinfo('status/circuit-established') == '1'
        phase = c.getinfo('status/bootstrap-phase') or ''
        m = re.search(r'PROGRESS=(\d+)', phase)
        vals = {}
        for k in ('valid-after', 'fresh-until', 'valid-until'):
            v = c.getinfo('consensus/' + k)
            vals[k] = parse_iso(v) if v else None
    except (OSError, ControlError, ValueError):
        return None
    finally:
        c.close()
    if vals['valid-after'] is None or vals['valid-until'] is None:
        vals = {k: None for k in vals}
    return TorInfo(ready, int(m.group(1)) if m else 0, vals['valid-after'], vals['fresh-until'], vals['valid-until'])


def recv_exact(s, n, deadline):
    data = b''
    while len(data) < n:
        s.settimeout(max(0.2, deadline - time.monotonic()))
        chunk = s.recv(n - len(data))
        if not chunk:
            raise FetchError('closed')
        data += chunk
    return data


def fetch_date(socks, src, timeout, max_rtt, rng):
    """one HTTP request to an onion service through the Tor SOCKS port (its own circuit: random SOCKS credentials, the port isolates
    on them), only the headers are read. -> (theta, rtt): theta is the number of seconds to ADD to the system clock, estimated from
    the Date header (whole seconds, so half a second is added) and the middle of the round trip"""
    host, port = socks.rsplit(':', 1)
    deadline = time.monotonic() + timeout
    try:
        s = socket.create_connection((host, int(port)), timeout=min(10.0, timeout))
    except OSError:
        raise FetchError('socks-connect')
    with s:
        try:
            user = ('%016x' % rng.getrandbits(64)).encode()
            pw = ('%016x' % rng.getrandbits(64)).encode()
            s.sendall(b'\x05\x01\x02')
            if recv_exact(s, 2, deadline) != b'\x05\x02':
                raise FetchError('socks')
            s.sendall(b'\x01' + bytes([len(user)]) + user + bytes([len(pw)]) + pw)
            if recv_exact(s, 2, deadline) != b'\x01\x00':
                raise FetchError('socks')
            name = src.host.encode()
            s.sendall(b'\x05\x01\x00\x03' + bytes([len(name)]) + name + struct.pack('>H', src.port))
            head = recv_exact(s, 4, deadline)
            if head[0] != 5 or head[1] != 0:
                raise FetchError('unreachable')
            skip = {1: 6, 4: 18}.get(head[3])
            if skip is None:
                skip = recv_exact(s, 1, deadline)[0] + 2
            recv_exact(s, skip, deadline)
            hostline = src.host if src.port == 80 else '%s:%d' % (src.host, src.port)
            req = ('GET %s HTTP/1.1\r\nHost: %s\r\nAccept: */*\r\nConnection: close\r\n\r\n' % (src.path, hostline)).encode()
            rt0, m0 = time.time(), time.monotonic()
            s.sendall(req)
            data, first = b'', None
            while b'\r\n\r\n' not in data and len(data) < 32768:
                s.settimeout(max(0.2, deadline - time.monotonic()))
                chunk = s.recv(4096)
                if not chunk:
                    break
                if first is None:
                    first = time.monotonic()
                data += chunk
        except socket.timeout:
            raise FetchError('timeout')
        except OSError:
            raise FetchError('io')
    if first is None or b'\r\n\r\n' not in data:
        raise FetchError('no-reply')
    rtt = first - m0
    if rtt > max_rtt:
        raise FetchError('rtt')
    lines = data.split(b'\r\n\r\n', 1)[0].decode('latin-1').split('\r\n')
    if not lines[0].startswith('HTTP/1.'):
        raise FetchError('not-http')
    hdrs = {}
    for ln in lines[1:]:
        if ':' in ln:
            k, v = ln.split(':', 1)
            hdrs.setdefault(k.strip().lower(), v.strip())
    if 'date' not in hdrs:
        raise FetchError('no-date')
    try:
        dt = email.utils.parsedate_to_datetime(hdrs['date'])
        if dt.tzinfo is None or dt.utcoffset() != datetime.timedelta(0):
            raise ValueError
        date = dt.timestamp()
        age = int(hdrs['age']) if re.fullmatch(r'[0-9]{1,7}', hdrs.get('age', '')) else 0      # a cache: Date + Age is "now"
    except (ValueError, TypeError):
        raise FetchError('bad-date')
    return date + age + 0.5 - (rt0 + rtt / 2.0), rtt


def ensure_dir(path, mode):
    """the directory is there with exactly this mode: a stricter umask must not decide it (the run directory has to be readable for the
    Private session and, for the probe, traversable for the user tor)"""
    os.makedirs(path, exist_ok=True)
    os.chmod(path, mode)


class RealEnv:
    def __init__(self, conf='/etc/privos/timesync.conf'):
        self.cfg = Config(conf)
        self.rng = random.SystemRandom()
        self._handler = None
        self._written = (None, 0.0)

    def config(self):
        return self.cfg

    def log(self, msg):
        print('privos-timesync: %s' % msg, file=sys.stderr, flush=True)

    def handler(self):
        if self._handler is None:
            self._handler = load_file('privos_clock_handler', self.cfg.get('HANDLER'))
        return self._handler

    def mode(self):
        try:
            m = open(self.cfg.get('MODE_FILE')).read().strip()
        except OSError:
            return None
        return m if m in ('standalone', 'gateway') else None

    def now(self):
        return time.time()

    def mono(self):
        return time.monotonic()

    def boot(self):
        return time.clock_gettime(time.CLOCK_BOOTTIME)

    def rtc(self):
        """the hardware clock as seconds (as if it kept UTC; only the changes matter) or None"""
        try:
            fd = os.open(self.cfg.get('RTC_DEVICE'), os.O_RDONLY)
        except OSError:
            return None
        try:
            buf = fcntl.ioctl(fd, 0x80247009, b'\0' * 36)             # RTC_RD_TIME
            sec, mi, hour, mday, mon, year = struct.unpack('9i', buf)[:6]
            return float(calendar.timegm((year + 1900, mon + 1, mday, hour, mi, sec)))
        except (OSError, ValueError, OverflowError):
            return None
        finally:
            os.close(fd)

    def rtc_is_local(self):
        try:
            return self.handler().rtc_mode() == 'local'
        except Exception:
            return False

    def set_time(self, t, rtc=True):
        self.handler().set_time(t, write_rtc=rtc)

    def private_active(self):
        return os.path.exists(self.cfg.get('PRIVATE_MARK'))

    def tor_info(self):
        return query_tor(self.cfg.get('TOR_CONTROL'))

    def tor_restart(self):
        try:
            subprocess.run([self.cfg.get('SYSTEMCTL'), 'restart', '--no-block', 'tor.service'], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
        except (OSError, subprocess.TimeoutExpired):
            self.log('could not restart tor.service')

    def sources(self):
        for key in ('SOURCES', 'SOURCES_DEFAULT'):                     # the user's list replaces the shipped one
            path = self.cfg.get(key)
            try:
                text = open(path, encoding='utf-8', errors='replace').read()
            except OSError:
                continue
            return parse_sources(text)
        return [], []

    def fetch(self, src):
        c = self.cfg
        return fetch_date(c.get('TOR_SOCKS'), src, c.num('HTTP_TIMEOUT'), c.num('MAX_RTT'), self.rng)

    def build_epoch(self):
        try:
            return float(int(open(self.cfg.get('BUILD_EPOCH')).read().strip()))
        except (OSError, ValueError):
            return 0.0

    def floor_path(self):
        return os.path.join(self.cfg.get('STATE_DIR'), 'floor')

    def load_floor(self):
        try:
            v = float(int(open(self.floor_path()).read().split()[0]))
        except (OSError, ValueError, IndexError):
            return 0.0
        return v if EARLIEST <= v <= LATEST else 0.0

    def save_floor(self, f):
        try:
            os.makedirs(self.cfg.get('STATE_DIR'), mode=0o700, exist_ok=True)
            tmp = self.floor_path() + '.tmp'
            with open(tmp, 'w') as fh:
                fh.write('%d\n' % int(f))
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.floor_path())
        except OSError as e:
            self.log('cannot save the floor: %s' % e)

    def write_state(self, d):
        key = json.dumps({k: v for k, v in d.items() if k != 'updated'}, sort_keys=True)
        if key == self._written[0] and time.monotonic() - self._written[1] < 60:
            return
        run = self.cfg.get('RUN_DIR')
        try:
            ensure_dir(run, 0o755)
            path = os.path.join(run, 'state.json')
            tmp = path + '.tmp'
            with open(tmp, 'w') as fh:
                json.dump(d, fh)
            os.chmod(tmp, 0o644)
            os.replace(tmp, path)
            self._written = (key, time.monotonic())
        except OSError as e:
            self.log('cannot write the state: %s' % e)

    def probe(self, fake_time):
        """a second Tor of its own (user tor, everything under RUN_DIR on tmpfs) with a clock that starts at fake_time (timeshift.so).
        Its consensus is only read, never used for anything else. -> TorInfo (consensus times only)"""
        import pwd
        c = self.cfg
        tor_bin, shim = c.get('TOR_BIN'), c.get('SHIM')
        if not (os.access(tor_bin, os.X_OK) and os.path.exists(shim)):
            raise ProbeError('probe-unavailable')
        try:
            pw = pwd.getpwnam(c.get('TOR_USER'))
        except KeyError:
            raise ProbeError('probe-unavailable')
        ensure_dir(c.get('RUN_DIR'), 0o755)
        base = os.path.join(c.get('RUN_DIR'), 'probe')
        shutil.rmtree(base, ignore_errors=True)
        os.makedirs(os.path.join(base, 'data'), mode=0o700)
        for p in (base, os.path.join(base, 'data')):
            os.chown(p, pw.pw_uid, pw.pw_gid)
        os.chmod(base, 0o700)
        control = os.path.join(base, 'control')
        lines = ['DataDirectory %s/data' % base, 'ControlSocket %s' % control, 'SocksPort 0', 'Log notice file %s/tor.log' % base,
                 'SafeLogging 1', 'AvoidDiskWrites 1', 'ClientUseIPv6 0', 'ClientOnly 1']
        if os.path.exists(c.get('TORRC_BRIDGES')):
            lines.append('%%include %s' % c.get('TORRC_BRIDGES'))
        torrc = os.path.join(base, 'torrc')
        with open(torrc, 'w') as fh:
            fh.write('\n'.join(lines) + '\n')
        os.chown(torrc, pw.pw_uid, pw.pw_gid)
        env = {'PATH': '/usr/bin:/bin', 'LD_PRELOAD': shim, 'PRIVOS_FAKE_TIME': str(int(fake_time))}
        # what Tor says before it has a log file (a refused option, a directory it may not use) goes to a file that only root can open
        errfile = os.open(os.path.join(base, 'stderr.txt'), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            proc = subprocess.Popen([tor_bin, '-f', torrc], user=pw.pw_uid, group=pw.pw_gid, extra_groups=[], env=env,
                                    stdin=subprocess.DEVNULL, stdout=errfile, stderr=errfile,
                                    start_new_session=True, close_fds=True)
        except OSError as e:
            shutil.rmtree(base, ignore_errors=True)
            raise ProbeError('probe-failed', str(e))
        finally:
            os.close(errfile)
        try:
            end = time.monotonic() + c.num('PROBE_TIMEOUT')
            got, settle = None, None
            while time.monotonic() < end:
                if proc.poll() is not None:
                    raise ProbeError('probe-failed', 'the probe Tor exited: %s' % self.tail(base))
                info = query_tor(control, 4.0) if os.path.exists(control) else None
                if info and info.va:
                    if got is None:
                        settle = time.monotonic() + c.num('PROBE_SETTLE')
                    if got is None or info.va > got.va:
                        got = info
                    if time.monotonic() >= settle:
                        break
                time.sleep(2.0)
            if got is None:
                raise ProbeError('probe-failed', 'no consensus in time: %s' % self.tail(base))
            return got
        finally:
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try:
                    proc.send_signal(sig)
                    proc.wait(timeout=8)
                    break
                except (ProcessLookupError, PermissionError):
                    break
                except subprocess.TimeoutExpired:
                    continue
            shutil.rmtree(base, ignore_errors=True)

    @staticmethod
    def tail(base):
        """the last lines Tor wrote: its log, or (before it had one) what it said on the terminal"""
        for name in ('tor.log', 'stderr.txt'):
            try:
                text = open(os.path.join(base, name), errors='replace').read().strip()
            except OSError:
                continue
            if text:
                return ' / '.join(text.split('\n')[-3:])[:300]
        return ''


# ------------------------------------------------------------------------------------------------------------- the commands

def cmd_floor(env):
    cfg = env.config()
    if cfg.auto == 'off':
        return 0
    floor = max(env.build_epoch(), env.load_floor())
    now = env.now()
    if floor and now < floor:
        try:
            env.set_time(float(floor), rtc=False)
        except Exception as e:
            env.log('floor: cannot set the clock: %s' % e)
            return 1
        env.log('the clock was %d s before the floor: set forward (hardware clock untouched)' % int(floor - now))
    return 0


def cmd_policy(env):
    return 0 if policy(env.config().auto, env.mode())[0] else 1


def serve(env, engine):
    path = os.path.join(env.config().get('RUN_DIR'), 'ctl.sock')
    ensure_dir(os.path.dirname(path), 0o755)
    try:
        os.remove(path)
    except OSError:
        pass
    old = os.umask(0o177)
    srv = socket.socket(socket.AF_UNIX)
    try:
        srv.bind(path)
    finally:
        os.umask(old)
    os.chmod(path, 0o600)
    srv.listen(4)
    signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))
    try:
        while True:
            try:
                delay = engine.tick()
            except Exception as e:                     # one bad tick must not end the service; the next one tries again
                env.log('tick failed: %s: %s' % (type(e).__name__, str(e)[:200]))
                delay = 30.0
            end = time.monotonic() + delay
            while True:
                left = end - time.monotonic()
                if left <= 0 or not select.select([srv], [], [], left)[0]:
                    break
                conn, _ = srv.accept()
                with conn:
                    conn.settimeout(2.0)
                    try:
                        req = json.loads(conn.recv(512).split(b'\n', 1)[0].decode('utf-8'))
                        cmd = req.get('cmd') if isinstance(req, dict) else None
                    except (OSError, ValueError):
                        cmd = None
                    ok = cmd in ('sync', 'manual', 'reload')
                    if ok:
                        engine.command(cmd)
                    try:
                        conn.sendall((json.dumps({'ok': ok}) + '\n').encode())
                    except OSError:
                        pass
                    if ok:
                        break
    finally:
        engine.shutdown()
        for p in (path, os.path.join(env.config().get('RUN_DIR'), 'state.json')):
            try:
                os.remove(p)
            except OSError:
                pass


def main(argv):
    env = RealEnv(os.environ.get('PRIVOS_TIMESYNC_CONF', '/etc/privos/timesync.conf'))
    cmd = argv[0] if argv else ''
    if cmd == 'daemon':
        serve(env, Engine(env))
        return 0
    if cmd == 'floor':
        return cmd_floor(env)
    if cmd == 'policy':
        return cmd_policy(env)
    print(__doc__)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
