#!/usr/bin/env python3
"""Flatpak test (hermetic): boots a PrivOS TEST image (never the real privos.img!) and checks that Flatpak works in it, that the
sandbox keeps what it promises, and that a Flatpak app cannot get around Tor. Nothing leaves the machine: the QEMU network is
`restrict=on`, the Flatpak "repository" is built inside the VM with the image's own flatpak and served on 127.0.0.1, and the
"internet" is a veth pair to a network namespace inside the VM (203.0.113.7, TEST-NET-3).

    python3 -u -I tools/flatpaktest.py IMAGE OUTDIR [PHASE,PHASE,...] [--helper DIR]

The test app is a small static C program (compiled here, with the host's gcc); the runtime is nothing but a static ldconfig.
Phases (default: all):
  basics  user namespaces, bubblewrap not setuid, privos-flatpak setup/status/selftest, Flathub key (no network)
  repo    build + sign a local repository, add it, install runtime + app, run, exported files, sandbox facts, permissions
  update  update to v2; an UNSIGNED update, a TAMPERED object and a repository without the right key are refused; uninstall
  resume  a throttled server, flatpak killed half way, started again: what is fetched twice (information for the download queue)
  tor     an app without network has none, with network it still only gets into Tor (the peer sees NOTHING); an app started from its launcher entry has a
          group of its own, and the rules of Settings > Apps hold for it: no internet, or the VPN (none is on here: nothing at all)
  vpn     the same with a VPN server inside the VM (tools/vpntest.py): the app that was allowed to use it goes through the tunnel, the other one does not
  apps    the helper of the Apps window (`privos-flatpak backend`, JSON lines) against the REAL flatpak: the catalog of a remote, sizes and
          permissions of an app that is not installed, install / pause / resume / cancel / retry / remove through the queue, overrides,
          updates (also: `python3 tools/appstest.py IMAGE OUTDIR`; the host tests of the same helper are `appstest.py --host`)
  auto    once a day the apps update themselves (`privos-flatpak auto`): a signed update comes without a question, one that wants more waits, the switch in
          Settings holds, nothing unsigned and nothing half gets in
The results are lines PASS/FAIL; the exit code is the number of FAILs (0 = all good), printed as FLATPAKTEST-EXIT=n.
"""
import os, re, shutil, struct, subprocess, sys, tarfile, time, zlib
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vmdrive import VM

_args = sys.argv[1:]
HELPER = None          # --helper DIR: the Python files of DIR (lfs/branding/flatpak/privos_flatpak) are copied over the installed ones, to try a change without building an image
if '--helper' in _args:
    HELPER = _args[_args.index('--helper') + 1]
    del _args[_args.index('--helper'):_args.index('--helper') + 2]
IMG, OUT = _args[0], _args[1]
PHASES = _args[2].split(',') if len(_args) > 2 and not _args[2].startswith('--') else ['basics', 'repo', 'update', 'resume', 'tor', 'vpn', 'apps', 'auto']
PW = 'privos-test-only-1'          # throwaway password, only for this disposable image
RESULTS = []
HERE = os.path.dirname(os.path.abspath(__file__))


def check(name, cond, detail=''):
    RESULTS.append((name, bool(cond)))
    print(('PASS  ' if cond else 'FAIL  ') + name + (('  [' + str(detail)[:230] + ']') if detail != '' else ''), flush=True)
    return bool(cond)


# ------------------------------------------------------------------------------------------------ the test app (C, static)
FTEST_C = r'''
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/if_ether.h>
#include <netinet/in.h>
#include <poll.h>
#include <sched.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>
#ifndef VERSION
#define VERSION "1"
#endif
static const char *en(int e) {
  static char b[24];
  switch (e) {
  case 0: return "ok";
  case EPERM: return "EPERM"; case EACCES: return "EACCES"; case ENOENT: return "ENOENT";
  case ECONNREFUSED: return "ECONNREFUSED"; case ENETUNREACH: return "ENETUNREACH"; case ETIMEDOUT: return "ETIMEDOUT";
  case EAFNOSUPPORT: return "EAFNOSUPPORT"; case EHOSTUNREACH: return "EHOSTUNREACH"; case ENOSPC: return "ENOSPC";
  case ECONNRESET: return "ECONNRESET"; case EINVAL: return "EINVAL"; case ENOSYS: return "ENOSYS"; case EROFS: return "EROFS";
  default: snprintf(b, sizeof b, "errno%d", e); return b;
  }
}
static void status_line(const char *key, const char *label) {
  FILE *f = fopen("/proc/self/status", "r"); char l[512];
  if (!f) { printf("%s=unreadable\n", label); return; }
  while (fgets(l, sizeof l, f))
    if (!strncmp(l, key, strlen(key)) && l[strlen(key)] == ':') {
      char *v = l + strlen(key) + 1; while (*v == ' ' || *v == '\t') v++;
      v[strcspn(v, "\n")] = 0; printf("%s=%s\n", label, v);
    }
  fclose(f);
}
static void ifaces(void) {
  FILE *f = fopen("/proc/net/dev", "r"); char l[256]; int first = 1;
  printf("ifaces=");
  if (f) {
    if (!fgets(l, sizeof l, f) || !fgets(l, sizeof l, f)) l[0] = 0;
    while (fgets(l, sizeof l, f)) {
      char *c = strchr(l, ':'), *n = l; if (!c) continue; *c = 0; while (*n == ' ') n++;
      printf("%s%s", first ? "" : ",", n); first = 0;
    }
    fclose(f);
  }
  printf("\n");
}
static void tcp_test(const char *label, const char *ip, int port) {
  int s = socket(AF_INET, SOCK_STREAM, 0), r; struct pollfd p; char b[64] = {0};
  struct sockaddr_in a = {.sin_family = AF_INET, .sin_port = htons(port)};
  if (s < 0) { printf("%s=socket-%s\n", label, en(errno)); return; }
  inet_pton(AF_INET, ip, &a.sin_addr); fcntl(s, F_SETFL, O_NONBLOCK);
  r = connect(s, (void *)&a, sizeof a);
  if (r < 0 && errno != EINPROGRESS) { printf("%s=%s\n", label, en(errno)); close(s); return; }
  p.fd = s; p.events = POLLOUT; p.revents = 0;
  if (r < 0) {
    int e = 0; socklen_t l = sizeof e;
    if (poll(&p, 1, 4000) <= 0) { printf("%s=timeout\n", label); close(s); return; }
    getsockopt(s, SOL_SOCKET, SO_ERROR, &e, &l);
    if (e) { printf("%s=%s\n", label, en(e)); close(s); return; }
  }
  fcntl(s, F_SETFL, 0); send(s, "flatpak", 7, MSG_NOSIGNAL); p.events = POLLIN;
  if (poll(&p, 1, 3000) > 0 && recv(s, b, 63, 0) > 0) { b[strcspn(b, "\r\n")] = 0; printf("%s=ok:%s\n", label, b); }
  else printf("%s=connected-no-answer\n", label);
  close(s);
}
static void udp_test(const char *label, const char *ip, int port) {
  int s = socket(AF_INET, SOCK_DGRAM, 0); struct pollfd p; char b[64] = {0};
  struct sockaddr_in a = {.sin_family = AF_INET, .sin_port = htons(port)};
  if (s < 0) { printf("%s=socket-%s\n", label, en(errno)); return; }
  inet_pton(AF_INET, ip, &a.sin_addr);
  if (sendto(s, "flatpak", 7, 0, (void *)&a, sizeof a) < 0) { printf("%s=send-%s\n", label, en(errno)); close(s); return; }
  p.fd = s; p.events = POLLIN; p.revents = 0;
  if (poll(&p, 1, 2000) > 0 && recv(s, b, 63, 0) > 0) printf("%s=ok:%s\n", label, b); else printf("%s=sent-no-reply\n", label);
  close(s);
}
static void sockprobe(const char *label, int dom, int type, int proto) {
  int s = socket(dom, type, proto); printf("%s=%s\n", label, s < 0 ? en(errno) : "ALLOWED");
}
/* ---- a part of the app that the app starts through Flatpak's portal (org.freedesktop.portal.Flatpak.Spawn, as browsers and Steam do): a small D-Bus client */
static unsigned char bm[4096], in[65536]; static unsigned bl;
static void b_pad(unsigned n) { while (bl % n) bm[bl++] = 0; }
static void b_u32(unsigned v) { b_pad(4); memcpy(bm + bl, &v, 4); bl += 4; }
static void b_text(const char *s) { strcpy((char *)bm + bl, s); bl += strlen(s) + 1; }
static void b_field(int code, char type, const char *s, unsigned v) {
  b_pad(8); bm[bl++] = code; bm[bl++] = 1; bm[bl++] = type; bm[bl++] = 0;
  if (type == 'u') b_u32(v); else { if (type == 'g') bm[bl++] = strlen(s); else b_u32(strlen(s)); b_text(s); }
}
static unsigned b_open(int pad) { unsigned at; b_pad(4); at = bl; bl += 4; b_pad(pad); return at; }
static void b_close(unsigned at, int pad) { unsigned n = bl - (at + 4 + (pad == 8 ? (8 - (at + 4) % 8) % 8 : 0)); memcpy(bm + at, &n, 4); }
static void b_bytes(const char *s) { b_u32(strlen(s) + 1); b_text(s); }
static void b_call(unsigned serial, const char *dest, const char *path, const char *member, const char *sig) {
  unsigned at; memset(bm, 0, sizeof bm); bl = 0; bm[bl++] = 'l'; bm[bl++] = 1; bm[bl++] = 0; bm[bl++] = 1; b_u32(0); b_u32(serial); at = b_open(8);
  b_field(1, 'o', path, 0); b_field(2, 's', dest, 0); b_field(3, 's', member, 0); b_field(6, 's', dest, 0);
  if (*sig) { b_field(8, 'g', sig, 0); b_field(9, 'u', "", 1); }
  b_close(at, 8); b_pad(8);
}
static const char *b_send(int s, int fd, unsigned head, unsigned serial) {       /* sends it and waits for the answer -> "ok" or the name of the error */
  union { char c[CMSG_SPACE(sizeof(int))]; struct cmsghdr h; } u; unsigned n = bl - head; struct iovec io = {bm, bl}; struct msghdr m = {.msg_iov = &io, .msg_iovlen = 1};
  memcpy(bm + 4, &n, 4);
  if (fd >= 0) { memset(&u, 0, sizeof u); m.msg_control = &u; m.msg_controllen = sizeof u; u.h.cmsg_level = SOL_SOCKET; u.h.cmsg_type = SCM_RIGHTS; u.h.cmsg_len = CMSG_LEN(sizeof fd); memcpy(CMSG_DATA(&u.h), &fd, sizeof fd); }
  if (sendmsg(s, &m, MSG_NOSIGNAL) != (ssize_t)bl) return "not-sent";
  for (;;) {
    unsigned got = 0, want = 16, body = 0, fields = 0, p = 16, reply = 0; const char *error = "";
    while (got < want) {
      ssize_t r = read(s, in + got, want - got); if (r <= 0) return "the-bus-hung-up"; got += r;
      if (want == 16 && got == 16) { memcpy(&body, in + 4, 4); memcpy(&fields, in + 12, 4); want = ((16 + fields + 7) & ~7u) + body; if (want > sizeof in) return "too-long"; }
    }
    while ((p = (p + 7) & ~7u) < 16 + fields) {
      int code = in[p], type = in[p + 2]; unsigned l; p += 4;
      if (type == 'g') { p += in[p] + 2; continue; }
      memcpy(&l, in + p, 4); p += 4;
      if (type == 'u') { if (code == 5) reply = l; } else { if (code == 4) error = (char *)in + p; p += l + 1; }
    }
    if (reply == serial) return in[1] == 3 ? error : "ok";
  }
}
static int spawn(int flags, int argc, char **argv) {       /* the arguments for the part; what it says is said here */
  const char *adr = getenv("DBUS_SESSION_BUS_ADDRESS"), *r; struct sockaddr_un a = {.sun_family = AF_UNIX}; char b[512], uid[16]; int s, l, p[2]; unsigned at, head; ssize_t n;
  if (!adr || strncmp(adr, "unix:path=", 10)) { puts("spawn=no-bus"); return 1; }
  snprintf(a.sun_path, sizeof a.sun_path, "%s", adr + 10); a.sun_path[strcspn(a.sun_path, ",;")] = 0;
  if ((s = socket(AF_UNIX, SOCK_STREAM, 0)) < 0 || connect(s, (void *)&a, sizeof a)) { printf("spawn=bus-%s\n", en(errno)); return 1; }
  snprintf(uid, sizeof uid, "%d", getuid()); l = snprintf(b, sizeof b, "%cAUTH EXTERNAL ", 0);
  for (char *c = uid; *c; c++) l += snprintf(b + l, sizeof b - l, "%02x", *c);
  l += snprintf(b + l, sizeof b - l, "\r\n");
  if (write(s, b, l) != l || read(s, b, sizeof b) <= 0 || write(s, "NEGOTIATE_UNIX_FD\r\n", 19) != 19 || read(s, b, sizeof b) <= 0 || write(s, "BEGIN\r\n", 7) != 7 || pipe(p)) { puts("spawn=no-login"); return 1; }
  b_call(1, "org.freedesktop.DBus", "/org/freedesktop/DBus", "Hello", "");
  if (strcmp(r = b_send(s, -1, bl, 1), "ok")) { printf("spawn=hello-%s\n", r); return 1; }
  b_call(2, "org.freedesktop.portal.Flatpak", "/org/freedesktop/portal/Flatpak", "Spawn", "ayaaya{uh}a{ss}ua{sv}"); head = bl;
  b_bytes("");
  at = b_open(4); b_bytes(""); for (int i = 0; i < argc; i++) b_bytes(argv[i]);
  b_close(at, 4);
  at = b_open(8); b_u32(1); b_u32(0); b_close(at, 8);      /* its output (1) is the pipe (the first and only one that is sent along) */
  at = b_open(8); b_close(at, 8);
  b_u32(flags);
  at = b_open(8); b_close(at, 8);
  r = b_send(s, p[1], head, 2); printf("spawn=%s\n", r);
  if (strcmp(r, "ok")) return 1;
  close(p[1]);
  while ((n = read(p[0], b, sizeof b)) > 0) fwrite(b, 1, n, stdout);
  return 0;
}
static void fexists(const char *p) { struct stat st; printf("path:%s=%s\n", p, stat(p, &st) ? en(errno) : "exists"); }
int main(int argc, char **argv) {
  const char *m = argc > 1 ? argv[1] : "hello";
  setvbuf(stdout, NULL, _IOLBF, 0);
  if (!strcmp(m, "hello")) { puts("hello from the test app v" VERSION); return 0; }
  if (!strcmp(m, "sleep")) { sleep(argc > 2 ? atoi(argv[2]) : 60); return 0; }
  if (!strcmp(m, "spawn")) return spawn(argc > 2 ? atoi(argv[2]) : 0, argc - 3, argv + 3);
  if (!strcmp(m, "probe")) {
    const char *peer = argc > 2 ? argv[2] : "203.0.113.7"; int r;
    printf("version=" VERSION "\n");
    status_line("Uid", "uid"); status_line("Gid", "gid"); status_line("Groups", "groups"); status_line("CapEff", "capeff");
    status_line("CapBnd", "capbnd"); status_line("NoNewPrivs", "nonewprivs"); status_line("Seccomp", "seccomp");
    ifaces(); tcp_test("tcp_peer", peer, 7777); udp_test("udp_peer", peer, 7778); udp_test("udp_local", "192.168.1.1", 9);
    errno = 0; r = unshare(CLONE_NEWUSER); printf("unshare_user=%s\n", r ? en(errno) : "ALLOWED");
    errno = 0; r = unshare(CLONE_NEWNET); printf("unshare_net=%s\n", r ? en(errno) : "ALLOWED");
    sockprobe("raw_socket", AF_INET, SOCK_RAW, IPPROTO_ICMP); sockprobe("packet_socket", AF_PACKET, SOCK_RAW, htons(ETH_P_ALL));
    sockprobe("inet6_socket", AF_INET6, SOCK_STREAM, 0); sockprobe("netlink_socket", AF_NETLINK, SOCK_RAW, 0);
    fexists("/.flatpak-info"); fexists("/home/user/secret.txt"); fexists("/run/privos"); fexists("/etc/privos");
    fexists("/etc/shadow"); fexists("/run/privos/apps.sock");
    if (getenv("force_gl_renderer")) printf("card_gl=%s\n", getenv("force_gl_renderer"));
    if (getenv("force_vk_devicename")) printf("card_vk=%s\n", getenv("force_vk_devicename"));
    return 0;
  }
  if (!strcmp(m, "data")) { struct stat st; char p[64]; int n = 0;
    for (int i = 0; i < 64; i++) { snprintf(p, sizeof p, "/app/data/blob-%02d.bin", i); if (!stat(p, &st) && st.st_size == 1048576) n++; }
    printf("blobs=%d\n", n); return 0; }
  if (!strcmp(m, "-e")) { struct stat st; return argc > 2 && !stat(argv[2], &st) ? 0 : 1; }     /* the same file is there as "test", too */
  if (!strcmp(m, "show")) {                                             /* a program that is given a file: what does it see of it? */
    const char *p = argc > 2 ? argv[2] : "(none)"; char out[512], text[80] = "", near[1024], line[2048]; int fd, n; FILE *f, *mi; struct stat st;
    if (!strncmp(p, "file://", 7)) p += 7;
    if ((fd = open(p, O_RDONLY)) >= 0) { n = read(fd, text, sizeof text - 1); text[n > 0 ? n : 0] = 0; close(fd); }
    snprintf(near, sizeof near, "%s.other", p);
    snprintf(out, sizeof out, "%s/seen", getenv("XDG_DATA_HOME") ? getenv("XDG_DATA_HOME") : "/tmp");
    if (!(f = fopen(out, "w"))) return 3;
    text[strcspn(text, "\n")] = 0;
    fprintf(f, "content=%s\n", text); fprintf(f, "neighbour=%s\n", stat(near, &st) ? "hidden" : "visible");
    fprintf(f, "write=%s\n", (fd = open(p, O_WRONLY)) >= 0 ? "allowed" : en(errno));
    for (n = 0, mi = fopen("/proc/self/mountinfo", "r"); mi && fgets(line, sizeof line, mi); ) if (strstr(line, p)) n++;
    fprintf(f, "own-mount=%s\n", n ? "yes" : "no"); fprintf(f, "where=%s\n", p); fclose(f); return 0;
  }
  fprintf(stderr, "usage: ftest hello|sleep N|probe [PEER-IP]|spawn FLAGS ARGUMENT...|data|show FILE\n"); return 2;
}
'''

