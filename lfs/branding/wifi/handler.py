#!/usr/bin/python3 -I
"""privos-wifi handler (root): Wi-Fi for the desktop user, through iwd.

One request per connection on /run/privos/wifi.sock (systemd socket, only the group "wifictl" may connect, see stage2/90-wifi.sh):
a JSON object on one line, one JSON line back: {"ok": true, ...} or {"ok": false, "error": CODE, "message": TEXT}.

  {"op": "status"}                                  present, powered, state, ssid, signal, rfkill
  {"op": "networks"}                                the networks in range, strongest first
  {"op": "known"}                                   the saved networks
  {"op": "scan"}                                    ask for a new scan (the result shows in "networks" a few seconds later)
  {"op": "connect", "ssid": S, "passphrase": P}     passphrase only for a network that is not saved yet (or to change it);
                                                    "hidden": true connects to a network that does not announce its name
  {"op": "disconnect"}
  {"op": "forget", "ssid": S}                       remove a saved network (and its password)
  {"op": "radio", "on": true|false}                 Wi-Fi on / off (the software switch)

Everything about iwd goes through busctl (no D-Bus library is needed); the SSID is only ever compared with names iwd reports, never
put into a path or a command line, and the passphrase only ever goes into the root-owned file /var/lib/iwd/<network>.psk (mode 600),
never onto a command line, into the journal or into an answer. iwd keeps the saved networks there itself.
"""
import json
import os
import re
import socket
import struct
import subprocess
import sys
import time

IWD = 'net.connman.iwd'
STATE = '/var/lib/iwd'
BUSCTL = '/usr/bin/busctl'
MAX_LINE = 4096


class Fail(Exception):
    def __init__(self, code, message=''):
        super().__init__(message or code)
        self.code, self.message = code, message or code


# ----------------------------------------------------------------------------------------------------------------- D-Bus
def unwrap(v):
    """busctl --json: every variant is {"type": ..., "data": ...}"""
    if isinstance(v, dict) and set(v) == {'type', 'data'}:
        return unwrap(v['data'])
    if isinstance(v, dict):
        return {k: unwrap(x) for k, x in v.items()}
    if isinstance(v, list):
        return [unwrap(x) for x in v]
    return v


def bus(*args, timeout=20):
    """busctl on the system bus -> the decoded JSON (None when there is no output)"""
    try:
        r = subprocess.run([BUSCTL, '--system', '--json=short', '--timeout=%d' % timeout] + list(args), stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=timeout + 5)
    except (OSError, subprocess.TimeoutExpired):
        raise Fail('no-iwd', 'The Wi-Fi service does not answer.')
    if r.returncode != 0:
        err = r.stderr.strip()
        low = err.lower()
        print('privos-wifi handler: busctl said: %s' % err[:200], file=sys.stderr)       # (no secret is ever on a busctl command line)
        if 'no agent' in low or 'noagent' in low or 'not configured' in low or 'notconfigured' in low:
            raise Fail('passphrase-needed', 'This network needs a password.')
        if 'serviceunknown' in low or 'not provided by' in low or 'was not found' in low or 'no such' in low or 'unknown object' in low:
            raise Fail('no-iwd', 'The Wi-Fi service is not running.')
        if 'in progress' in low or 'busy' in low:
            raise Fail('busy', 'Wi-Fi is busy, try again in a moment.')
        if 'not supported' in low or 'notsupported' in low:
            raise Fail('unsupported', 'This is not supported.')
        if 'object not found' in low or 'notfound' in low or 'not hidden' in low:
            raise Fail('not-found', 'The network is not in range. Search again.')
        if 'operation failed' in low or 'aborted' in low or 'timed out' in low or 'failed' in low:
            raise Fail('connect-failed', 'Could not connect. Is the password right?')
        raise Fail('error', err[:200] or 'busctl failed')
    out = r.stdout.strip()
    if not out:
        return None
    try:
        return json.loads(out)
    except ValueError:
        raise Fail('error', 'unreadable answer from the Wi-Fi service')


