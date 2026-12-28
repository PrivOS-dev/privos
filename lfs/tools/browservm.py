#!/usr/bin/env python3
"""The part of tools/browsertest.py that runs INSIDE the test VM (as root, `python3 -I`). Test tooling only.

    browservm.py procs                 facts about every browser process, one JSON line: kind, seccomp, no_new_privs, root directory,
                                       which namespaces differ from init's, memory (PSS)
    browservm.py sniff IFACE LOGFILE   writes one line for every IP packet that crosses IFACE (either direction), until killed
    browservm.py pwstreams             playback streams and sinks of PipeWire (state, volume, mute), one JSON line (run as the desktop user)
    browservm.py counters              the packet counters of the firewall rules, one JSON line (nft list ruleset, parsed)
    browservm.py peer LOGFILE          the "internet" at the end of the direct link: a DNS server on 10.9.9.9 that answers every name
                                       with 203.0.113.7, and web servers on 203.0.113.7:80 and :443 (run it inside the peer netns);
                                       logs every query and connection
    browservm.py tone PATH [HZ]        writes a 3 second test tone (440 Hz unless HZ is given) as a WAV file
"""
import json, math, os, re, socket, struct, subprocess, sys, threading, time, wave


def rd(p):
    try:
        with open(p, 'rb') as f:
            return f.read()
    except OSError:
        return b''


def ln(p):
    try:
        return os.readlink(p)
    except OSError as e:
        return 'ERR:' + type(e).__name__


def procs():
    init_ns = {n: ln('/proc/1/ns/' + n) for n in ('user', 'net', 'ipc', 'pid', 'mnt', 'uts')}
    out = []
    for pid in sorted(int(x) for x in os.listdir('/proc') if x.isdigit()):
        argv = [c.decode('utf8', 'replace') for c in rd('/proc/%d/cmdline' % pid).split(b'\0') if c]
        if not argv or not argv[0].startswith('/usr/lib/zen/'):
            continue
        # a content process started by the fork server rewrites its own command line to "/usr/lib/zen/browser <id> <type>"; the
        # ones started the plain way keep "... -contentproc ... <type>"
        words = ' '.join(argv).split()
        if words[-1] in ('tab', 'socket', 'rdd', 'utility', 'gpu', 'gmplugin', 'forkserver', 'vr', 'ipdlunittest'):
            kind = words[-1]
        elif words[0].endswith('/crashhelper'):
            kind = 'crashhelper'
        else:
            kind = 'main'
        st = {}
        for l in rd('/proc/%d/status' % pid).decode().splitlines():
            k, _, v = l.partition(':')
            st[k] = v.strip()
        pss = 0
        for l in rd('/proc/%d/smaps_rollup' % pid).decode().splitlines():
            if l.startswith('Pss:'):
                pss = int(l.split()[1])
        out.append({'pid': pid, 'kind': kind, 'program': words[0].rsplit('/', 1)[-1], 'cmd': ' '.join(argv)[:110], 'uid': (st.get('Uid') or '').split()[:1],
                    'seccomp': st.get('Seccomp'), 'nnp': st.get('NoNewPrivs'), 'capeff': st.get('CapEff'),
                    'root': ln('/proc/%d/root' % pid), 'ns_diff': [n for n in init_ns if ln('/proc/%d/ns/%s' % (pid, n)) != init_ns[n]],
                    'pss_kb': pss})
    print('PROCFACTS-JSON:' + json.dumps(out))


def pwstreams():
    """playback streams and sinks of PipeWire with state, volume and mute (run as the desktop user): for finding out where a sound went"""
    r = subprocess.run(['pw-dump'], capture_output=True, text=True)
    try:
        objs = json.loads(r.stdout)
    except ValueError:
        print('PWSTREAMS-JSON:' + json.dumps({'error': (r.stderr or r.stdout)[-300:]}))
        return
    out = []
    for o in objs:
        if o.get('type') != 'PipeWire:Interface:Node':
            continue
        info = o.get('info') or {}
        props = info.get('props') or {}
        cls = props.get('media.class', '')
        if not (cls.startswith('Stream/Output/Audio') or cls.startswith('Audio/Sink')):
            continue
        vol = mute = None
        for p in (info.get('params') or {}).get('Props') or []:
            if 'volume' in p:
                vol = round(p['volume'], 3)
            if 'mute' in p:
                mute = p['mute']
        out.append({'id': o.get('id'), 'class': cls.split('/')[0] + '/' + cls.split('/')[-1], 'name': props.get('node.name'),
                    'app': props.get('application.name'), 'state': info.get('state'), 'volume': vol, 'mute': mute,
                    'rate': props.get('node.rate') or props.get('audio.rate')})
    print('PWSTREAMS-JSON:' + json.dumps(out))