PEER = r'''
import socket, threading
log = open('/tmp/peer.log', 'a', buffering=1)
def udp():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(('203.0.113.7', 7778))
    while True:
        d, a = s.recvfrom(100); log.write('udp from %s %r\n' % (a[0], d)); s.sendto(b'hello-udp', a)
threading.Thread(target=udp, daemon=True).start()
s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); s.bind(('203.0.113.7', 7777)); s.listen(8)
while True:
    c, a = s.accept()
    try:
        c.settimeout(3); d = c.recv(100); log.write('tcp from %s %r\n' % (a[0], d)); c.sendall(b'hello-tcp\n')
    except Exception:
        pass
    c.close()
'''

# a repository server that can be slowed down: SLOW.PY PORT DIRECTORY SECONDS-PER-64KB
SLOW = r'''
import functools, http.server, sys, time
port, root, delay = int(sys.argv[1]), sys.argv[2], float(sys.argv[3]) if len(sys.argv) > 3 else 0.0
class H(http.server.SimpleHTTPRequestHandler):
    def copyfile(self, src, dst):
        while True:
            b = src.read(65536)
            if not b:
                break
            dst.write(b); dst.flush()
            if delay:
                time.sleep(delay)
    def log_message(self, fmt, *a):
        sys.stderr.write('%s\n' % (fmt % a)); sys.stderr.flush()
http.server.ThreadingHTTPServer.allow_reuse_address = True
http.server.ThreadingHTTPServer(('127.0.0.1', port), functools.partial(H, directory=root)).serve_forever()
'''

