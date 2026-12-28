"""Photos from the phone (the window is PhoneView.qml, docs/SHARE.md in the source tree). The PC shows a QR code; the phone opens the page behind it and sends
files, which end up in one folder. It runs in a box (privos-share): it can write into that folder and nowhere else, and it cannot open connections.

    phone.py FOLDER [--fetch]

--fetch: the window takes every file away as soon as it is there (into the vault), so the folder is only a stop on the way: in memory, with little room.
It answers {"taken": n, "ok": true | false}; only then the phone hears that the file has arrived.
The key is in the QR code, behind the # of the address, which a browser never sends. Everything after that is encrypted with it (phone.js, seal.py): who
listens in the Wi-Fi sees that something is sent, and how much. The page itself cannot be protected like that, because there is no HTTPS: who can change
what goes through the Wi-Fi (not only listen) could change the page.

Out come lines for the window: {"event": "ready", "url", "rows", "wifi" (or a cable)}, "phone" (it has opened the page), "file" (a new one: n, name, size), "progress" (n, got),
"done" (n, path), "failed" (n, why: full, broken, stopped), "end" (why)."""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import struct
import sys
import threading
import time
import unicodedata

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "files")]          # (the way to privos_files in the source tree; the image has both next to each other)
import door                                                       # noqa: E402
import seal                                                       # noqa: E402
import web                                                        # noqa: E402
from privos_files.qr import encode                                # noqa: E402

PART = 1 << 20
MOST_FILES, AT_ONCE = 20000, 6
SILENT = 120                                  # a file that gets nothing for so long is given up
TAKING = 100                                  # so long the window may need to take one away
SPARE = 100 << 20                             # so much stays free on the disk
TEMP = re.compile(r"\.privos-phone-[0-9a-f]{16}\.part\Z")


def clean(name):
    """what the phone calls it -> a name for a file here: no folders, nothing hidden, nothing that is not a visible letter"""
    name = unicodedata.normalize("NFC", str(name)[:1000]).replace("\\", "/").rpartition("/")[2]
    name = " ".join("".join(c if c.isprintable() else " " for c in name).split()).lstrip(". ").rstrip(". ")
    stem, dot, end = name.rpartition(".")
    if not dot or len(end.encode()) > 20:
        stem, dot, end = name, "", ""
    while len((stem + dot + end).encode()) > 200:
        stem = stem[:-1]
    return (stem + dot + end) or "file"


class File:
    def __init__(self, n, name, size, stamp, tag):
        self.n, self.name, self.size, self.stamp = n, name, size, stamp
        self.temp = ".privos-phone-%s.part" % tag
        self.got, self.next, self.fd, self.at, self.told = 0, 1, -1, time.monotonic(), 0.0
        self.lock, self.taken, self.good = threading.Lock(), threading.Event(), False


class Inbox:
    def __init__(self, folder, fetch):
        self.path, self.fetch = os.path.realpath(folder), fetch
        self.fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        self.lock, self.open, self.over, self.count = threading.Lock(), {}, {}, 0
        self.sweep()

    def sweep(self):
        """what a window that was closed in the middle has left behind"""
        for name in os.listdir(self.fd):
            if self.fetch or TEMP.match(name):
                try:
                    os.unlink(name, dir_fd=self.fd)
                except OSError:
                    pass

    def room(self, size):
        s = os.fstatvfs(self.fd)
        free = s.f_bavail * s.f_frsize
        with self.lock:
            free -= sum(f.size - f.got for f in self.open.values())
        return free - size > (free // 4 if self.fetch else SPARE)

    def begin(self, tag, about):
        name, size, stamp = clean(about.get("name", "")), about.get("size"), about.get("time")
        if not isinstance(size, int) or isinstance(size, bool) or not 0 <= size < 1 << 44:
            raise web.Refused(400)
        if not self.room(size):
            if self.fetch and os.listdir(self.fd):
                raise web.Refused(503)                            # (what is here is taken away in a moment)
            raise web.Refused(507)
        with self.lock:
            if tag in self.open or tag in self.over:
                return None                                       # (the phone did not get the answer)
            if self.count >= MOST_FILES:
                raise web.Refused(507)
            if len(self.open) >= AT_ONCE:
                raise web.Refused(503)
            self.count += 1
            f = File(self.count, name, size, stamp if isinstance(stamp, (int, float)) and 0 < stamp < 1e14 else None, tag.hex())
            f.fd = os.open(f.temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=self.fd)
            self.open[tag] = f
        door.say(event="file", n=f.n, name=f.name, size=f.size)
        if size == 0:
            self.finish(tag, f)
            self.arrived(tag)
        return f

    def part(self, tag, number, data):
        if self._part(tag, number, data):
            self.arrived(tag)

    def arrived(self, tag):
        """the end of a file: the phone hears that it is there when it really is where it belongs"""
        f = self.over[tag]
        if self.fetch and not f.taken.wait(TAKING):
            f.good = False
        if self.fetch and not f.good:
            raise web.Refused(507)

    def answer(self, n, ok):
        with self.lock:
            f = next((f for f in self.over.values() if f.n == n), None)
        if f and not f.taken.is_set():
            f.good = ok
            if not ok:
                try:
                    os.unlink(f.name, dir_fd=self.fd)
                except OSError:
                    pass
            f.taken.set()

    def _part(self, tag, number, data):
        """-> True when this was the last piece"""
        with self.lock:
            f = self.open.get(tag)
            if f is None:
                if tag in self.over:
                    return True                                   # (the last piece came twice)
                raise web.Refused(410)
        with f.lock:
            if number == f.next - 1:
                return tag in self.over
            want = min(PART, f.size - f.got)
            if number != f.next or len(data) != want or f.fd < 0:
                raise web.Refused(409)
            try:
                rest = memoryview(data)
                while rest:
                    rest = rest[os.write(f.fd, rest):]
            except OSError:
                self.drop(tag, f, "full")
                raise web.Refused(507) from None
            f.got += want
            f.next += 1
            f.at = time.monotonic()
            if f.got < f.size:
                if f.at - f.told > 0.2:
                    f.told = f.at
                    door.say(event="progress", n=f.n, got=f.got)
                return False
            self.finish(tag, f)
            return True

    def finish(self, tag, f):
        try:
            if f.stamp is not None:
                os.utime(f.fd, (time.time(), f.stamp / 1000))
            os.fsync(f.fd)
            os.close(f.fd)
            f.fd = -1
            f.name = name = self.place(f)
        except OSError:
            self.drop(tag, f, "broken")
            raise web.Refused(507) from None
        with self.lock:
            del self.open[tag]
            self.over[tag] = f
        door.say(event="done", n=f.n, name=name, path=os.path.join(self.path, name))

    def place(self, f):
        """the name it gets for good: never one that is taken"""
        stem, dot, end = f.name.rpartition(".")
        if not dot or not stem:
            stem, dot, end = f.name, "", ""
        for i in range(1, 100000):
            name = f.name if i == 1 else "%s (%d)%s%s" % (stem, i, dot, end)
            try:
                os.link(f.temp, name, src_dir_fd=self.fd, dst_dir_fd=self.fd, follow_symlinks=False)
            except FileExistsError:
                continue
            except OSError:                                       # a stick with FAT knows no links: the name is taken first, then replaced
                try:
                    os.close(os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o600, dir_fd=self.fd))
                except FileExistsError:
                    continue
                os.rename(f.temp, name, src_dir_fd=self.fd, dst_dir_fd=self.fd)
                return name
            os.unlink(f.temp, dir_fd=self.fd)
            return name
        raise OSError

    def drop(self, tag, f, why):
        with self.lock:
            if self.open.pop(tag, None) is None:
                return
        if f.fd >= 0:
            os.close(f.fd)
            f.fd = -1
        try:
            os.unlink(f.temp, dir_fd=self.fd)
        except OSError:
            pass
        door.say(event="failed", n=f.n, why=why)

    def tidy(self, all_of_them=False):
        now = time.monotonic()
        with self.lock:
            old = [(t, f) for t, f in self.open.items() if all_of_them or now - f.at > SILENT]
        for t, f in old:
            with f.lock:
                self.drop(t, f, "stopped")


