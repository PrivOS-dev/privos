#!/usr/bin/python3 -I
"""privos-clock handler (root): the clock of the computer for the desktop user.

One request per connection on /run/privos/clock.sock (systemd socket, only the group "power" may connect, see stage2/91-clock.sh):
a JSON object on one line, one JSON line back: {"ok": true, ...} or {"ok": false, "error": CODE, "message": TEXT}.

  {"op": "status"}                          time (seconds since 1970, UTC), zone (the time zone of the whole system), rtc ("utc" or
                                            "local": how the hardware clock is kept), rtc_present
  {"op": "set", "epoch": N}                 set the system clock and the hardware clock
  {"op": "zone", "name": "Europe/Berlin"}   the time zone of the whole system (/etc/localtime)
  {"op": "rtc", "mode": "local" | "utc"}    the hardware clock keeps UTC (Linux) or local time (Windows: needed when both are installed)
  {"op": "sync"}                            check the clock through Tor now (the automatic sync, see timesync.py and DESIGN.md)
  {"op": "auto", "mode": "on"|"off"|"default"}   switch the automatic sync; "status" also carries its state in "sync"

Tor needs a clock that is right to within a few hours: this is how it is set by hand, how a computer that also runs Windows is made
to agree with it, and how the automatic sync (through Tor, never NTP) is switched and asked.
"""
import importlib.util
import json
import os
import re
import socket
import struct
import subprocess
import sys
import time
from importlib.machinery import SourceFileLoader

sys.dont_write_bytecode = True

ZONEINFO = '/usr/share/zoneinfo'
ADJTIME = '/etc/adjtime'
LOCALTIME = '/etc/localtime'
HWCLOCK = '/usr/sbin/hwclock'
EARLIEST, LATEST = 1704067200, 4102444800          # 2024-01-01 .. 2100-01-01: nothing outside is a clock somebody wants to set
MAX_LINE = 1024
TIMESYNC = '/usr/lib/privos/timesync'              # the sync module (stage2/95-timesync.sh), loaded when it is needed
TS_CONF = '/etc/privos/timesync.conf'


class Fail(Exception):
    def __init__(self, code, message=''):
        super().__init__(message or code)
        self.code, self.message = code, message or code


def zone_path(name):
    """/etc/localtime will point at this path (like `timedatectl set-timezone` does), or None. Only names made of letters, digits,
    _ + - and up to two slashes; the file must resolve to a real zone file (TZif) inside the zoneinfo folder, so that
    /etc/localtime can never point anywhere else"""
    if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9_+\-]+(/[A-Za-z0-9_+\-]+){0,2}', name):
        return None
    link = os.path.join(ZONEINFO, name)
    path = os.path.realpath(link)
    if not path.startswith(ZONEINFO + '/') or not os.path.isfile(path):
        return None
    try:
        with open(path, 'rb') as f:
            return link if f.read(4) == b'TZif' else None
    except OSError:
        return None


def current_zone():
    """the zone /etc/localtime points at, as the name the user chose ("Europe/Berlin"); UTC when it is not a link into zoneinfo"""
    try:
        target = os.readlink(LOCALTIME)
    except OSError:
        return 'UTC'
    m = re.search(r'/zoneinfo/(.+)$', target)
    return m.group(1) if m else 'UTC'


def rtc_mode():
    try:
        lines = open(ADJTIME).read().split('\n')
        return 'local' if len(lines) >= 3 and lines[2].strip().upper() == 'LOCAL' else 'utc'
    except OSError:
        return 'utc'


def write_adjtime(mode):
    """how the hardware clock is kept, in the file hwclock and systemd read (the drift figures start again)"""
    tmp = ADJTIME + '.tmp'
    with open(tmp, 'w') as f:
        f.write('0.0 0 0.0\n0\n%s\n' % ('LOCAL' if mode == 'local' else 'UTC'))
    os.replace(tmp, ADJTIME)