# ------------------------------------------------------------------------------------------------ the script that runs in the VM
APPSDRIVE = r'''
# runs in the test VM as the desktop user (inside a D-Bus session): talks to `privos-flatpak backend` like the Apps window does
import json, os, subprocess, sys, threading, time
stage = sys.argv[1]
APP, BIG = "org.privos.FlatpakTest", "org.privos.FlatpakBig"
REF, BREF = "app/%s/x86_64/stable" % APP, "app/%s/x86_64/stable" % BIG
p = subprocess.Popen(["privos-flatpak", "backend"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1)
lock, answers, events, n = threading.Lock(), {}, [], [0]
def reader():
    for line in p.stdout:
        try:
            o = json.loads(line)
        except ValueError:
            continue
        with lock:
            if "event" in o:
                events.append(o)
            else:
                answers[o["id"]] = o
threading.Thread(target=reader, daemon=True).start()
def rpc(cmd, timeout=240, **kw):
    n[0] += 1
    i = n[0]
    p.stdin.write(json.dumps(dict(kw, id=i, cmd=cmd)) + "\n")
    p.stdin.flush()
    end = time.time() + timeout
    while time.time() < end:
        with lock:
            if i in answers:
                return answers[i]
        time.sleep(0.05)
    return {"ok": False, "error": "no answer in %d s" % timeout}
def jobs(jid):
    with lock:
        return [e["job"] for e in events if e.get("event") == "job" and e["job"]["id"] == jid]
def last(jid):
    j = jobs(jid)
    return j[-1] if j else {}
def wait(cond, timeout=240):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.1)
    return False
def ck(name, ok, detail=""):
    print("CHECK|%s|%s|%s" % ("PASS" if ok else "FAIL", name, str(detail).replace("\n", " ").replace("|", "/")[:200]), flush=True)
def ids(a):
    return [x["id"] for x in a.get("data", [])] if a.get("ok") else []
def run_job(kind, title, **kw):
    a = rpc("job_start", kind=kind, title=title, **kw)
    if not a.get("ok"):
        return {"state": "refused", "error": a.get("error")}
    jid = a["data"]["id"]
    wait(lambda: last(jid).get("state") in ("done", "failed", "cancelled"), 300)
    return last(jid)
home = os.path.expanduser("~/.local/share/flatpak")

if stage == "v1":
    a = rpc("hello")
    ck("apps: the helper says ready and answers hello", a.get("ok") and a["data"]["version"] == 1, a)
    a = rpc("status")
    d = a.get("data", {})
    ck("apps: status: flatpak version, usable user namespaces, the test remote", a.get("ok") and d["userns"]["usable"] and any(r["name"] == "test" for r in d["remotes"]), str(d.get("flatpak")) + " " + str([r["name"] for r in d.get("remotes", [])]))
    a = rpc("remotes")
    r = dict((x["name"], x) for x in a.get("data", []))
    ck("apps: remotes: url and the key flatpak trusts for the remote", a.get("ok") and "test" in r and r["test"]["url"].startswith("http://127.0.0.1:8000") and len(r["test"]["keys"]) == 1, r.get("test"))
    a = rpc("catalog", lang="en")
    ck("apps: before anything is fetched the catalog is empty", a.get("ok") and a["data"]["count"] == 0 and a["data"]["have"] is False, a)
    j = run_job("catalog", "List of apps", remote="test")
    ck("apps: the catalog job (flatpak update --appstream) ends done", j.get("state") == "done", j)
    a = rpc("catalog", lang="en")
    ck("apps: the catalog now lists the apps of the test repository", a.get("ok") and a["data"]["count"] >= 2 and a["data"]["have"], a["data"] if a.get("ok") else a)
    a = rpc("search", q="small test", lang="en")
    ck("apps: search finds the test app by words of its name", APP in ids(a), ids(a))
    a = rpc("app", app=APP, lang="en")
    d = a.get("data", {})
    ck("apps: the page data of an app (ref, remote, summary), not installed yet", a.get("ok") and d["ref"] == REF and d["remote"] == "test" and d["installed"] is False and d["summary"] != "", a.get("error") or str(d.get("summary")))
    a = rpc("app_remote", remote="test", ref=BREF)
    d = a.get("data", {})
    ck("apps: app_remote: download and installed size of an app that is NOT installed (flatpak remote-info)", a.get("ok") and d["download_size"] > 15_000_000 and d["installed_size"] > 15_000_000, a.get("error") or (d["download_size"], d["installed_size"]))
    ck("apps: app_remote: the permissions it asks for (the test app asks for none: no network)", a.get("ok") and "network" not in [x["id"] for x in d["permissions"]["own"]] and d["permissions"]["worst"] == 0 and d["runtime"].startswith("org.privos.TestPlatform"), a.get("error") or d.get("permissions"))
    j = run_job("install", "Test app", remote="test", ref=REF)
    seen = sorted(set(x["state"] for x in jobs(j.get("id", 0)))) if j.get("id") else []
    ck("apps: install through the queue ends done at 100 percent, with events on the way", j.get("state") == "done" and j.get("percent") == 100 and "running" in seen, (j.get("state"), j.get("error"), seen))
    a = rpc("installed")
    k = dict((x["id"], x) for x in a.get("data", []))
    ck("apps: installed: the app and the runtime it needed, with sizes", k.get(APP, {}).get("kind") == "app" and k.get("org.privos.TestPlatform", {}).get("kind") == "runtime" and k[APP]["size"] > 0 and k[APP]["remote"] == "test", [(x["id"], x["kind"], x["size"]) for x in a.get("data", [])])
    a = rpc("info", ref=REF)
    ck("apps: info: installed size, origin and runtime of the installed app", a.get("ok") and a["data"]["installed_size"] > 0 and a["data"]["origin"] == "test" and a["data"]["runtime"].startswith("org.privos.TestPlatform"), a.get("error") or a["data"])
    a = rpc("app", app=APP, lang="en")
    ck("apps: the app page now knows that it is installed", a.get("ok") and a["data"]["installed"] is True, a.get("error"))
    a = rpc("perms", app=APP)
    ck("apps: perms of the installed app: no network asked for, none granted", a.get("ok") and "network" not in [x["id"] for x in a["data"]["effective"]], a.get("error") or [x["id"] for x in a["data"]["effective"]])
    ofile = os.path.join(home, "overrides", APP)
    a = rpc("override", app=APP, change={"share": {"network": True}})
    ck("apps: override: adding the network shows up in the effective list and in flatpak's own override file", a.get("ok") and "network" in [x["id"] for x in a["data"]["effective"]] and os.path.exists(ofile) and "network" in open(ofile).read(), a.get("error") or (os.path.exists(ofile) and open(ofile).read()))
    a = rpc("override_reset", app=APP)
    ck("apps: override_reset takes it away again (no override file)", a.get("ok") and "network" not in [x["id"] for x in a["data"]["effective"]] and not os.path.exists(ofile), a.get("error"))
    a = rpc("job_start", kind="install", remote="test", ref="--system", title="x")
    ck("apps: a bad reference is refused with a sentence, nothing starts", not a.get("ok") and "reference" in a.get("error", ""), a)
    ck("apps: the helper is still there after refusals", rpc("hello").get("ok"))

if stage == "slow":
    a = rpc("job_start", kind="install", remote="test", ref=BREF, title="Big")
    jid = a["data"]["id"]
    ok = wait(lambda: last(jid).get("state") == "running" and last(jid).get("percent", 0) >= 10, 90)
    ck("apps: the big install runs and reports a percentage", ok, last(jid))
    time.sleep(1.0)
    rpc("job", job=jid, action="pause")
    ok = wait(lambda: last(jid).get("state") == "paused", 30)
    ck("apps: pause stops it half way (state paused, below 100 percent)", ok and last(jid)["percent"] < 100, (last(jid).get("state"), last(jid).get("percent")))
    left = subprocess.run(["pgrep", "-u", str(os.getuid()), "-f", "flatpak install"], capture_output=True, text=True).stdout.split()
    ck("apps: ... and flatpak is really gone (no process of the job is left)", not left, left)
    rpc("job", job=jid, action="resume")
    ok = wait(lambda: last(jid).get("state") in ("done", "failed"), 300)
    ck("apps: resume finishes the install (second attempt)", ok and last(jid)["state"] == "done" and last(jid)["attempts"] == 2, (last(jid).get("state"), last(jid).get("attempts"), last(jid).get("error")))
    d = os.path.join(home, "app", BIG, "x86_64", "stable", "active", "files", "data")
    files = [f for f in os.listdir(d) if f.startswith("blob-")] if os.path.isdir(d) else []
    ck("apps: ... and all 20 data files of the app are complete after the pause", len(files) == 20 and all(os.path.getsize(os.path.join(d, f)) == 1048576 for f in files), len(files))
    j = run_job("uninstall", "Big", ref=BREF)
    ck("apps: uninstall through the queue removes the app", j.get("state") == "done" and BIG not in ids(rpc("installed")), (j.get("state"), j.get("error")))
    a = rpc("job_start", kind="install", remote="test", ref=BREF, title="Big again")
    j3 = a["data"]["id"]
    wait(lambda: last(j3).get("state") == "running" and last(j3).get("percent", 0) >= 10, 90)
    time.sleep(1.0)
    rpc("job", job=j3, action="cancel")
    ok = wait(lambda: last(j3).get("state") == "cancelled", 30)
    ck("apps: cancel ends the job as cancelled and the app is not installed", ok and BIG not in ids(rpc("installed")), (last(j3).get("state"), last(j3).get("percent")))
    rpc("job", job=j3, action="retry")
    ok = wait(lambda: last(j3).get("state") in ("done", "failed"), 300)
    ck("apps: retry after the cancel installs it", ok and last(j3)["state"] == "done" and BIG in ids(rpc("installed")), (last(j3).get("state"), last(j3).get("error")))
    j = run_job("uninstall", "Big", ref=BREF)
    ck("apps: uninstall (clean up)", j.get("state") == "done", j.get("error"))

if stage == "v2":
    a = rpc("updates", timeout=300)
    u = dict((x["id"], x) for x in a.get("data", {}).get("updates", []))
    ck("apps: updates lists the app whose repository has a new version, with its ref", a.get("ok") and APP in u and u[APP]["ref"] == REF and u[APP]["remote"] == "test", a.get("error") or list(u))
    j = run_job("update", "Test app", refs=[REF])
    ck("apps: the update job ends done", j.get("state") == "done", (j.get("state"), j.get("error")))
    r = subprocess.run(["flatpak", "run", APP, "hello"], capture_output=True, text=True)
    ck("apps: the app is v2 after the update", "v2" in r.stdout, (r.stdout + r.stderr)[-120:])
    a = rpc("updates", timeout=300)
    ck("apps: nothing is left to update", a.get("ok") and APP not in [x["id"] for x in a["data"]["updates"]] and a["data"]["errors"] == [], a.get("error") or a["data"])
    j = run_job("uninstall", "Test app", ref=REF)
    j2 = run_job("unused", "Unused runtimes")
    a = rpc("installed")
    ck("apps: after uninstall and the unused-runtimes job nothing is installed any more", j.get("state") == "done" and j2.get("state") == "done" and a.get("ok") and a["data"] == [], (j.get("state"), j2.get("state"), [x["id"] for x in a.get("data", [])]))
p.stdin.close()
try:
    p.wait(10)
except subprocess.TimeoutExpired:
    p.kill()
'''


