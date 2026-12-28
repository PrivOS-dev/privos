#!/usr/bin/python3 -I
"""privos-clock - the clock of the computer (the desktop's Settings > Language and time does the same).

    privos-clock status                          the system time, the time zone of the system, how the hardware clock is kept,
                                                 and what the automatic sync did last
    privos-clock set "2026-12-24 14:05[:30]"     set the clock; the time is read in the time zone this shell shows (see `date`)
    privos-clock zone Europe/Berlin              the time zone of the whole system
    privos-clock rtc local | utc                 the hardware clock keeps local time (for a computer that also runs Windows) or UTC
    privos-clock sync [--wait]                   check the clock through Tor now (never NTP); --wait prints what came out
    privos-clock auto on | off | default | status   the automatic sync: default = on where Tor runs on this computer, off behind
                                                 the Tor gateway
    privos-clock raw                             (for programs) one JSON request on standard input, the JSON answer on standard output

Add --json to any command for the raw answer. Needs the group "power" (the desktop user is in it)."""
import json, socket, sys, time

SOCK = '/run/privos/clock.sock'
TEXT = {
    'ok-set': 'the clock was corrected',
    'ok-unchanged': 'the clock is right',
    'ok-pending': 'a big difference was seen once; checking again in a minute',
    'rough-set': 'the clock was far off: it was set from the Tor network (it can still be off by about an hour until a second check)',
    'floor-set': 'the clock was before the last known time and was set forward',
    'no-tor': 'Tor does not run',
    'tor-not-ready': 'Tor is not connected yet',
    'no-sources': 'no time sources are configured (at least two pools are needed)',
    'too-few': 'too few time sources answered',
    'disagree': 'the time sources do not agree',
    'out-of-window': 'the time sources say something the Tor consensus does not allow; ignored',
    'before-floor': 'the time sources say a time before the last known time; ignored',
    'step-too-large': 'the clock is off by more than 36 hours; set it by hand',
    'clock-changed': 'the clock was changed meanwhile',
    'probe-failed': 'the time could not be found through Tor (no network, or Tor cannot connect)',
    'probe-unavailable': 'the helper that finds the time through Tor is missing',
    'probe-stale': 'Tor offered only an older consensus than the one already known; ignored',
    'error': 'something went wrong',
}
GOOD = ('ok-set', 'ok-unchanged', 'rough-set')


def ask(req):
    try:
        s = socket.socket(socket.AF_UNIX)
        s.settimeout(30)
        s.connect(SOCK)
        s.sendall((json.dumps(req) + '\n').encode('utf-8'))
        data = b''
        while b'\n' not in data:
            chunk = s.recv(65536)
            if not chunk:
                break
            data += chunk
        return json.loads(data.split(b'\n', 1)[0].decode('utf-8'))
    except (OSError, ValueError):
        return {'ok': False, 'error': 'no-service', 'message': 'The clock helper does not answer (are you in the group power?).'}


def span(seconds):
    seconds = abs(int(seconds))
    if seconds < 90:
        return '%d s' % seconds
    if seconds < 5400:
        return '%d min' % round(seconds / 60.0)
    if seconds < 172800:
        return '%.1f h' % (seconds / 3600.0)
    return '%d days' % round(seconds / 86400.0)


def describe(last, now):
    if not last:
        return 'no check yet'
    text = TEXT.get(last.get('outcome'), str(last.get('outcome')))
    off = last.get('offset')
    if off is not None and last.get('outcome') in ('ok-set', 'ok-unchanged', 'ok-pending', 'rough-set', 'step-too-large', 'disagree'):
        text += ' (%+.1f s)' % off if abs(off) < 90 else ' (%s %s)' % (span(off), 'ahead' if off < 0 else 'behind')
    if last.get('n'):
        text += ', %d sources' % last['n']
    return '%s, %s ago' % (text, span(now - last['at'])) if isinstance(last.get('at'), (int, float)) else text


