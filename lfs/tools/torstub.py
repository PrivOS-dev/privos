#!/usr/bin/env python3
"""A stand-in for tor in a hermetic test VM (tools/browsertest.py): it listens where tor's transparent proxy does and writes down
what arrives there, so a test can show that a program's traffic ends at Tor's two doors and nowhere else.

    python3 -I torstub.py LOGFILE

  DNSPort 127.0.0.1:5353 (udp)  every DNS query is logged (name, type, which user's socket sent it); A queries get a "virtual"
                                address from 10.192.0.0/10, the way tor's AutomapHostsOnResolve does, AAAA and the rest get an
                                empty answer.
  TransPort 127.0.0.1:9040 (tcp) every connection is logged with the destination it was headed for (SO_ORIGINAL_DST: what the
                                firewall's REDIRECT rule changed), the host name that went with that virtual address, the user
                                of the connecting socket and the first bytes. A plain HTTP request gets a small page back;
                                TLS and anything else is closed.

Run it as root with tor stopped (`systemctl stop tor`): the ports are tor's. The log lines:
    DNS   uid=1000 A leak.test -> 10.192.0.1
    TCP   uid=1000 leak.test:443 (10.192.0.1) first=16030100f1...
Nothing is sent anywhere else, this is a test tool: it does not speak the Tor protocol and anonymizes nothing."""
import os, socket, struct, sys, threading, time

LOG = open(sys.argv[1], 'a', buffering=1)
LOCK = threading.Lock()
NAMES = {}           # virtual address -> host name
ADDRS = {}           # host name -> virtual address
SO_ORIGINAL_DST = 80


def log(text):
    with LOCK:
        LOG.write('%.3f %s\n' % (time.time(), text))


def virtual(name):
    with LOCK:
        if name not in ADDRS:
            n = len(ADDRS) + 1
            ip = '10.192.%d.%d' % (n >> 8, n & 255)
            ADDRS[name] = ip
            NAMES[ip] = name
        return ADDRS[name]


def uid_of(proto, ip, port):
    """The user of the socket that has this local address (the sending end of a redirected connection or datagram)."""
    want = ('%08X:%04X' % (struct.unpack('<I', socket.inet_aton(ip))[0], port), '00000000:%04X' % port)   # (a socket that is not connected shows 0.0.0.0)
    try:
        for line in open('/proc/net/' + proto).read().splitlines()[1:]:
            f = line.split()
            if f[1] in want:
                return int(f[7])
    except Exception:
        pass
    return -1


def question(data):
    """(name, qtype) of the first question of a DNS packet"""
    i, labels = 12, []
    while i < len(data) and data[i]:
        n = data[i]
        labels.append(data[i + 1:i + 1 + n].decode('ascii', 'replace'))
        i += n + 1
    qtype = struct.unpack('!H', data[i + 1:i + 3])[0]
    return '.'.join(labels), qtype, i + 5


def dns_server():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(('127.0.0.1', 5353))
    while True:
        data, addr = s.recvfrom(1500)
        try:
            name, qtype, end = question(data)
            kind = {1: 'A', 28: 'AAAA', 12: 'PTR', 15: 'MX', 16: 'TXT', 65: 'HTTPS'}.get(qtype, str(qtype))
            head = data[:2] + struct.pack('!HHHHH', 0x8180, 1, 0, 0, 0)
            if qtype == 1:
                ip = virtual(name.lower())
                reply = data[:2] + struct.pack('!HHHHH', 0x8180, 1, 1, 0, 0) + data[12:end] + \
                    b'\xc0\x0c' + struct.pack('!HHIH', 1, 1, 30, 4) + socket.inet_aton(ip)
                log('DNS   uid=%d A %s -> %s' % (uid_of('udp', addr[0], addr[1]), name, ip))
            else:
                reply = head + data[12:end]
                log('DNS   uid=%d %s %s -> (empty answer)' % (uid_of('udp', addr[0], addr[1]), kind, name))
            s.sendto(reply, addr)
        except Exception as e:
            log('DNS   unparsable packet from %s: %s %r' % (addr, e, data[:40]))


PAGE = (b'<!doctype html><html><head><meta charset="utf-8"><title>PrivOS torstub page for %s</title></head>'
        b'<body><h1>torstub</h1><p>This page came out of the test stand-in for tor, for the host name %s.</p></body></html>')


def serve(c, peer):
    try:
        raw = c.getsockopt(socket.SOL_IP, SO_ORIGINAL_DST, 16)
        port, ip = struct.unpack('!2xH4s8x', raw)
        ip = socket.inet_ntoa(ip)
        name = NAMES.get(ip, '')
        c.settimeout(3)
        try:
            first = c.recv(4096)
        except Exception:
            first = b''
        kind = 'tls' if first[:1] == b'\x16' else ('http' if first.split(b' ')[0] in (b'GET', b'HEAD', b'POST', b'OPTIONS') else 'other')
        log('TCP   uid=%d %s:%d (%s) %s first=%s' % (uid_of('tcp', peer[0], peer[1]), name or '(no DNS name)', port, ip, kind, first[:24].hex()))
        if kind == 'http':
            host = name or ip
            body = PAGE % (host.encode(), host.encode())
            c.sendall(b'HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\nContent-Length: %d\r\nConnection: close\r\n\r\n' % len(body) + body)
        c.shutdown(socket.SHUT_RDWR)
    except Exception as e:
        log('TCP   error %s %s' % (type(e).__name__, e))
    finally:
        c.close()


def tcp_server():
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(('127.0.0.1', 9040))
    s.listen(64)
    while True:
        c, peer = s.accept()
        threading.Thread(target=serve, args=(c, peer), daemon=True).start()


threading.Thread(target=dns_server, daemon=True).start()
log('torstub up (dns 127.0.0.1:5353, tcp 127.0.0.1:9040), uid %d' % os.getuid())
tcp_server()