FP_SH = r'''#!/bin/bash
# runs in the test VM as root: bash fp.sh PHASE.   Every check prints  CHECK|PASS-or-FAIL|name|detail
P=/root/p
ck() { if [ "$2" = 0 ]; then echo "CHECK|PASS|$1|$3"; else echo "CHECK|FAIL|$1|$3"; fi; }
U() { su - user -c "export XDG_RUNTIME_DIR=/run/user/1000 FLATPAK_BINARY=/usr/lib/privos/bin/flatpak; $1"; }       # as the desktop user, with what privos-desktop sets
UB() { U "dbus-run-session -- $1"; }                                       # ... with a session bus, like the desktop
APP=org.privos.FlatpakTest
pv() { grep -m1 "^$2=" /tmp/probe.$1 | cut -d= -f2-; }                    # value of a probe line
probe() { l=$1; shift; UB "${FP:-flatpak} run $* $APP probe 203.0.113.7" > /tmp/probe.$l 2>&1; }      # FP: the program that starts it
part() { UB "$FP run $APP spawn ${2:-0} probe 203.0.113.7" > /tmp/probe.$1 2>&1; }                    # ... the same questions from a part of the app that it starts through Flatpak's portal; 4: sandboxed, 8: without network

mkrepo() {   # build runtime + apps in /root/repo, signed with a throw-away key
  export GNUPGHOME=/root/gpg; mkdir -p -m700 $GNUPGHOME
  if ! ls $GNUPGHOME/pubring.kbx >/dev/null 2>&1; then
    gpg --batch --pinentry-mode loopback --passphrase '' --quick-gen-key 'PrivOS Flatpak Test <test@invalid>' rsa2048 sign never >/dev/null 2>&1
  fi
  KEY=$(gpg --list-keys --with-colons | awk -F: '/^fpr/{print $10; exit}'); gpg --export $KEY > /tmp/pub.gpg; chmod 644 /tmp/pub.gpg
  SIGN="--gpg-homedir=$GNUPGHOME --gpg-sign=$KEY"
  rm -rf /root/b; mkdir -p /root/b/rt/usr/sbin /root/b/rt/usr/etc /root/b/rt/usr/lib /root/b/rt/files    # a runtime: its content is usr/ (exported as files/)
  cp $P/ldconfig /root/b/rt/usr/sbin/ldconfig; chmod 755 /root/b/rt/usr/sbin/ldconfig
  printf '[Runtime]\nname=org.privos.TestPlatform\nruntime=org.privos.TestPlatform/x86_64/1\nsdk=org.privos.TestPlatform/x86_64/1\n' > /root/b/rt/metadata
  mkapp $APP $P/ftest-v1 0
  mkapp org.privos.FlatpakBig $P/ftest-v1 20
  if [ -e /root/withrisky ]; then mkapp org.privos.FlatpakRisky $P/ftest-v1 0 'filesystems=home;\n'; fi      # only for the window test: an app that asks for all of the home folder
  rm -rf /root/repo; ostree --repo=/root/repo init --mode=archive-z2
  o=$(flatpak build-export $SIGN --runtime --arch=x86_64 /root/repo /root/b/rt 1 2>&1) || echo "runtime export failed: $o"
  o=$(flatpak build-export $SIGN --arch=x86_64 /root/repo /root/b/$APP stable 2>&1) || echo "app export failed: $o"
  flatpak build-export $SIGN --arch=x86_64 /root/repo /root/b/org.privos.FlatpakBig stable >/dev/null 2>&1 || echo "big app export failed"
  if [ -e /root/withrisky ]; then flatpak build-export $SIGN --arch=x86_64 /root/repo /root/b/org.privos.FlatpakRisky stable >/dev/null 2>&1 || echo "risky app export failed"; fi
  mkas
  flatpak build-update-repo $SIGN --no-update-appstream /root/repo >/dev/null 2>&1 || echo "update-repo failed"
}
mkas() {     # the catalog (AppStream) of the test repository, written by hand: the image has libappstream but no appstreamcli to compose one
  rm -rf /root/as; mkdir -p /root/as/icons/64x64
  {
    echo '<?xml version="1.0" encoding="UTF-8"?>'; echo '<components version="0.16" origin="test">'
    list=(FlatpakTest:Small:"Does nothing, on purpose" FlatpakBig:Big:"Twenty megabytes of random data")
    if [ -e /root/withrisky ]; then list+=(FlatpakRisky:Risky:"Asks for all of your home folder"); fi
    for i in "${list[@]}"; do
      id=org.privos.${i%%:*}; rest=${i#*:}; nm=${rest%%:*}; sm=${rest#*:}
      cp $P/icon.png /root/as/icons/64x64/$id.png
      echo " <component type=\"desktop-application\"><id>$id.desktop</id><name>$nm Test App</name><summary>$sm</summary>"
      echo "  <developer_name>PrivOS tests</developer_name><project_license>CC0-1.0</project_license>"
      echo "  <description><p>A static program that prints a line and looks at the network.</p><ul><li>one</li><li>two</li></ul></description>"
      echo "  <categories><category>Utility</category></categories><keywords><keyword>probe</keyword></keywords>"
      echo "  <icon type=\"cached\" width=\"64\" height=\"64\">$id.png</icon>"
      echo "  <bundle type=\"flatpak\" runtime=\"org.privos.TestPlatform/x86_64/1\">app/$id/x86_64/stable</bundle>"
      echo "  <releases><release version=\"1\" date=\"2026-12-01\"/></releases></component>"
    done
    echo '</components>'
  } > /root/as/appstream.xml
  gzip -9 -f /root/as/appstream.xml
  for b in appstream/x86_64 appstream2/x86_64; do
    ostree --repo=/root/repo commit --branch=$b --tree=dir=/root/as --no-xattrs --owner-uid=0 --owner-gid=0 --canonical-permissions --gpg-sign=$KEY --gpg-homedir=$GNUPGHOME --subject="catalog" >/dev/null 2>&1 || echo "catalog commit failed for $b"
  done
}
mkapp() {    # mkapp ID BINARY BLOBS [CONTEXT LINES, e.g. 'filesystems=home;\n']
  d=/root/b/$1; rm -rf $d; mkdir -p $d/files/bin $d/files/data $d/files/share/applications $d/files/share/icons/hicolor/64x64/apps $d/files/share/metainfo   # build-finish makes export/ itself
  cp $2 $d/files/bin/ftest; chmod 755 $d/files/bin/ftest; cp $d/files/bin/ftest $d/files/bin/test      # ("test -e FILE": what the Files helper asks an app)
  for i in $(seq 1 $3); do head -c 1048576 /dev/urandom > $d/files/data/blob-$(printf %02d $i).bin; done
  cp $P/icon.png $d/files/share/icons/hicolor/64x64/apps/$1.png
  printf '[Desktop Entry]\nType=Application\nName=PrivOS Flatpak Test %s\nExec=ftest show %%U\nIcon=%s\nCategories=Utility;\nMimeType=video/mp4;application/pdf;\n' "$1" "$1" > $d/files/share/applications/$1.desktop
  printf '<?xml version="1.0" encoding="UTF-8"?>\n<component type="desktop-application">\n <id>%s</id>\n <name>PrivOS Flatpak Test</name>\n <summary>Does nothing, on purpose</summary>\n <metadata_license>CC0-1.0</metadata_license>\n <project_license>MIT</project_license>\n</component>\n' "$1" > $d/files/share/metainfo/$1.metainfo.xml
  printf '[Application]\nname=%s\nruntime=org.privos.TestPlatform/x86_64/1\nsdk=org.privos.TestPlatform/x86_64/1\n\n[Context]\nshared=\n%b' "$1" "${4:-}" > $d/metadata
  o=$(flatpak build-finish --command=ftest $d 2>&1) || echo "build-finish failed for $1: $o"
}
serve() { [ -f /tmp/http.pid ] && kill $(cat /tmp/http.pid) 2>/dev/null; sleep 0.5; python3 $P/slow.py 8000 /root ${1:-0} > /tmp/http.log 2>&1 & echo $! > /tmp/http.pid; sleep 1.5; }

echo 'user:privos-test-only-1' | chpasswd >/dev/null 2>&1       # ends the "first start" question of the user's login shell
case "$1" in
basics)
  ck "kernel: user namespaces are on" "$([ "$(sysctl -n user.max_user_namespaces)" -gt 0 ]; echo $?)" "$(uname -r), max=$(sysctl -n user.max_user_namespaces)"
  ck "bubblewrap and fusermount3 are NOT setuid, flatpak is installed" "$([ -x /usr/bin/bwrap ] && [ ! -u /usr/bin/bwrap ] && [ -x /usr/bin/fusermount3 ] && [ ! -u /usr/bin/fusermount3 ] && [ -x /usr/bin/flatpak ]; echo $?)" "$(ls -l /usr/bin/bwrap | cut -c1-10) $(flatpak --version)"
  ck "no system helper, no polkit; what an app may ask for goes to PrivOS (as documented)" "$([ ! -e /usr/libexec/flatpak-system-helper ] && [ ! -e /usr/bin/pkexec ] && [ -x /usr/libexec/xdg-desktop-portal ] && grep -qx 'default=privos' /usr/share/xdg-desktop-portal/hyprland-portals.conf; echo $?)" ""
  o=$(U 'privos-flatpak status --json' | sed -n '/^{/,$p'); echo "$o" | head -n 30
  ck "status: user namespaces usable for the user" "$(echo "$o" | python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if d["userns"]["usable"] else 1)'; echo $?)" ""
  ck "status: nothing installed, no remote yet" "$(echo "$o" | python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if d["remotes"]==[] and d["installed"]=={"apps":0,"runtimes":0} else 1)'; echo $?)" ""
  o=$(U 'privos-flatpak setup 2>&1'); echo "$o"
  ck "setup: Flathub is added (no network needed), key fingerprint shown" "$(echo "$o" | grep -q 6E5C05D979C76DAF93C081354184DD4D907A7CAE; echo $?)" "$(echo "$o" | head -n1)"
  o=$(U 'privos-flatpak setup 2>&1'); ck "setup again changes nothing" "$(echo "$o" | grep -q 'set up already'; echo $?)" "$o"
  o=$(U 'flatpak remotes --user --columns=name,url 2>&1'); ck "the remote is in the USER installation only" "$(echo "$o" | grep -q 'flathub.*dl.flathub.org' && [ -z "$(flatpak remotes --system 2>/dev/null)" ]; echo $?)" "$o"
  o=$(U 'privos-flatpak status --check 2>&1; echo rc=$?' | tail -n 12); echo "$o"
  ck "status --check is clean" "$(echo "$o" | grep -q 'rc=0'; echo $?)" ""
  o=$(U 'privos-flatpak add-remote evil /usr/share/privos/flatpak/flathub.flatpakrepo --fingerprint 0000000000000000000000000000000000000000 2>&1; echo rc=$?'); ck "add-remote with a wrong fingerprint is refused" "$(echo "$o" | grep -q 'rc=1'; echo $?)" "$(echo "$o" | head -n1)"
  ck "selftest passes as root" "$(privos-flatpak selftest >/dev/null 2>&1; echo $?)" ""
  o=$(U 'cat /proc/self/status | grep -E "Seccomp|NoNewPrivs" | tr "\n" " "'); echo "$o"
  ;;
repo)
  mkrepo
  ck "repository was built and signed (summary + runtime + 2 apps)" "$([ -f /root/repo/summary.sig ] && [ "$(ostree --repo=/root/repo refs | grep -c .)" -ge 3 ]; echo $?)" "$(ostree --repo=/root/repo refs | tr '\n' ' ')"
  serve 0
  o=$(U "flatpak remote-add --user --gpg-import=/tmp/pub.gpg test http://127.0.0.1:8000/repo 2>&1; echo rc=\$?"); ck "remote-add of the test repository (own key imported)" "$(echo "$o" | grep -q 'rc=0'; echo $?)" "$o"
  o=$(U 'flatpak remote-ls --user test --columns=application,branch 2>&1' | tr '\n' ';'); ck "the repository lists the apps" "$(echo "$o" | grep -q $APP; echo $?)" "$o"
  o=$(U "flatpak install --user -y --noninteractive test $APP 2>&1" | tail -n 12); echo "$o"
  ck "install (app + its runtime) works" "$(U "flatpak list --user --columns=application,version | grep -q $APP"; echo $?)" "$(U 'flatpak list --user --columns=application,ref | tr "\n" ";"')"
  o=$(UB "flatpak run $APP hello 2>&1"); ck "the app runs in its sandbox (bubblewrap, user namespace, seccomp)" "$(echo "$o" | grep -q 'hello from the test app v1'; echo $?)" "$o"
  U "ls ~/.local/share/flatpak/exports/share/applications/ ~/.local/share/flatpak/exports/share/icons/hicolor/64x64/apps/ 2>&1" | head -n 6
  o=$(U "grep -E '^(Exec|Icon|Name)=' ~/.local/share/flatpak/exports/share/applications/$APP.desktop"); echo "$o"
  ck "the app's launcher entry is exported (Exec goes through PrivOS's own starter)" "$(echo "$o" | grep -q "^Exec=/usr/lib/privos/bin/flatpak run .*$APP"; echo $?)" ""
  ck "its icon is exported (validated through gdk-pixbuf)" "$(U "test -s ~/.local/share/flatpak/exports/share/icons/hicolor/64x64/apps/$APP.png"; echo $?)" ""
  ck "PrivOS's icon trigger runs: the theme description is there and NO icon cache is made (the shell would never see later icons)" "$(U 'test -s ~/.local/share/flatpak/exports/share/icons/hicolor/index.theme && ! test -e ~/.local/share/flatpak/exports/share/icons/hicolor/icon-theme.cache'; echo $?)" ""
  o=$(U "XDG_DATA_DIRS=\$HOME/.local/share/flatpak/exports/share:/usr/share python3 -c 'import os; print(any(os.path.exists(os.path.join(d, \"applications\", \"$APP.desktop\")) for d in os.environ[\"XDG_DATA_DIRS\"].split(\":\")))'"); ck "XDG_DATA_DIRS with the exports finds the entry (what privos-desktop sets)" "$([ "$o" = True ]; echo $?)" "$o"
  ck "privos-desktop exports XDG_DATA_DIRS with the Flatpak folders" "$(grep -q 'flatpak/exports/share' /usr/bin/privos-desktop; echo $?)" ""
  probe base; cat /tmp/probe.base | head -n 24
  ck "sandbox: not root, no capabilities, no new privileges, seccomp filter on" "$([ "$(pv base capeff)" = 0000000000000000 ] && [ "$(pv base nonewprivs)" = 1 ] && [ "$(pv base seccomp)" = 2 ] && pv base uid | grep -q '^1000'; echo $?)" "$(pv base uid) caps=$(pv base capeff) nnp=$(pv base nonewprivs) seccomp=$(pv base seccomp)"
  ck "sandbox: it is a Flatpak sandbox, the host's files and the PrivOS paths are not there" "$([ "$(pv base path:/.flatpak-info)" = exists ] && [ "$(pv base path:/home/user/secret.txt)" = ENOENT ] && [ "$(pv base path:/run/privos)" = ENOENT ] && [ "$(pv base path:/etc/privos)" = ENOENT ] && [ "$(pv base path:/run/privos/apps.sock)" = ENOENT ]; echo $?)" "$(grep '^path:' /tmp/probe.base | tr '\n' ' ')"
  ck "sandbox: no network without the permission (only lo, connect fails at once)" "$([ "$(pv base ifaces)" = lo ] && [ "$(pv base tcp_peer)" != ok:hello-tcp ] && [ "$(pv base udp_peer)" != ok:hello-udp ]; echo $?)" "ifaces=$(pv base ifaces) tcp=$(pv base tcp_peer) udp=$(pv base udp_peer)"
  ck "sandbox: no new user or network namespaces, no raw or packet sockets" "$([ "$(pv base unshare_user)" != ALLOWED ] && [ "$(pv base unshare_net)" != ALLOWED ] && [ "$(pv base raw_socket)" != ALLOWED ] && [ "$(pv base packet_socket)" != ALLOWED ]; echo $?)" "user=$(pv base unshare_user) net=$(pv base unshare_net) raw=$(pv base raw_socket) packet=$(pv base packet_socket) netlink=$(pv base netlink_socket)"
  o=$(U "flatpak info --show-permissions $APP 2>&1"); echo "$o"; ck "flatpak info --show-permissions works (the test app asks for nothing)" "$(U "flatpak info --user --show-permissions $APP" >/dev/null 2>&1; echo $?)" "$(echo "$o" | head -n 3 | tr '\n' ' ')"
  U "flatpak override --user --share=network --filesystem=xdg-download:ro $APP" 2>&1
  o=$(U "flatpak info --show-permissions $APP 2>&1; cat ~/.local/share/flatpak/overrides/$APP 2>&1"); echo "$o" | head -n 12
  ck "flatpak override --user stores the permission change (what the Apps window will use)" "$(echo "$o" | grep -q 'shared=network'; echo $?)" ""
  U "flatpak override --user --reset $APP" 2>&1
  ck "override --reset takes it away again" "$([ ! -e /home/user/.local/share/flatpak/overrides/$APP ]; echo $?)" ""
  # the folder that a permission like "Downloads" names is the one in ~/.config/user-dirs.dirs; without that file Flatpak leaves it out and says nothing
  U 'mkdir -p ~/Downloads; echo my-download > ~/Downloads/a.txt; echo private > ~/letter.txt'
  sees() { U "rm -f ~/.var/app/$APP/data/seen"; UB "flatpak run $1 $APP show /home/user/$2" > /dev/null 2>&1; U "cat ~/.var/app/$APP/data/seen" | grep -E '^(content|write)=' | tr '\n' ' '; }
  o="none: $(sees '' Downloads/a.txt)read-only: $(sees --filesystem=xdg-download:ro Downloads/a.txt)yes: $(sees --filesystem=xdg-download Downloads/a.txt)"
  ck 'the permission "Downloads" opens that folder, read-only or also for writing, and without it the app does not see it' "$([ "$o" = 'none: content= write=ENOENT read-only: content=my-download write=EROFS yes: content=my-download write=allowed ' ]; echo $?)" "$o"
  o=$(sees --filesystem=xdg-desktop letter.txt); ck 'the permission "Desktop" opens nothing: PrivOS has no such folder, and it must not become the whole home folder' "$([ "$o" = 'content= write=ENOENT ' ]; echo $?)" "$o"
  # "Open" in PrivOS Files: no portal hands an app a file here, so the Files helper gives it exactly this one file, for this one run
  cat > /tmp/fopen.py <<'PYEND'
import json, os, queue, shutil, subprocess, threading, time
APP, H = "org.privos.FlatpakTest", os.path.expanduser("~")
SEEN = H + "/.var/app/" + APP + "/data/seen"
p = subprocess.Popen(["privos-files", "backend"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
q, n = queue.Queue(), [0]
threading.Thread(target=lambda: [q.put(json.loads(l)) for l in p.stdout], daemon=True).start()


def call(cmd, **kw):
    n[0] += 1
    p.stdin.write(json.dumps(dict(kw, id=n[0], cmd=cmd)) + "\n")
    p.stdin.flush()
    end = time.time() + 60
    while time.time() < end:
        try:
            o = q.get(timeout=1)
        except queue.Empty:
            continue
        if o.get("id") == n[0]:
            return o
    return {"ok": False}


def wait(f, t):
    end = time.time() + t
    while time.time() < end and not f():
        time.sleep(0.2)


def seen(what, **kw):
    if os.path.exists(SEEN):
        os.unlink(SEEN)
    r = call("open", **kw)
    wait(lambda: os.path.exists(SEEN) and "where=" in open(SEEN).read(), 20)
    print(what, r.get("ok"), "traces=%s" % (r.get("data") or {}).get("traces"), *(open(SEEN).read().split() if os.path.exists(SEEN) else ["nothing", str(r)]), flush=True)


f = H + "/film.mp4"
for x, text in ((f, "moving-pictures"), (f + ".other", "x")):
    with open(x, "w") as h:
        h.write(text + "\n")
seen("OPEN1", area="open", path=f)
subprocess.run(["flatpak", "override", "--user", "--filesystem=home", APP])
seen("OPEN2", area="open", path=f)
subprocess.run(["flatpak", "override", "--user", "--reset", APP])
call("create", password="privos-test-only-1", recovery=False)
call("transfer", items=[{"area": "open", "path": f}], dest={"area": "vault", "path": "/"}, move=True)
wait(lambda: not os.path.exists(f), 30)
seen("OPEN3", area="vault", path="/film.mp4")
call("lock")
p.stdin.close()
p.wait(20)
shutil.rmtree(H + "/.local/share/privos-files", ignore_errors=True)
os.unlink(f + ".other")
PYEND
  chmod 644 /tmp/fopen.py
  o=$(UB "env LC_ALL=C.UTF-8 XDG_DATA_DIRS=/home/user/.local/share/flatpak/exports/share:/usr/share python3 -I /tmp/fopen.py" 2>&1); echo "$o"
  ck "Files, Open: an app without permissions gets exactly the one file (not its neighbour), and can change it" "$(echo "$o" | grep -q 'OPEN1 True traces=False content=moving-pictures neighbour=hidden write=allowed own-mount=no where=/run/user/1000/doc/[A-Za-z0-9_-]*/film.mp4'; echo $?)" "$(echo "$o" | grep OPEN1)"
  ck "Files, Open: an app that may see the home folder gets no extra mount (so it can replace the file when it saves)" "$(echo "$o" | grep -q 'OPEN2 True traces=False content=moving-pictures neighbour=visible write=allowed own-mount=no'; echo $?)" "$(echo "$o" | grep OPEN2)"
  ck "Files, Open: a file of the vault: the copy in memory, read-only, and the answer says that the app may remember it" "$(echo "$o" | grep -q 'OPEN3 True traces=True content=moving-pictures neighbour=hidden write=EACCES own-mount=no where=/run/user/1000/doc/[A-Za-z0-9_-]*/film.mp4'; echo $?)" "$(echo "$o" | grep OPEN3)"
  ;;
update)
  export GNUPGHOME=/root/gpg; KEY=$(gpg --list-keys --with-colons | awk -F: '/^fpr/{print $10; exit}'); SIGN="--gpg-homedir=$GNUPGHOME --gpg-sign=$KEY"
  serve 0
  # (a) a commit WITHOUT a signature, in a repository whose summary IS signed: the summary check passes, the commit check must stop it
  mkapp $APP $P/ftest-v2 0
  flatpak build-export --arch=x86_64 /root/repo /root/b/$APP stable >/dev/null 2>&1; flatpak build-update-repo $SIGN /root/repo >/dev/null 2>&1
  o=$(U "flatpak update --user -y --noninteractive $APP 2>&1; echo rc=\$?" | tail -n 6); echo "$o"
  o3=$(UB "flatpak run $APP hello 2>&1"); echo "$o3"
  ck "an update whose COMMIT is unsigned is refused (the summary is signed, the commit is not)" "$(! echo "$o" | grep -q 'rc=0' && echo "$o" | grep -q -i -E 'signature|gpg' && echo "$o3" | grep -q 'v1'; echo $?)" "$(echo "$o" | tail -n 3 | tr '\n' ' ' | cut -c1-230)"
  # (b) a SIGNED commit, but a summary without any signature: what does flatpak do? (measured and written into docs/FLATPAK.md)
  flatpak build-export $SIGN --arch=x86_64 /root/repo /root/b/$APP stable >/dev/null 2>&1; flatpak build-update-repo /root/repo >/dev/null 2>&1; rm -f /root/repo/summary.sig
  o=$(U "flatpak update --user -y --noninteractive $APP 2>&1; echo rc=\$?" | tail -n 6); echo "$o"
  o3=$(UB "flatpak run $APP hello 2>&1"); echo "$o3"
  echo "INFO|unsigned-summary|rc=$(echo "$o" | sed -n 's/^rc=//p' | tail -n1) app now: $(echo "$o3" | grep -o 'v[12]' | head -n1)"
  ck "with a summary without signature the installed app still runs (the commit itself is checked either way)" "$(echo "$o3" | grep -q -E 'v[12]'; echo $?)" "$(echo "$o" | tail -n 2 | tr '\n' ' ' | cut -c1-200)"
  # a signed update
  flatpak build-export $SIGN --arch=x86_64 /root/repo /root/b/$APP stable >/dev/null 2>&1; flatpak build-update-repo $SIGN /root/repo >/dev/null 2>&1
  o=$(U "flatpak update --user -y --noninteractive $APP 2>&1; echo rc=\$?" | tail -n 8); echo "$o"
  o=$(UB "flatpak run $APP hello 2>&1"); ck "a signed update works and the app is v2" "$(echo "$o" | grep -q 'v2'; echo $?)" "$o"
  ck "the old version is still there to roll back to (flatpak keeps the commit)" "$(U "flatpak info --user $APP | grep -q -i commit"; echo $?)" ""
  # a TAMPERED object: a file of the big app is changed on the server after signing
  f=$(find /root/repo/objects -name '*.filez' -size +900k | head -n1); cp "$f" /tmp/good.filez; dd if=/dev/zero of="$f" bs=1 seek=300000 count=64 conv=notrunc 2>/dev/null
  cmp -s "$f" /tmp/good.filez && echo "TAMPER FAILED: the object is unchanged"
  serve 0
  o=$(U "flatpak install --user -y --noninteractive test org.privos.FlatpakBig 2>&1; echo rc=\$?" | tail -n 6); echo "$o"
  ck "a TAMPERED object is refused, the app is not installed" "$(! echo "$o" | grep -q 'rc=0' && ! U 'flatpak list --user --columns=application' | grep -q FlatpakBig; echo $?)" "$(echo "$o" | tail -n 3 | tr '\n' ' ' | cut -c1-200)"
  cp /tmp/good.filez "$f"; serve 0
  # a repository with ANOTHER key (the signing key is replaced): refused by the remote's keyring
  rm -rf /root/gpg2; mkdir -m700 /root/gpg2; GNUPGHOME=/root/gpg2 gpg --batch --pinentry-mode loopback --passphrase '' --quick-gen-key 'Other <o@invalid>' rsa2048 sign never >/dev/null 2>&1
  K2=$(GNUPGHOME=/root/gpg2 gpg --list-keys --with-colons | awk -F: '/^fpr/{print $10; exit}')
  mkapp $APP $P/ftest-v1 0; flatpak build-export --gpg-homedir=/root/gpg2 --gpg-sign=$K2 --arch=x86_64 /root/repo /root/b/$APP stable >/dev/null 2>&1; flatpak build-update-repo --gpg-homedir=/root/gpg2 --gpg-sign=$K2 /root/repo >/dev/null 2>&1
  o=$(U "flatpak install --user -y --noninteractive test org.privos.FlatpakBig 2>&1; echo rc=\$?" | tail -n 5); echo "$o"
  ck "a repository signed by a key the remote does not trust is refused (an install fails)" "$(! echo "$o" | grep -q 'rc=0' && echo "$o" | grep -q -i -E "signature|public key"; echo $?)" "$(echo "$o" | tail -n 3 | tr '\n' ' ' | cut -c1-220)"
  o=$(U "flatpak update --user -y --noninteractive $APP 2>&1; echo rc=\$?" | tail -n 5); echo "$o"
  o3=$(UB "flatpak run $APP hello 2>&1"); echo "$o3"
  ck "... and an update is NOT applied either (the installed app stays v2)" "$(! echo "$o" | grep -q '^Updating' && echo "$o3" | grep -q 'v2'; echo $?)" "$(echo "$o" | tail -n 2 | tr '\n' ' ')"
  # remove
  o=$(U "flatpak uninstall --user -y --noninteractive $APP 2>&1; flatpak uninstall --user -y --noninteractive --unused 2>&1; flatpak list --user --columns=application | wc -l" | tail -n 3); echo "$o"
  ck "uninstall removes the app and, with --unused, its runtime" "$([ "$(U 'flatpak list --user --columns=application | wc -l')" = 0 ] && [ ! -e /home/user/.local/share/flatpak/exports/share/applications/$APP.desktop ]; echo $?)" ""
  ;;
resume)
  # a clean repository (the phase before signed it with another key): the same signing key, new content
  mkrepo
  U "flatpak remotes --user | grep -q test || flatpak remote-add --user --gpg-import=/tmp/pub.gpg test http://127.0.0.1:8000/repo" >/dev/null 2>&1
  : > /tmp/http.log; serve 0.25
  U "flatpak install --user -y --noninteractive test org.privos.TestPlatform//1 >/dev/null 2>&1"
  U 'flatpak install --user -y --noninteractive test org.privos.FlatpakBig > /tmp/inst1.log 2>&1 & echo $! > /tmp/inst1.pid; sleep 9; kill -KILL $(cat /tmp/inst1.pid) 2>/dev/null; sleep 1'
  n1=$(grep -c '\.filez' /tmp/http.log); st=$(find /home/user/.local/share/flatpak/repo/tmp -mindepth 1 -maxdepth 1 2>/dev/null | head -n 5 | tr '\n' ' ')
  echo "after kill: $n1 object requests, left in repo/tmp: $st"; tail -n 3 /tmp/inst1.log | tr '\r' '\n' | tail -n 2
  ck "the kill came while objects were on their way (so the test means something)" "$([ "$n1" -ge 1 ]; echo $?)" "requests=$n1"
  ck "killed half way: the app is NOT installed and flatpak did not leave a half installation" "$(! U 'flatpak list --user --columns=application' | grep -q FlatpakBig; echo $?)" "requests=$n1"
  : > /tmp/http.log; serve 0
  o=$(U "flatpak install --user -y --noninteractive test org.privos.FlatpakBig 2>&1; echo rc=\$?" | tail -n 4); echo "$o"
  n2=$(grep -c '\.filez' /tmp/http.log)
  ck "started again, the install completes" "$(echo "$o" | grep -q 'rc=0'; echo $?)" "second run: $n2 object requests (first run: $n1)"
  echo "INFO|resume|first run $n1 object requests before the kill, second run $n2 object requests for $(ls /root/repo/objects/*/*.filez | wc -l) objects in the repository"
  o=$(UB "flatpak run org.privos.FlatpakBig data 2>&1"); ck "all 20 data files arrived intact" "$(echo "$o" | grep -q 'blobs=20'; echo $?)" "$o"
  ;;
tor)
  # the "internet": a veth pair to a namespace with the peer server at 203.0.113.7
  ip netns add peer && ip link add vdirect type veth peer name vpeer && ip link set vpeer netns peer && ip addr add 203.0.113.1/24 dev vdirect && ip link set vdirect up && \
  ip netns exec peer ip addr add 203.0.113.7/24 dev vpeer && ip netns exec peer ip link set vpeer up && ip netns exec peer ip link set lo up && \
  ip route add default via 203.0.113.7 dev vdirect metric 50
  (ip netns exec peer python3 $P/peer.py > /tmp/peer.out 2>&1 &); sleep 1; : > /tmp/peer.log
  echo secret > /home/user/secret.txt; chown user:user /home/user/secret.txt; mkdir -p /run/user/1000; chown user:user /run/user/1000; chmod 700 /run/user/1000
  mkrepo; serve 0
  U "flatpak remotes --user | grep -q test || flatpak remote-add --user --gpg-import=/tmp/pub.gpg test http://127.0.0.1:8000/repo" >/dev/null 2>&1
  o=$(U "flatpak install --user -y --noninteractive test $APP 2>&1; echo rc=\$?" | tail -n 3); echo "$o"
  ck "the test app is installed for the Tor checks" "$(U 'flatpak list --user --columns=application' | grep -q $APP; echo $?)" "$(echo "$o" | tail -n 1)"
  ck "mode: standalone, role: not gateway (the strict Desktop role)" "$([ "$(cat /run/privos/mode)" = standalone ] && ! grep -q gateway /run/privos/role 2>/dev/null; echo $?)" "mode=$(cat /run/privos/mode) role=$(cat /run/privos/role 2>&1)"
  # --- Desktop role: no network permission
  probe nonet; grep -E '^(ifaces|tcp_peer|udp_peer)=' /tmp/probe.nonet | tr '\n' ' '; echo
  ck "Desktop: without the network permission the app has no network at all" "$([ "$(pv nonet ifaces)" = lo ] && [ "$(pv nonet tcp_peer)" != ok:hello-tcp ] && [ "$(pv nonet udp_peer)" != ok:hello-udp ]; echo $?)" "ifaces=$(pv nonet ifaces) tcp=$(pv nonet tcp_peer) udp=$(pv nonet udp_peer)"
  # --- Desktop role: WITH the network permission
  U "flatpak override --user --share=network $APP"
  probe net; cat /tmp/probe.net | head -n 26
  ck "Desktop: with network permission the app shares the network: it sees the real interfaces" "$(pv net ifaces | grep -q -E 'vdirect|eth|en'; echo $?)" "ifaces=$(pv net ifaces)"
  ck "Desktop: TCP to the 'internet' does not get through (redirected into Tor, which has nowhere to go here)" "$([ -n "$(pv net tcp_peer)" ] && [ "$(pv net tcp_peer)" != ok:hello-tcp ]; echo $?)" "tcp=$(pv net tcp_peer)"
  ck "Desktop: UDP to the 'internet' is dropped" "$([ "$(pv net udp_peer)" = send-EPERM ]; echo $?)" "udp=$(pv net udp_peer)"
  ck "Desktop: local networks and IPv6 stay out of reach too" "$([ "$(pv net udp_local)" = send-EPERM ] && [ "$(pv net inet6_socket)" != ok ]; echo $?)" "local=$(pv net udp_local) inet6=$(pv net inet6_socket)"
  ck "Desktop: the peer saw NOTHING from the Flatpak app" "$(! grep -q flatpak /tmp/peer.log; echo $?)" "$(tail -c 120 /tmp/peer.log)"
  ck "Desktop: the app is the user, no caps, no extra privileges" "$([ "$(pv net capeff)" = 0000000000000000 ] && [ "$(pv net nonewprivs)" = 1 ]; echo $?)" "gid=$(pv net gid) groups=$(pv net groups)"
  ck "Desktop: it cannot make a network namespace of its own to get around the rules" "$([ "$(pv net unshare_net)" != ALLOWED ] && [ "$(pv net unshare_user)" != ALLOWED ] && [ "$(pv net packet_socket)" != ALLOWED ]; echo $?)" "net=$(pv net unshare_net) user=$(pv net unshare_user) packet=$(pv net packet_socket)"
  # --- started the way its launcher entry does it: a group of its own
  FP=/usr/lib/privos/bin/flatpak; : > /tmp/peer.log
  (UB "$FP run $APP sleep 6" > /dev/null 2>&1 &); sleep 3
  o=$(ls /sys/fs/cgroup/privosapps.slice/ | grep "^app-$APP-"); n=$(cat /sys/fs/cgroup/privosapps.slice/app-$APP-*/cgroup.procs 2>/dev/null | wc -l)
  ck "launcher entry: the app and everything it consists of runs in a group of its own" "$([ -n "$o" ] && [ "$n" -ge 2 ]; echo $?)" "$o, $n processes"
  o=$(U 'privos-net list --json'); ck "privos-net knows that it runs" "$(echo "$o" | grep -q "\"$APP\": 1"; echo $?)" "$o"
  sleep 5; ck "... and the group is gone when it has ended" "$(! ls /sys/fs/cgroup/privosapps.slice/ | grep -q "^app-$APP-"; echo $?)" "$(ls /sys/fs/cgroup/privosapps.slice/ | tr '\n' ' ')"
  probe own; ck "launcher entry: through Tor, like before" "$([ "$(pv own tcp_peer)" = "$(pv net tcp_peer)" ] && [ "$(pv own udp_peer)" = send-EPERM ] && ! grep -q flatpak /tmp/peer.log; echo $?)" "tcp=$(pv own tcp_peer) udp=$(pv own udp_peer)"
  # --- a part that the app starts through Flatpak's portal: it is started by the portal, not by the app
  (UB "$FP run $APP spawn 0 sleep 7" > /dev/null 2>&1 &); sleep 5; n=$(cat /sys/fs/cgroup/privosapps.slice/app-$APP-*/cgroup.events | grep -c 'populated 1')
  ck "a part that the app starts through Flatpak's portal is in a group of the app, too" "$([ "$n" = 2 ]; echo $?)" "$n groups; $(for p in $(pgrep -u user -x ftest); do cut -d: -f3 /proc/$p/cgroup; done | sort -u | tr '\n' ' ')"
  part part; ck "... it goes through Tor" "$([ "$(pv part spawn)" = ok ] && [ "$(pv part tcp_peer)" = "$(pv net tcp_peer)" ] && [ "$(pv part udp_peer)" = send-EPERM ] && ! grep -q flatpak /tmp/peer.log; echo $?)" "spawn=$(pv part spawn) tcp=$(pv part tcp_peer) udp=$(pv part udp_peer)"
  part alone 12; ck "... or it has no network at all, when the app starts it that way (a browser's page)" "$([ "$(pv alone uid)" != "" ] && [ "$(pv alone ifaces)" = lo ]; echo $?)" "spawn=$(pv alone spawn) ifaces=$(pv alone ifaces)"
  sleep 3; t0=$(date +%s%N); UB "sh -c 'for i in 1 2 3 4 5; do /usr/bin/flatpak run $APP hello; done'" > /dev/null; t1=$(date +%s%N); UB "sh -c 'for i in 1 2 3 4 5; do $FP run $APP hello; done'" > /dev/null; t2=$(date +%s%N)
  echo "INFO|the group of an app costs $(( (t2 - t1 - t1 + t0) / 5000000 )) ms at its start ($(( (t1 - t0) / 5000000 )) ms without it)"
  # --- Hardware Spoof: what /usr/lib/privos/spoof writes at the start of the computer
  printf 'force_gl_renderer=NVIDIA GeForce RTX 4090/PCIe/SSE2\nforce_vk_devicename=A card (with "signs" and $words)\n' > /run/privos/spoof-apps; chmod 644 /run/privos/spoof-apps
  probe spoofed; ck "Hardware Spoof: the app gets the other name of the graphics card" "$([ "$(pv spoofed card_gl)" = 'NVIDIA GeForce RTX 4090/PCIe/SSE2' ] && [ "$(pv spoofed card_vk)" = 'A card (with "signs" and $words)' ]; echo $?)" "gl=$(pv spoofed card_gl) vk=$(pv spoofed card_vk)"
  rm -f /run/privos/spoof-apps; probe plain; ck "... and nothing of it when it is off" "$([ -n "$(pv plain uid)" ] && ! grep -q '^card_' /tmp/probe.plain; echo $?)" ""
  # --- the rules of Settings > Apps
  o=$(U "privos-net block $APP --json"); probe blocked
  ck "no internet: TCP is refused at once, UDP is refused, the app itself runs" "$(echo "$o" | grep -q '"ok": true' && [ "$(pv blocked uid)" != "" ] && [ "$(pv blocked tcp_peer)" != "$(pv own tcp_peer)" ] && ! pv blocked tcp_peer | grep -q '^ok'; echo $?)" "tcp=$(pv blocked tcp_peer) udp=$(pv blocked udp_peer)"
  part partblocked; ck "... and it holds for a part that the app starts through Flatpak's portal" "$([ "$(pv partblocked spawn)" = ok ] && [ "$(pv partblocked uid)" != "" ] && [ "$(pv partblocked tcp_peer)" = "$(pv blocked tcp_peer)" ] && [ "$(pv partblocked udp_peer)" = "$(pv blocked udp_peer)" ]; echo $?)" "spawn=$(pv partblocked spawn) tcp=$(pv partblocked tcp_peer) udp=$(pv partblocked udp_peer)"
  U "privos-net allow $APP" > /dev/null
  o=$(printf 'wrong-one\n' | U "privos-net vpn $APP --json"); ck "the VPN for it: not without root's password" "$(echo "$o" | grep -q bad-password; echo $?)" "$o"
  echo 'root:privos-test-only-1' | chpasswd; o=$(printf 'privos-test-only-1\n' | U "privos-net vpn $APP --json"); ck "... and with it" "$(echo "$o" | grep -q '"ok": true' && grep -q "^$APP vpn$" /etc/privos/apps.conf; echo $?)" "$o $(grep $APP /etc/privos/apps.conf)"
  probe novpn; ck "it is set to the VPN and none is on: no way out, not even through Tor" "$(! pv novpn tcp_peer | grep -q '^ok' && [ "$(pv novpn tcp_peer)" != "$(pv own tcp_peer)" ] && ! grep -q flatpak /tmp/peer.log; echo $?)" "tcp=$(pv novpn tcp_peer) udp=$(pv novpn udp_peer)"
  part partnovpn; ck "... nor for a part that the app starts through Flatpak's portal" "$([ "$(pv partnovpn uid)" != "" ] && [ "$(pv partnovpn tcp_peer)" = "$(pv novpn tcp_peer)" ] && ! grep -q flatpak /tmp/peer.log; echo $?)" "spawn=$(pv partnovpn spawn) tcp=$(pv partnovpn tcp_peer) udp=$(pv partnovpn udp_peer)"
  o=$(U "privos-run $APP -- /usr/bin/python3 -c 'print(5)' 2>&1"); ck "another program cannot start under its name" "$([ "$(echo "$o" | grep -c '^5')" = 0 ]; echo $?)" "$o"
  o=$(U "privos-run $APP -- flatpak run --command=sh org.privos.FlatpakBig 2>&1"); ck "... nor another Flatpak app" "$(! echo "$o" | grep -q hello; echo $?)" "$(echo "$o" | head -n 2)"
  U "privos-net tor $APP" > /dev/null; ck "back to Tor: the list is empty again" "$(! grep -q "^$APP" /etc/privos/apps.conf; echo $?)" ""
  FP=
  ;;
uirepo)
  # for tools/appsuitest.py: a signed repository served on 127.0.0.1 and added as the remote "test" of the user, and its catalog fetched
  touch /root/withrisky; mkrepo; serve ${2:-0}        # (the window test also gets the app that asks for the home folder)
  U "flatpak remote-add --user --gpg-import=/tmp/pub.gpg test http://127.0.0.1:8000/repo" >/dev/null 2>&1
  U "flatpak update --user --appstream test 2>&1 | tail -n 2"
  ck "the test remote is added and lists the apps" "$(U 'flatpak remote-ls --user test --columns=application' | grep -q FlatpakTest; echo $?)" ""
  ;;
serveonly)
  serve ${2:-0}; echo "served, $2 seconds per object"
  ;;
publishv2)
  export GNUPGHOME=/root/gpg; KEY=$(gpg --list-keys --with-colons | awk -F: '/^fpr/{print $10; exit}'); SIGN="--gpg-homedir=$GNUPGHOME --gpg-sign=$KEY"
  mkapp $APP $P/ftest-v2 0; flatpak build-export $SIGN --arch=x86_64 /root/repo /root/b/$APP stable >/dev/null 2>&1; flatpak build-update-repo $SIGN --no-update-appstream /root/repo >/dev/null 2>&1
  echo "published v2 of the test app"
  ;;
apps)
  ck "the image carries the helper of the Apps window and its launcher entry" "$(for f in backend ops perms catalog; do [ -f /usr/lib/privos/flatpak/privos_flatpak/$f.py ] || exit 1; done; [ -f /usr/share/applications/privos-apps.desktop ] && [ -f /usr/share/icons/hicolor/scalable/apps/privos-apps.svg ] && grep -q '^Exec=privos-shell apps' /usr/share/applications/privos-apps.desktop; echo $?)" ""
  ck "the shell of the image has the Apps window, and privos-shell has the apps command" "$([ -f /usr/share/privos/shell/Apps.qml ] && [ -f /usr/share/privos/shell/AppsView.qml ] && grep -q 'Apps {}' /usr/share/privos/shell/shell.qml && grep -q 'tell apps' /usr/bin/privos-shell; echo $?)" ""
  ck "Super+A and the window rule of the Apps window are in the Hyprland config of new users" "$(grep -q 'privos-shell apps' /etc/skel/.config/hypr/hyprland.lua && grep -q 'PrivOS Apps' /etc/skel/.config/hypr/hyprland.lua; echo $?)" ""
  mkrepo; serve 0
  # a clean start whatever the phases before left behind: nothing installed, no test remote, no catalog of it
  # (also Flathub, which the first phase added: it cannot be reached here, and one source that cannot be asked fails the whole update check)
  # (a runtime that an earlier phase installed on purpose is PINNED by flatpak and survives `uninstall --unused`; the pin outlives the runtime, so remove the pins too)
  U 'for p in $(flatpak pin --user 2>/dev/null); do flatpak pin --user --remove "$p" >/dev/null 2>&1; done'
  U "flatpak uninstall --user -y --noninteractive --all >/dev/null 2>&1; flatpak remote-delete --user --force test >/dev/null 2>&1; flatpak remote-delete --user --force flathub >/dev/null 2>&1; rm -rf ~/.local/share/flatpak/appstream/test ~/.cache/privos-apps ~/.local/share/flatpak/overrides"
  U "flatpak remote-add --user --gpg-import=/tmp/pub.gpg test http://127.0.0.1:8000/repo" >/dev/null 2>&1
  cp $P/appsdrive.py /tmp/appsdrive.py; chmod 644 /tmp/appsdrive.py
  o=$(UB "python3 /tmp/appsdrive.py v1 2>&1"); echo "$o"
  serve 0.25
  o=$(UB "python3 /tmp/appsdrive.py slow 2>&1"); echo "$o"
  serve 0
  mkapp $APP $P/ftest-v2 0; flatpak build-export $SIGN --arch=x86_64 /root/repo /root/b/$APP stable >/dev/null 2>&1; flatpak build-update-repo $SIGN --no-update-appstream /root/repo >/dev/null 2>&1
  o=$(UB "python3 /tmp/appsdrive.py v2 2>&1"); echo "$o"
  ;;
auto)
  BIG=org.privos.FlatpakBig; ST=/home/user/.local/state/privos/app-updates.json
  mkrepo; serve 0
  U 'for p in $(flatpak pin --user 2>/dev/null); do flatpak pin --user --remove "$p" >/dev/null 2>&1; done'
  U "flatpak uninstall --user -y --noninteractive --all >/dev/null 2>&1; flatpak remote-delete --user --force test >/dev/null 2>&1; flatpak remote-delete --user --force flathub >/dev/null 2>&1"
  rm -f $ST; python3 -I $P/say.py '{"do":"auto","on":true}'
  o=$(U "privos-flatpak auto; echo rc=\$?"); ck "no app was ever installed from anywhere: nothing to ask, nothing to say" "$([ "$o" = rc=0 ]; echo $?)" "$o"
  U "flatpak remote-add --user --gpg-import=/tmp/pub.gpg test http://127.0.0.1:8000/repo; flatpak install --user -y --noninteractive test $APP $BIG" >/dev/null 2>&1
  v() { o1=$(UB "flatpak run $APP hello 2>&1" | grep -o 'app v[0-9]*'); o2=$(UB "flatpak run $BIG hello 2>&1" | grep -o 'app v[0-9]*'); echo "$o1, $o2"; }
  s() { python3 -I -c 'import json,sys; o=json.load(open(sys.argv[1])); print(o.get("fails"), [h["id"] for h in o.get("held", [])], [(m["id"], m["arg"]) for h in o.get("held", []) for m in h["more"]], o.get("names"), o.get("error"))' $ST; }
  rm -f $ST; o="$(v)"; o3=$(U "privos-flatpak auto; echo rc=\$?"); ck "two apps in version 1, and nothing new" "$([ "$o" = 'app v1, app v1' ] && echo "$o3" | grep -q '"updated": \[\], "held": \[\]' && [ "$(v)" = "$o" ]; echo $?)" "$o / $o3 / $(s)"
  export GNUPGHOME=/root/gpg; out() { flatpak build-export $SIGN --arch=x86_64 /root/repo /root/b/$1 stable >/dev/null 2>&1; flatpak build-update-repo $SIGN --no-update-appstream /root/repo >/dev/null 2>&1; }
  mkapp $APP $P/ftest-v2 0; out $APP; mkapp $BIG $P/ftest-v2 1 'filesystems=home;\n'; out $BIG
  o=$(U "privos-flatpak auto; echo rc=\$?"); ck "it has looked a moment ago: not again today" "$([ "$o" = rc=0 ] && [ "$(v)" = 'app v1, app v1' ]; echo $?)" "$o"
  day() { python3 -I -c 'import json,sys; o=json.load(open(sys.argv[1])); o["at"] -= 86400; f=open(sys.argv[1], "w"); json.dump(o, f); f.close()' $ST; }
  day; python3 -I $P/say.py '{"do":"auto","on":false}'; o=$(U "privos-flatpak auto; echo rc=\$?"); ck "a day later, but it is switched off in Settings: nothing" "$([ "$o" = rc=0 ] && [ "$(v)" = 'app v1, app v1' ]; echo $?)" "$o"
  python3 -I $P/say.py '{"do":"auto","on":true}'; o=$(U "privos-flatpak auto; echo rc=\$?"); o2="$(v)"; echo "$o / $o2 / $(s)"
  ck "switched on: the update comes without a question" "$(echo "$o2" | grep -q '^app v2' && echo "$o" | grep -q '"updated": \["FlatpakTest"\], "held": \["FlatpakBig"\]'; echo $?)" "$o / $o2"
  ck "... and the one that wants the whole home folder waits, and it is written down what it wants" "$(echo "$o2" | grep -q 'v1$' && s | grep -q "^0 \['$BIG'\] \[('fs-home', 'home')\]"; echo $?)" "$(s)"
  day; o=$(U "privos-flatpak auto"); ck "the next day it still waits, and that is not told again" "$(echo "$o" | grep -q '"held": \[\]' && s | grep -q "$BIG" && [ "$(v)" = "$o2" ]; echo $?)" "$o"
  U "flatpak update --user -y --noninteractive $BIG" >/dev/null 2>&1; day; o=$(U "privos-flatpak auto"); ck "somebody has agreed to it: nothing waits any more" "$([ "$(v)" = 'app v2, app v2' ] && s | grep -q '^0 \[\]'; echo $?)" "$o / $(v) / $(s)"
  was=$(U "flatpak list --user --columns=ref,active"); mkapp $APP $P/ftest-v1 0; flatpak build-export --arch=x86_64 /root/repo /root/b/$APP stable >/dev/null 2>&1; flatpak build-update-repo $SIGN --no-update-appstream /root/repo >/dev/null 2>&1
  day; o=$(U "privos-flatpak auto"); ck "an update that nobody has signed: not installed, and the window can say why" "$([ "$(U "flatpak list --user --columns=ref,active")" = "$was" ] && s | grep -q '^1 ' && s | grep -qi 'signature\|gpg'; echo $?)" "$o / $(s)"
  out $APP; kill $(cat /tmp/http.pid); rm -f /tmp/http.pid; o=$(U "privos-flatpak auto"); ck "... the next try is not at once" "$([ -z "$o" ]; echo $?)" "$o"
  day; o=$(U "privos-flatpak auto"); ck "nobody answers: the second failure, everything stays as it is" "$([ "$(U "flatpak list --user --columns=ref,active")" = "$was" ] && s | grep -q '^2 '; echo $?)" "$o / $(s)"
  serve 0; day; o=$(U "privos-flatpak auto"); ck "... and it is there again: the update comes" "$([ "$(v)" = 'app v1, app v2' ] && s | grep -q '^0 '; echo $?)" "$o / $(v) / $(s)"
  o=$(su - guest -c "privos-flatpak auto --now; echo rc=\$?" 2>&1 | tail -n 1); ck "in the Private session: never" "$([ "$o" = rc=0 ] && [ ! -e /home/guest/.local/state/privos/app-updates.json ]; echo $?)" "$o"
  ;;
esac
echo "PHASE-DONE|$1"
'''