def sniff(iface, logf):
    s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.ntohs(3))
    s.bind((iface, 0))
    log = open(logf, 'a', buffering=1)
    log.write('sniffer up on %s\n' % iface)
    while True:
        data, info = s.recvfrom(65535)
        et = struct.unpack('!H', data[12:14])[0]
        if et == 0x0800 and len(data) >= 34:
            proto, src, dst = data[23], socket.inet_ntoa(data[26:30]), socket.inet_ntoa(data[30:34])
            ihl = (data[14] & 15) * 4
            ports = struct.unpack('!HH', data[14 + ihl:18 + ihl]) if proto in (6, 17) and len(data) >= 18 + ihl else ('-', '-')
            log.write('%.3f ip4 %s %s:%s -> %s:%s len=%d %s\n' % (time.time(), {6: 'tcp', 17: 'udp', 1: 'icmp'}.get(proto, proto), src, ports[0],
                                                                  dst, ports[1], len(data), 'out' if info[2] == 4 else 'in'))
        elif et == 0x86DD:
            log.write('%.3f ip6 len=%d %s\n' % (time.time(), len(data), 'out' if info[2] == 4 else 'in'))
        elif et != 0x0806:
            log.write('%.3f ethertype 0x%04x len=%d\n' % (time.time(), et, len(data)))


def counters():
    """Counters of the rules in the chains of the firewall: {"filter_output": [packets...], "nat_output": [packets...]} in rule order,
    plus the text of both chains (for the log). The LAST filter counter is the one every dropped packet passes (policy drop follows it)."""
    txt = subprocess.run(['nft', 'list', 'ruleset'], capture_output=True, text=True).stdout
    res, raw = {}, {}
    for table, chain, key in (('inet privos', 'output', 'filter_output'), ('ip privos_nat', 'output', 'nat_output')):
        m = re.search(r'table %s \{.*?chain %s \{(.*?)\n\t\}' % (re.escape(table), chain), txt, re.S)
        body = m.group(1) if m else ''
        raw[key] = body
        res[key] = [int(n) for n in re.findall(r'counter packets (\d+) bytes \d+', body)]
    print('COUNTERS-JSON:' + json.dumps({'counters': res, 'text': raw}))


def peer(logf):
    log = open(logf, 'a', buffering=1)
    lock = threading.Lock()

    def say(t):
        with lock:
            log.write('%.3f %s\n' % (time.time(), t))

    def dns():
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.bind(('10.9.9.9', 53))
        while True:
            data, addr = s.recvfrom(1500)
            i, labels = 12, []
            while i < len(data) and data[i]:
                labels.append(data[i + 1:i + 1 + data[i]].decode('ascii', 'replace'))
                i += data[i] + 1
            qtype = struct.unpack('!H', data[i + 1:i + 3])[0]
            end = i + 5
            say('DNS %s from %s qtype=%d' % ('.'.join(labels), addr[0], qtype))
            if qtype == 1:
                reply = data[:2] + struct.pack('!HHHHH', 0x8180, 1, 1, 0, 0) + data[12:end] + b'\xc0\x0c' + struct.pack('!HHIH', 1, 1, 30, 4) + \
                    socket.inet_aton('203.0.113.7')
            else:
                reply = data[:2] + struct.pack('!HHHHH', 0x8180, 1, 0, 0, 0) + data[12:end]
            s.sendto(reply, addr)

    def web(port):
        s = socket.socket()
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(('203.0.113.7', port))
        s.listen(32)
        while True:
            c, a = s.accept()
            c.settimeout(3)
            try:
                first = c.recv(2048)
            except OSError:
                first = b''
            say('TCP port %d from %s first=%s' % (port, a[0], first[:16].hex()))
            if first[:4] in (b'GET ', b'HEAD', b'POST'):
                c.sendall(b'HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: 38\r\nConnection: close\r\n\r\n<title>peer</title><p>direct peer</p>\n\n\n')
            c.close()

    for fn, args in ((dns, ()), (web, (80,)), (web, (443,))):
        threading.Thread(target=fn, args=args, daemon=True).start()
    say('peer up')
    while True:
        time.sleep(3600)


def tone(path, hz=440.0):
    rate, secs = 48000, 3
    w = wave.open(path, 'wb')
    w.setnchannels(2)
    w.setsampwidth(2)
    w.setframerate(rate)
    w.writeframes(b''.join(struct.pack('<hh', *([int(16000 * math.sin(2 * math.pi * hz * n / rate))] * 2)) for n in range(rate * secs)))
    w.close()


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else ''
    if cmd == 'procs':
        procs()
    elif cmd == 'sniff':
        sniff(sys.argv[2], sys.argv[3])
    elif cmd == 'pwstreams':
        pwstreams()
    elif cmd == 'counters':
        counters()
    elif cmd == 'peer':
        peer(sys.argv[2])
    elif cmd == 'tone':
        tone(sys.argv[2], float(sys.argv[3]) if len(sys.argv) > 3 else 440.0)
    else:
        sys.exit(__doc__)