def objects():
    """iwd's objects: {path: {interface: {property: value}}}"""
    reply = bus('call', IWD, '/', 'org.freedesktop.DBus.ObjectManager', 'GetManagedObjects')
    data = unwrap(reply['data'][0]) if reply and reply.get('data') else {}
    return data if isinstance(data, dict) else {}


def station(objs):
    """-> (path, device properties, station properties) of the first Wi-Fi device in station mode, or (None, None, None)"""
    for path in sorted(objs):
        ifs = objs[path]
        if IWD + '.Device' in ifs:
            dev = ifs[IWD + '.Device']
            if dev.get('Mode', 'station') == 'station':
                return path, dev, ifs.get(IWD + '.Station', {})
    return None, None, None


def has_hardware():
    try:
        return len(os.listdir('/sys/class/ieee80211')) > 0
    except OSError:
        return False


def rfkill_state():
    """'none', 'soft' (the software switch is off: we can switch it on) or 'hard' (a switch on the computer: we cannot)"""
    state = 'none'
    base = '/sys/class/rfkill'
    try:
        names = os.listdir(base)
    except OSError:
        return state
    for n in names:
        try:
            if open(os.path.join(base, n, 'type')).read().strip() != 'wlan':
                continue
            if open(os.path.join(base, n, 'hard')).read().strip() == '1':
                return 'hard'
            if open(os.path.join(base, n, 'soft')).read().strip() == '1':
                state = 'soft'
        except OSError:
            pass
    return state


def percent(dbm100):
    """iwd reports the signal in 1/100 dBm: -4500 = -45 dBm -> 0..100"""
    dbm = dbm100 / 100.0
    return int(max(0, min(100, 2 * (dbm + 100))))


# ----------------------------------------------------------------------------------------------------------------- files
def file_name(ssid, kind):
    """iwd's own rule: a name made of letters, digits, space, - and _ is used as it is, anything else as = and its hex digits"""
    if re.fullmatch(r'[A-Za-z0-9 _-]+', ssid):
        base = ssid
    else:
        base = '=' + ssid.encode('utf-8').hex()
    return os.path.join(STATE, base + '.' + kind)


def valid_ssid(ssid):
    if not isinstance(ssid, str) or not 1 <= len(ssid.encode('utf-8', 'surrogatepass')) <= 32:
        return False
    return not any(ord(c) < 32 or ord(c) == 127 for c in ssid)


def valid_passphrase(p):
    if not isinstance(p, str) or not 8 <= len(p) <= 63:
        return False
    return not any(ord(c) < 32 or ord(c) == 127 for c in p)


def write_psk(ssid, passphrase):
    """creates or updates the saved network. -> the old content (None if there was no file) so that a failed attempt can be undone"""
    path = file_name(ssid, 'psk')
    old = None
    try:
        with open(path, encoding='utf-8') as f:
            old = f.read()
    except OSError:
        pass
    os.makedirs(STATE, mode=0o700, exist_ok=True)
    tmp = os.path.join(STATE, '.privos-wifi.tmp')
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        f.write('[Security]\nPassphrase=%s\n' % passphrase)
    os.replace(tmp, path)
    return old


def undo_psk(ssid, old):
    path = file_name(ssid, 'psk')
    try:
        if old is None:
            os.remove(path)
        else:
            tmp = os.path.join(STATE, '.privos-wifi.tmp')
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                f.write(old)
            os.replace(tmp, path)
    except OSError:
        pass