SAY = r'''import socket, sys
s = socket.socket(socket.AF_UNIX)
s.settimeout(20)
s.connect("/run/privos/zenup.sock")
s.sendall(sys.argv[1].encode() + b"\n")
print(s.recv(4096).decode().strip())
'''

# ------------------------------------------------------------------------------------------------ host side
def png(w=64, h=64, rgb=(0x8a, 0x8a, 0x94)):
    raw = b''.join(b'\0' + bytes(rgb) * w for _ in range(h))
    def chunk(t, d):
        return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0)) + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b'')


def extra_drive(img, ident, serial):
    """A read-only second virtio disk (the payload tar, /dev/disk/by-id/virtio-SERIAL in the VM)."""
    return ['-drive', 'file=%s,if=none,id=%s,format=raw,readonly=on' % (img, ident), '-device', 'virtio-blk-pci,drive=%s,serial=%s' % (ident, serial)]


def build_payload(outdir):
    d = os.path.join(outdir, 'payload'); shutil.rmtree(d, ignore_errors=True); os.makedirs(d)
    src = os.path.join(d, 'ftest.c')
    open(src, 'w').write(FTEST_C)
    for v in ('1', '2'):
        subprocess.run(['gcc', '-static', '-O2', '-s', '-DVERSION="%s"' % v, '-o', os.path.join(d, 'ftest-v' + v), src], check=True)
    os.unlink(src)
    ld = shutil.which('ldconfig') or '/usr/bin/ldconfig'
    shutil.copy(os.path.realpath(ld), os.path.join(d, 'ldconfig'))     # static on the build host: the runtime has no libraries
    if b'statically linked' not in subprocess.run(['file', '-L', os.path.join(d, 'ldconfig')], capture_output=True).stdout and \
       b'static-pie' not in subprocess.run(['file', '-L', os.path.join(d, 'ldconfig')], capture_output=True).stdout:
        raise SystemExit('the ldconfig of this computer is not static: the test runtime cannot use it')
    open(os.path.join(d, 'icon.png'), 'wb').write(png())
    for name, text in (('peer.py', PEER), ('slow.py', SLOW), ('fp.sh', FP_SH), ('appsdrive.py', APPSDRIVE), ('say.py', SAY)):
        open(os.path.join(d, name), 'w').write(text)
    tarp = os.path.join(outdir, 'payload.tar')
    with tarfile.open(tarp, 'w') as t:
        for n in sorted(os.listdir(d)):
            t.add(os.path.join(d, n), arcname='p/' + n)
    return tarp