class Phone:
    def __init__(self, folder, fetch):
        self.key = secrets.token_bytes(32)
        # (the name of the page: who only finds the open port does not see what it is for)
        self.way = "/" + base64.b32encode(hmac.new(self.key, b"page", hashlib.sha256).digest()).decode().lower()[:8]
        self.box = Inbox(folder, fetch)
        self.here = False
        with open(os.path.join(HERE, "phone.html"), encoding="utf-8") as f:
            page = f.read()
        for mark, name in (("@CRYPTO@", "phone.js"), ("@PAGE@", "page.js")):
            with open(os.path.join(HERE, name), encoding="utf-8") as f:
                page = page.replace(mark, f.read())
        self.page = page

    def answer(self, req):
        if req.path != self.way:
            raise web.Refused(404)
        if req.method != "POST":
            nonce = secrets.token_urlsafe(16)
            rules = "default-src 'none'; script-src 'nonce-%s'; style-src 'nonce-%s'; img-src data:; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'" % (nonce, nonce)
            return web.Reply(200, self.page.replace("@NONCE@", nonce).encode(), "text/html; charset=utf-8", [("Content-Security-Policy", rules)])
        body = req.body(12 + PART + seal.TAG)
        if len(body) < 12 + seal.TAG:
            raise web.Refused(400)
        tag, number = body[:8], struct.unpack("<I", body[8:12])[0]
        try:
            data = seal.unseal(self.key, body[:12], body[12:])
        except seal.Broken:
            time.sleep(0.5)
            raise web.Refused(403) from None
        if number:
            self.box.part(tag, number, data)
        else:
            try:
                about = json.loads(data.decode())
                if not isinstance(about, dict):
                    raise ValueError
            except ValueError:
                raise web.Refused(400) from None
            if "hello" in about:
                if not self.here:
                    self.here = True
                    door.say(event="phone", kind=about["hello"] if about["hello"] in ("iPhone", "iPad", "Android") else "")
            else:
                self.box.begin(tag, about)
        return web.Reply(200)


def main(folder, fetch=False):
    phone = Phone(folder, fetch)
    try:
        d = door.Door("lan")
    except door.NoDoor as e:
        door.say(event="end", why=str(e))
        return 1
    url = "http://%s:%d%s#%s" % (d.about["address"], d.about["port"], phone.way, base64.urlsafe_b64encode(phone.key).decode().rstrip("="))
    server = web.Server(d.listener, phone.answer, most=24, patience=30, idle=120)
    threading.Thread(target=server.run, daemon=True).start()
    rows = encode(url)
    door.say(event="ready", url=url, address=d.about["address"], wifi=d.about.get("wifi", True), rows=["".join("1" if x else "0" for x in r) if not isinstance(r, str) else r for r in rows])

    def order(what):
        if isinstance(what.get("taken"), int):
            phone.box.answer(what["taken"], what.get("ok") is True)
    why = d.wait(order, lambda news: None, phone.box.tidy)
    server.close()
    d.close()
    phone.box.tidy(True)
    if fetch:
        phone.box.sweep()
    door.say(event="end", why=why)
    return 0


if __name__ == "__main__":
    os.umask(0o077)
    try:
        sys.exit(main(sys.argv[1], "--fetch" in sys.argv[2:]))
    except KeyboardInterrupt:
        pass