def hwclock(*args):
    """-> True when the hardware clock was written. A computer or VM without one is not an error for the caller."""
    if not os.path.exists(HWCLOCK):
        return False
    try:
        r = subprocess.run([HWCLOCK] + list(args), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return False
    if r.returncode != 0:
        print('privos-clock handler: hwclock said: %s' % r.stderr.decode('utf-8', 'replace').strip()[:160], file=sys.stderr)
    return r.returncode == 0


def rtc_present():
    return os.path.exists('/dev/rtc0') or os.path.exists('/dev/rtc')


def set_time(epoch, write_rtc=True):
    """step the system clock to epoch (seconds, may have a fraction) and, as /etc/adjtime says, the hardware clock; used by the
    manual set here and by the automatic sync (timesync.py). -> True when the hardware clock was written"""
    if not isinstance(epoch, (int, float)) or isinstance(epoch, bool) or not EARLIEST <= epoch <= LATEST:
        raise Fail('bad-time', 'That date and time cannot be set.')
    time.clock_settime(time.CLOCK_REALTIME, float(epoch))
    return hwclock('--systohc', '--localtime' if rtc_mode() == 'local' else '--utc') if write_rtc else False


_loaded = {}


def timesync():
    """the sync module, or None when it is not installed (an image without it still sets the clock by hand)"""
    if TIMESYNC not in _loaded:
        try:
            loader = SourceFileLoader('privos_timesync', TIMESYNC)
            mod = importlib.util.module_from_spec(importlib.util.spec_from_loader('privos_timesync', loader))
            loader.exec_module(mod)
            _loaded[TIMESYNC] = mod
        except (OSError, ImportError, SyntaxError):
            _loaded[TIMESYNC] = None
    return _loaded[TIMESYNC]


def tell_daemon(ts, cmd):
    """one word to the sync service (root only socket). True when it was handed over; the service answers whenever it is back from
    what it is doing"""
    path = os.path.join(ts.Config(TS_CONF).get('RUN_DIR'), 'ctl.sock')
    try:
        s = socket.socket(socket.AF_UNIX)
        s.settimeout(2)
        s.connect(path)
        s.sendall((json.dumps({'cmd': cmd}) + '\n').encode())
        try:
            s.recv(64)
        except OSError:
            pass
        s.close()
        return True
    except OSError:
        return False


def netmode():
    """"standalone" (Tor runs here), "gateway" (the Tor gateway VM does) or None (not known)"""
    ts = timesync()
    try:
        m = open(ts.Config(TS_CONF).get('MODE_FILE') if ts else '/run/privos/mode').read().strip()
    except OSError:
        return None
    return m if m in ('standalone', 'gateway') else None


def sync_info():
    """what the desktop shows about the automatic sync: the setting, whether it is in force here, and what the service last wrote"""
    ts = timesync()
    if ts is None:
        return {'available': False}
    cfg = ts.Config(TS_CONF)
    mode = netmode()
    enabled, why = ts.policy(cfg.auto, mode)
    info = {'available': True, 'auto': cfg.auto, 'enabled': enabled, 'why': why, 'mode': mode, 'running': False, 'state': None}
    try:
        with open(os.path.join(cfg.get('RUN_DIR'), 'state.json')) as f:
            state = json.load(f)
        if isinstance(state, dict) and isinstance(state.get('updated'), (int, float)) and abs(time.time() - state['updated']) < 180:
            info['running'], info['state'] = True, state
    except (OSError, ValueError):
        pass
    return info


def write_conf_value(path, key, value):
    """KEY=value in a KEY=value file: the line is replaced (or added), everything else stays"""
    try:
        lines = open(path, encoding='utf-8').read().split('\n')
    except OSError:
        lines = []
    while lines and lines[-1] == '':
        lines.pop()
    for i, line in enumerate(lines):
        if line.split('=', 1)[0].strip() == key and '=' in line:
            lines[i] = '%s=%s' % (key, value)
            break
    else:
        lines.append('%s=%s' % (key, value))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def op_status(req):
    return {'time': int(time.time()), 'zone': current_zone(), 'rtc': rtc_mode(), 'rtc_present': rtc_present(), 'sync': sync_info()}


def op_set(req):
    epoch = req.get('epoch')
    if not isinstance(epoch, int) or isinstance(epoch, bool) or not EARLIEST <= epoch <= LATEST:
        raise Fail('bad-time', 'That date and time cannot be set.')
    saved = set_time(epoch)
    ts = timesync()
    if ts is not None:
        tell_daemon(ts, 'manual')               # the sync service must not take this for something it did itself
    return {'rtc_written': saved}


def op_sync(req):
    ts = timesync()
    if ts is None:
        raise Fail('no-sync', 'This system has no automatic time sync.')
    info = sync_info()
    if not info['enabled']:
        raise Fail('gateway' if info['why'] == 'gateway' else 'auto-off',
                   'The Tor gateway has the clock here.' if info['why'] == 'gateway' else 'The automatic sync is off.')
    if not tell_daemon(ts, 'sync'):
        raise Fail('no-daemon', 'The sync service is not running (yet).')
    return {'queued': True}


def op_auto(req):
    mode = req.get('mode')
    if mode not in ('on', 'off', 'default'):
        raise Fail('bad-request', 'The automatic sync is "on", "off" or "default".')
    ts = timesync()
    if ts is None:
        raise Fail('no-sync', 'This system has no automatic time sync.')
    net = netmode()
    if mode == 'on' and net != 'standalone':
        raise Fail('gateway', 'Not here: Tor does not run on this computer (the Tor gateway has the clock).')
    value = 'auto' if mode == 'default' else mode
    write_conf_value(TS_CONF, 'AUTO', value)
    enabled, why = ts.policy(value, net)
    cfg = ts.Config(TS_CONF)
    try:
        subprocess.run([cfg.get('SYSTEMCTL'), 'start' if enabled else 'stop', '--no-block', 'privos-timesync.service'],
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        pass
    return {'auto': value, 'enabled': enabled, 'why': why}


def op_zone(req):
    path = zone_path(req.get('name'))
    if path is None:
        raise Fail('bad-zone', 'That time zone does not exist.')
    tmp = LOCALTIME + '.tmp'
    if os.path.lexists(tmp):
        os.remove(tmp)
    os.symlink(path, tmp)
    os.replace(tmp, LOCALTIME)
    return {'zone': current_zone()}


def op_rtc(req):
    mode = req.get('mode')
    if mode not in ('local', 'utc'):
        raise Fail('bad-request', 'The hardware clock keeps "local" or "utc".')
    write_adjtime(mode)
    saved = hwclock('--systohc', '--localtime' if mode == 'local' else '--utc')
    return {'rtc': mode, 'rtc_written': saved}


OPS = {'status': op_status, 'set': op_set, 'zone': op_zone, 'rtc': op_rtc, 'sync': op_sync, 'auto': op_auto}


def main():
    sock = socket.socket(fileno=os.dup(0))
    sock.settimeout(10)
    try:
        uid = struct.unpack('3i', sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize('3i')))[1]
        data = b''
        while b'\n' not in data and len(data) < MAX_LINE:
            chunk = sock.recv(512)
            if not chunk:
                break
            data += chunk
        if uid < 1000 and uid != 0:
            raise Fail('denied', 'Not allowed.')
        try:
            req = json.loads(data.split(b'\n', 1)[0].decode('utf-8'))
        except ValueError:
            raise Fail('bad-request', 'Unreadable request.')
        if not isinstance(req, dict) or req.get('op') not in OPS:
            raise Fail('bad-request', 'Unknown request.')
        reply = {'ok': True}
        reply.update(OPS[req['op']](req))
    except Fail as e:
        reply = {'ok': False, 'error': e.code, 'message': e.message}
    except Exception as e:
        print('privos-clock handler: %s' % type(e).__name__, file=sys.stderr)
        reply = {'ok': False, 'error': 'error', 'message': 'Something went wrong.'}
    try:
        sock.sendall((json.dumps(reply) + '\n').encode('utf-8'))
    except OSError:
        pass


if __name__ == '__main__':
    main()