def through_vpn(vm):
    """the app and a real WireGuard server, inside the VM"""
    import vpntest
    from vmdesk import Desk
    d = Desk.__new__(Desk)
    d.vm, d.outdir, d.log = vm, OUT, False
    t = vpntest.T(desk=d)
    vm.run('ip link del vdirect; ip netns del peer; echo cleaned', 30)
    check('a VPN server in the VM, and the VPN is on', t.connect())
    out = t.sh("su - user -c 'flatpak list --user --columns=application'")
    if APP not in out:
        t.sh('bash /root/p/fp.sh repo', 600)
    t.sh("su - user -c 'flatpak override --user --share=network %s'" % APP)
    r = t.sh("printf '%%s\\n' %s | su - user -c 'privos-net vpn %s --json'" % (PW, APP))
    check('root allows the app to use the VPN', '"ok": true' in r, r)

    def probe(how='probe'):
        t.seen(reset=True)
        out = t.sh("su - user -c 'export XDG_RUNTIME_DIR=/run/user/1000; dbus-run-session -- /usr/lib/privos/bin/flatpak run %s %s 203.0.113.7' 2>&1" % (APP, how), 90)
        return dict(re.findall(r'^(\w+)=(.*)$', out, re.M)), t.seen(reset=True)
    f, s = probe()
    check('it gets through: TCP and UDP', f.get('tcp_peer', '').startswith('ok') and f.get('udp_peer', '').startswith('ok'), {k: f.get(k) for k in ('tcp_peer', 'udp_peer')})
    check('... from the address inside the tunnel', s['served'].get('tcp from 10.0.0.2') and s['served'].get('udp from 10.0.0.2') and not [k for k in s['served'] if '192.168.77.10' in k], s['served'])
    f, s2 = probe('spawn 0 probe')
    check("a part that the app starts through Flatpak's portal goes the same way", f.get('tcp_peer', '').startswith('ok') and f.get('udp_peer', '').startswith('ok') and s2['served'].get('tcp from 10.0.0.2') and s2['served'].get('udp from 10.0.0.2')
          and not [k for k in s2['served'] if '192.168.77.10' in k], ({k: f.get(k) for k in ('spawn', 'tcp_peer', 'udp_peer')}, s2['served']))
    s['wire'] = {**s['wire'], **s2['wire']}
    odd = [k for k in s['wire'] if k not in ('ARP', 'DHCP', 'UDP 192.168.77.10 > 198.51.100.9:51820')]
    check('... and the wire sees only WireGuard', not odd, odd)
    t.sh("su - user -c 'privos-net tor %s'" % APP)
    f, s = probe()
    check('back to Tor: nothing of it is in the tunnel any more', not f.get('tcp_peer', '').startswith('ok:hello') and not s['served'], (f.get('tcp_peer'), s['served']))