# ----------------------------------------------------------------------------------------------------------------- operations
def op_status(req):
    out = {'present': has_hardware(), 'rfkill': rfkill_state(), 'powered': False, 'state': 'unavailable', 'ssid': None, 'signal': None,
           'device': None}
    if not out['present']:
        return out
    try:
        objs = objects()
    except Fail as e:
        if e.code == 'no-iwd':
            return out
        raise
    path, dev, st = station(objs)
    if path is None:
        return out
    out['device'] = dev.get('Name')
    out['powered'] = bool(dev.get('Powered'))
    out['state'] = st.get('State', 'disconnected') if out['powered'] else 'off'
    out['scanning'] = bool(st.get('Scanning'))
    cn = st.get('ConnectedNetwork')
    if cn and cn in objs:
        out['ssid'] = objs[cn].get(IWD + '.Network', {}).get('Name')
        try:
            diag = bus('call', IWD, path, IWD + '.StationDiagnostic', 'GetDiagnostics')
            rssi = unwrap(diag['data'][0]).get('RSSI')
            if isinstance(rssi, int):
                out['signal'] = percent(rssi * 100)
        except (Fail, KeyError, IndexError, AttributeError):
            pass
    return out


def ordered(objs, path):
    """the networks in range: [(network path, signal in 1/100 dBm)] strongest first"""
    reply = bus('call', IWD, path, IWD + '.Station', 'GetOrderedNetworks')
    items = unwrap(reply['data'][0]) if reply and reply.get('data') else []
    out = []
    for it in items:
        if isinstance(it, list) and len(it) == 2 and isinstance(it[0], str) and isinstance(it[1], int):
            out.append((it[0], it[1]))
    return out


def op_networks(req):
    objs = objects()
    path, dev, st = station(objs)
    if path is None or not dev.get('Powered'):
        return {'networks': []}
    nets = []
    for npath, sig in ordered(objs, path):
        n = objs.get(npath, {}).get(IWD + '.Network')
        if not n or not n.get('Name'):
            continue
        nets.append({'ssid': n['Name'], 'security': n.get('Type', 'open'), 'signal': percent(sig), 'known': bool(n.get('KnownNetwork')),
                     'connected': bool(n.get('Connected'))})
    return {'networks': nets}


def op_known(req):
    objs = objects()
    out = []
    for p, ifs in objs.items():
        k = ifs.get(IWD + '.KnownNetwork')
        if k and k.get('Name'):
            out.append({'ssid': k['Name'], 'security': k.get('Type', 'psk'), 'auto': bool(k.get('AutoConnect', True))})
    out.sort(key=lambda x: x['ssid'].lower())
    return {'known': out}


def op_scan(req):
    objs = objects()
    path, dev, st = station(objs)
    if path is None or not dev.get('Powered'):
        raise Fail('off', 'Wi-Fi is switched off.')
    if not st.get('Scanning'):
        try:
            bus('call', IWD, path, IWD + '.Station', 'Scan')
        except Fail as e:
            if e.code != 'busy':
                raise
    return {}


def find_network(objs, path, ssid):
    for npath, sig in ordered(objs, path):
        n = objs.get(npath, {}).get(IWD + '.Network')
        if n and n.get('Name') == ssid:
            return npath, n
    return None, None