def sync_line(sync, now):
    """one line about the automatic sync, or None"""
    if not sync or not sync.get('available'):
        return None
    if not sync.get('enabled'):
        return 'automatic sync: ' + ('not used here (Tor runs on the gateway, which has the clock)' if sync.get('why') == 'gateway' else 'off')
    st = sync.get('state')
    if not st:
        return 'automatic sync: on, the service has not reported yet'
    tor = {'ready': 'Tor connected', 'starting': 'waiting for Tor', 'off': 'Tor does not run'}.get(st.get('tor'), '?')
    line = 'automatic sync: on, %s, %s; last: %s' % (tor, 'verified' if st.get('verified') else 'not verified yet', describe(st.get('last'), now))
    if st.get('next'):
        line += '; next in about %s' % span(max(0, st['next'] - now))
    if st.get('hint') == 'rtc-local':
        line += '\nhint: the clock was off by a whole number of hours; if this computer also runs Windows, use "privos-clock rtc local"'
    return line


def sync_wait(before):
    """after a sync request: wait until the service wrote a new result"""
    end = time.monotonic() + 300
    while time.monotonic() < end:
        time.sleep(2)
        r = ask({'op': 'status'})
        st = (r.get('sync') or {}).get('state') if r.get('ok') else None
        if st and st.get('phase') not in ('syncing', 'probing') and json.dumps(st.get('last'), sort_keys=True) != before:
            return r['sync'], r['time']
    return None, None


def main():
    args = [a for a in sys.argv[1:] if a != '--json']
    as_json = '--json' in sys.argv[1:]
    if not args:
        print(__doc__)
        return 2
    cmd, rest = args[0], args[1:]
    if cmd == 'raw' and not rest:
        try:
            req = json.loads(sys.stdin.readline())
            if not isinstance(req, dict):
                raise ValueError
        except ValueError:
            print(json.dumps({'ok': False, 'error': 'bad-request', 'message': 'Unreadable request.'}))
            return 1
        reply = ask(req)
        print(json.dumps(reply))
        return 0 if reply.get('ok') else 1
    wait = False
    if cmd == 'status' and not rest:
        req = {'op': 'status'}
    elif cmd == 'zone' and len(rest) == 1:
        req = {'op': 'zone', 'name': rest[0]}
    elif cmd == 'rtc' and len(rest) == 1:
        req = {'op': 'rtc', 'mode': rest[0]}
    elif cmd == 'sync' and rest in ([], ['--wait']):
        req, wait = {'op': 'sync'}, bool(rest)
    elif cmd == 'auto' and len(rest) == 1 and rest[0] in ('on', 'off', 'default'):
        req = {'op': 'auto', 'mode': rest[0]}
    elif cmd == 'auto' and rest == ['status']:
        req = {'op': 'status'}
    elif cmd == 'set' and len(rest) == 1:
        for fmt in ('%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M'):
            try:
                req = {'op': 'set', 'epoch': int(time.mktime(time.strptime(rest[0], fmt)))}
                break
            except ValueError:
                req = None
        if req is None:
            print('privos-clock: the time has to look like 2026-12-24 14:05', file=sys.stderr)
            return 2
    else:
        print(__doc__)
        return 2
    before = None
    if wait:
        r0 = ask({'op': 'status'})
        before = json.dumps(((r0.get('sync') or {}).get('state') or {}).get('last'), sort_keys=True)
    reply = ask(req)
    if as_json and not (wait and reply.get('ok')):
        print(json.dumps(reply))
        return 0 if reply.get('ok') else 1
    if not reply.get('ok'):
        print('privos-clock: ' + reply.get('message', reply.get('error', 'failed')), file=sys.stderr)
        return 1
    if cmd == 'status':
        print('%s UTC, system time zone %s, hardware clock in %s time%s' % (
            time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(reply['time'])), reply['zone'], reply['rtc'],
            '' if reply.get('rtc_present') else ' (this computer has none)'))
        line = sync_line(reply.get('sync'), reply['time'])
        if line:
            print(line)
    elif cmd == 'auto' and rest == ['status']:
        print(sync_line(reply.get('sync'), reply['time']) or 'automatic sync: not installed')
    elif cmd == 'auto':
        print('automatic sync: %s%s' % (reply['auto'], '' if reply['enabled'] else ' (not running on this computer: %s)' % (
            'Tor runs on the gateway' if reply.get('why') == 'gateway' else 'off')))
    elif cmd == 'sync':
        if not wait:
            print('asked the sync service to check the clock now')
            return 0
        sync, now = sync_wait(before)
        if sync is None:
            print('privos-clock: no answer from the sync service within 5 minutes', file=sys.stderr)
            return 1
        last = sync['state']['last']
        print(describe(last, now))
        if as_json:
            print(json.dumps(sync['state']))
        return 0 if last.get('outcome') in GOOD else 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