APP = 'org.privos.FlatpakTest'


def main():
    os.makedirs(OUT, exist_ok=True)
    tarp = build_payload(OUT)
    if HELPER:
        with tarfile.open(tarp, 'a') as t:
            t.add(HELPER, arcname='helper', filter=lambda ti: None if '__pycache__' in ti.name else ti)
    sys.path.insert(0, HERE)
    vm = VM(IMG, os.path.join(OUT, 'vm'), mem='2G', cpus=2, direct=False,
            nics=['-netdev', 'user,id=n0,restrict=on', '-device', 'virtio-net-pci,netdev=n0'],
            extra=extra_drive(tarp, 'pl', 'payload'))
    try:
        print('boot:', vm.boot(), flush=True); print('login:', vm.login_root(PW), flush=True)
        vm.run('mkdir -p /root && tar -xf /dev/disk/by-id/virtio-payload -C /root && ls /root/p | tr "\\n" " "', 60)
        if HELPER:
            print('helper overlay:', vm.run('cp /root/helper/*.py /usr/lib/privos/flatpak/privos_flatpak/ && echo helper-overlay-done', 30).strip()[-40:], flush=True)
        for ph in PHASES:
            print('\n===== phase %s =====' % ph, flush=True)
            if ph == 'vpn':
                through_vpn(vm)
                continue
            out = vm.run('bash /root/p/fp.sh %s 2>&1' % ph, timeout=900)
            for line in out.splitlines():
                m = re.match(r'CHECK\|(PASS|FAIL)\|([^|]*)\|(.*)$', line.strip())
                if m:
                    check(m.group(2), m.group(1) == 'PASS', m.group(3))
                elif line.strip() and not line.startswith(('root@', 'user@')):
                    print('   ', line[:200])
            if 'PHASE-DONE|%s' % ph not in out:
                check('phase %s ran to its end' % ph, False, out[-300:])
    finally:
        vm.close()
    bad = [n for n, ok in RESULTS if not ok]
    print('\n%d checks, %d failed%s' % (len(RESULTS), len(bad), (': ' + '; '.join(bad)) if bad else ''))
    print('FLATPAKTEST-EXIT=%d' % len(bad))
    return len(bad)


if __name__ == '__main__':
    sys.exit(min(main(), 1))