def op_connect(req):
    ssid, passphrase, hidden = req.get('ssid'), req.get('passphrase'), bool(req.get('hidden'))
    if not valid_ssid(ssid):
        raise Fail('bad-request', 'That network name is not valid.')
    if passphrase is not None and not valid_passphrase(passphrase):
        raise Fail('bad-passphrase', 'A Wi-Fi password has 8 to 63 characters.')
    objs = objects()
    path, dev, st = station(objs)
    if path is None:
        raise Fail('no-device', 'There is no Wi-Fi device.')
    if not dev.get('Powered'):
        raise Fail('off', 'Wi-Fi is switched off.')
    npath, net = find_network(objs, path, ssid)
    if net is None and not hidden:
        raise Fail('not-found', 'The network is not in range. Search again.')
    kind = net.get('Type', 'open') if net else 'psk'
    if kind not in ('open', 'psk'):
        raise Fail('unsupported', 'Networks with a user name (WPA Enterprise) are not supported yet.')
    old, wrote = None, False
    try:
        if kind == 'psk':
            if passphrase is not None:
                old = write_psk(ssid, passphrase)
                wrote = True
                # iwd notices the new file by itself; the network turns into a saved one
                for _ in range(20):
                    time.sleep(0.25)
                    objs = objects()
                    if net is not None:
                        npath, net = find_network(objs, path, ssid)
                        if net is not None and net.get('KnownNetwork'):
                            break
                    elif any(i.get(IWD + '.KnownNetwork', {}).get('Name') == ssid for i in objs.values()):
                        break
            elif net is not None and not net.get('KnownNetwork'):
                raise Fail('passphrase-needed', 'This network needs a password.')
        def attempt():
            if net is not None:
                bus('call', IWD, npath, IWD + '.Network', 'Connect', timeout=45)
            else:
                bus('call', IWD, path, IWD + '.Station', 'ConnectHiddenNetwork', 's', ssid, timeout=45)
        try:
            attempt()
        except Fail as e:
            # After a connection failed in the handshake (probably a wrong password) iwd asks an agent for the password once more
            # before the next attempt. There is no agent here: the password is in its file. That one question is used up by the
            # refusal, so the same request again goes through.
            if e.code == 'passphrase-needed' and (wrote or kind == 'open' or (net is not None and net.get('KnownNetwork'))):
                attempt()
            else:
                raise
    except Fail:
        if wrote:
            undo_psk(ssid, old)
        raise
    return {}


def op_disconnect(req):
    path, dev, st = station(objects())
    if path is None:
        raise Fail('no-device', 'There is no Wi-Fi device.')
    bus('call', IWD, path, IWD + '.Station', 'Disconnect')
    return {}


def op_forget(req):
    ssid = req.get('ssid')
    if not valid_ssid(ssid):
        raise Fail('bad-request', 'That network name is not valid.')
    objs = objects()
    done = False
    for p, ifs in objs.items():
        k = ifs.get(IWD + '.KnownNetwork')
        if k and k.get('Name') == ssid:
            bus('call', IWD, p, IWD + '.KnownNetwork', 'Forget')
            done = True
    if not done:
        raise Fail('not-found', 'That network is not saved.')
    return {}


def op_radio(req):
    on = req.get('on')
    if not isinstance(on, bool):
        raise Fail('bad-request', 'on must be true or false.')
    if on and rfkill_state() == 'hard':
        raise Fail('hard-blocked', 'A switch on the computer has turned Wi-Fi off.')
    if on and rfkill_state() == 'soft':
        subprocess.run(['/usr/sbin/rfkill', 'unblock', 'wifi'], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=10)
        time.sleep(0.5)
    path, dev, st = station(objects())
    if path is None:
        raise Fail('no-device', 'There is no Wi-Fi device.')
    bus('set-property', IWD, path, IWD + '.Device', 'Powered', 'b', 'true' if on else 'false')
    return {}


OPS = {'status': op_status, 'networks': op_networks, 'known': op_known, 'scan': op_scan, 'connect': op_connect,
       'disconnect': op_disconnect, 'forget': op_forget, 'radio': op_radio}


def main():
    sock = socket.socket(fileno=os.dup(0))
    sock.settimeout(10)
    try:
        uid = struct.unpack('3i', sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize('3i')))[1]
        data = b''
        while b'\n' not in data and len(data) < MAX_LINE:
            chunk = sock.recv(1024)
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
    except Exception as e:                                       # never a crash without an answer; never the request in the log
        print('privos-wifi handler: %s' % type(e).__name__, file=sys.stderr)
        reply = {'ok': False, 'error': 'error', 'message': 'Something went wrong.'}
    try:
        sock.settimeout(10)
        sock.sendall((json.dumps(reply) + '\n').encode('utf-8'))
    except OSError:
        pass


if __name__ == '__main__':
    main()
