"""Files for a friend, over Tor (the window is SendView.qml, docs/SHARE.md in the source tree). Tor makes an address that leads to this program and to nothing
else; the friend opens it in Tor Browser and loads the files straight from this computer. Nobody in between can read them, and neither side learns the
other's address. It works as long as the window is open. The program runs in a box (privos-share): it can read these files and nothing else of the
user, and it cannot open connections.

    send.py PATH...            the first line of stdin may say {"once": true}: the link ends as soon as everything was loaded once

Out come lines for the window: {"event": "items", "items": [{name, size, dir, files}], "size", "left"}, "ready" (url), "published", "visit" (somebody
has opened the page), "load" (id, name, size, at), "progress" (id, at), "loaded" (id: it went out completely), "broken" (id), "end" (why)."""
import base64
import html
import json
import os
import re
import secrets
import stat
import struct
import sys
import threading
import time
import zlib
from urllib.parse import quote

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import door                                                       # noqa: E402
import web                                                        # noqa: E402

PIECE = 1 << 18
MOST = 100000                                 # files
BIG = 0xffffffff
GRACE = 60


class Changed(Exception):
    """the file is not what it was when it was offered"""


# ------------------------------------------------------------------------------------------------------- what is offered
class File:
    def __init__(self, path, name, st):
        self.path, self.name, self.size, self.mtime, self.crc = path, name, st.st_size, st.st_mtime, None
        self.lock = threading.Lock()

    def read(self, start, n):
        """n bytes from there, piece by piece"""
        fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_size != self.size or st.st_mtime != self.mtime:
                raise Changed
            while n:
                data = os.pread(fd, min(PIECE, n), start)
                if not data:
                    raise Changed
                yield data
                start += len(data)
                n -= len(data)
        finally:
            os.close(fd)

    def sum(self):
        with self.lock:
            if self.crc is None:
                c = 0
                for data in self.read(0, self.size):
                    c = zlib.crc32(data, c)
                self.crc = c
            return self.crc


class Item:
    """one thing that was chosen: a file, or a folder with everything in it"""

    def __init__(self, path):
        self.path = os.path.realpath(path)
        self.name = os.path.basename(self.path) or "files"
        self.files, self.folders, self.left = [], [], 0
        st = os.stat(self.path)
        self.dir = stat.S_ISDIR(st.st_mode)
        if self.dir:
            self._walk(self.path, self.name)
        elif stat.S_ISREG(st.st_mode):
            self.files.append(File(self.path, self.name, st))
        else:
            raise OSError
        self.size = sum(f.size for f in self.files)

    def _walk(self, path, name):
        """(links are left out: they can lead out of the folder, to something nobody has chosen)"""
        self.folders.append((name + "/", os.stat(path).st_mtime))
        for e in sorted(os.scandir(path), key=lambda e: e.name):
            if len(self.files) + len(self.folders) > MOST:
                raise ValueError
            try:
                st = e.stat(follow_symlinks=False)
                if stat.S_ISDIR(st.st_mode):
                    self._walk(e.path, name + "/" + e.name)
                elif stat.S_ISREG(st.st_mode) and os.access(e.path, os.R_OK):
                    self.files.append(File(e.path, name + "/" + e.name, st))
                else:
                    self.left += 1
            except OSError:
                self.left += 1


# ------------------------------------------------------------------------------------------------------- a .zip that is never written down
class Zip:
    """The files one after the other, not made smaller: like this its size is known before the first byte is read, every byte has its place, and a download
    that broke off can go on where it was. A list of parts: (length, function(start, n) -> pieces)."""

    def __init__(self, name, items):
        self.name, self.parts, self.size = name, [], 0
        self.etag = secrets.token_hex(8)
        entries = []
        for i in items:
            entries += [(n, t, None) for n, t in i.folders] + [(f.name, f.mtime, f) for f in i.files]
        index = []
        for n, t, f in entries:
            raw, size = n.encode("utf-8", "replace"), f.size if f else 0
            index.append((raw, t, f, size, self.size))
            self._add(30 + len(raw) + (20 if size >= BIG else 0), lambda raw=raw, t=t, f=f, size=size: self._local(raw, t, f, size))
            if f:
                self._file(f)
        start = self.size
        for e in index:
            raw, _, _, size, at = e
            wide = 8 * ((size >= BIG) * 2 + (at >= BIG))
            self._add(46 + len(raw) + (wide + 4 if wide else 0), lambda e=e: self._central(*e))
        self._add(*self._end(len(index), start, self.size - start))

    def _add(self, n, make):
        def give(at, count):
            data = make()
            if len(data) != n:
                raise Changed
            yield data[at:at + count]
        self.parts.append((n, give))
        self.size += n

    def _file(self, f):
        self.parts.append((f.size, f.read))
        self.size += f.size

    @staticmethod
    def _when(t):
        y, mo, d, h, mi, s = time.gmtime(max(t, 315532800))[:6]
        return struct.pack("<HH", h << 11 | mi << 5 | s // 2, min(y - 1980, 127) << 9 | mo << 5 | d)

    def _local(self, raw, t, f, size):
        wide = size >= BIG
        return (struct.pack("<IHHH", 0x04034b50, 45 if wide else 20, 0x800, 0) + self._when(t)
                + struct.pack("<IIIHH", f.sum() if f else 0, BIG if wide else size, BIG if wide else size, len(raw), 20 if wide else 0)
                + raw + (struct.pack("<HHQQ", 1, 16, size, size) if wide else b""))

    def _central(self, raw, t, f, size, at):
        wide, far = size >= BIG, at >= BIG
        extra = (struct.pack("<QQ", size, size) if wide else b"") + (struct.pack("<Q", at) if far else b"")
        extra = struct.pack("<HH", 1, len(extra)) + extra if extra else b""
        return (struct.pack("<IHHHH", 0x02014b50, 3 << 8 | 45, 45 if extra else 20, 0x800, 0) + self._when(t)
                + struct.pack("<IIIHHHHHII", f.sum() if f else 0, BIG if wide else size, BIG if wide else size, len(raw), len(extra), 0, 0, 0,
                              (0o100644 if f else 0o040755) << 16 | (0 if f else 16), BIG if far else at) + raw + extra)

    @staticmethod
    def _end(count, start, size):
        out = b""
        if count >= 0xffff or start >= BIG or size >= BIG:
            out += struct.pack("<IQHHIIQQQQ", 0x06064b50, 44, 3 << 8 | 45, 45, 0, 0, count, count, size, start)
            out += struct.pack("<IIQI", 0x07064b50, 0, start + size, 1)
        out += struct.pack("<IHHHHIIH", 0x06054b50, 0, 0, min(count, 0xffff), min(count, 0xffff), min(size, BIG), min(start, BIG), 0)
        return len(out), lambda: out

    def read(self, start, n):
        for length, give in self.parts:
            if start >= length:
                start -= length
                continue
            if not n:
                return
            some = min(n, length - start)
            yield from give(start, some)
            start, n = 0, n - some


class Single:
    """a file as it is"""

    def __init__(self, item):
        self.name, self.size, self.read = item.name, item.size, item.files[0].read
        self.etag = secrets.token_hex(8)


# ------------------------------------------------------------------------------------------------------- the page
def size_word(n):
    for word in ("bytes", "KB", "MB", "GB"):
        if n < 1000 or word == "GB":
            return "%d %s" % (n, word) if word == "bytes" else "%.1f %s" % (n, word)
        n /= 1000


class Offer:
    def __init__(self, paths, once=False):
        self.items = [Item(p) for p in paths]
        names = {}
        for i in self.items:                                      # (from a search: two files with one name)
            names[i.name] = names.get(i.name, 0) + 1
            if names[i.name] > 1:
                self._rename(i, names[i.name])
        self.once, self.visited = once, False
        self.way = "/" + base64.b32encode(secrets.token_bytes(10)).decode().lower()
        self.things = [Zip(i.name + ".zip", [i]) if i.dir else Single(i) for i in self.items]
        self.every = Zip("files.zip", self.items) if len(self.items) > 1 else None
        self.lock, self.count, self.seen, self.done = threading.Lock(), 0, set(), threading.Event()
        self.end = 0.0

    @staticmethod
    def _rename(item, n):
        stem, dot, end = item.name.rpartition(".")
        new = "%s (%d)%s%s" % ((stem, n, dot, end) if stem and not item.dir else (item.name, n, "", ""))
        cut = len(item.name)
        for f in item.files:
            f.name = new + f.name[cut:]
        item.folders = [(new + name[cut:], t) for name, t in item.folders]
        item.name = new

    def page(self):
        rows = "".join('<li><a href="%s/%d/%s">%s</a><span>%s</span></li>' % (
            self.way, n, quote(t.name, safe=""), html.escape(t.name), size_word(t.size)) for n, t in enumerate(self.things))
        if self.every:
            rows += '<li class="all"><a href="%s/all/%s">%s</a><span>%s</span></li>' % (self.way, self.every.name, "Everything in one .zip", size_word(self.every.size))
        nonce = secrets.token_urlsafe(16)
        text = PAGE.replace("@NONCE@", nonce).replace("@ROWS@", rows).replace(
            "@ONCE@", " The link stops working when everything was downloaded once." if self.once else "")
        rules = "default-src 'none'; style-src 'nonce-%s'; img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'" % nonce
        return web.Reply(200, text.encode(), "text/html; charset=utf-8", [("Content-Security-Policy", rules)])

    def answer(self, req):
        # (after the last download: for a minute it can still be continued, if its end got lost on the way; nothing begins any more)
        if req.method == "POST" or self.done.is_set() and (time.monotonic() > self.end or not re.match(r"bytes=[1-9]", req.headers.get("range", ""))):
            raise web.Refused(404)
        if req.path in (self.way, self.way + "/"):
            if not self.visited and req.method == "GET":
                self.visited = True
                door.say(event="visit")
            return self.page()
        m = re.match(re.escape(self.way) + r"/([0-9]{1,6}|all)/[^/]*\Z", req.path)
        thing = None if m is None else self.every if m[1] == "all" else self.things[int(m[1])] if int(m[1]) < len(self.things) else None
        if thing is None:
            raise web.Refused(404)
        return self.load(req, m[1], thing)

    def load(self, req, which, thing):
        start, end, status = 0, thing.size, 200
        headers = [("Accept-Ranges", "bytes"), ("ETag", '"%s"' % thing.etag), ("Content-Disposition", "attachment; filename*=UTF-8''" + quote(thing.name, safe="")),
                   ("Content-Security-Policy", "sandbox; default-src 'none'")]
        m = re.match(r"bytes=([0-9]{0,15})-([0-9]{0,15})\Z", req.headers.get("range", ""))
        if m and (m[1] or m[2]) and req.headers.get("if-range", '"%s"' % thing.etag) == '"%s"' % thing.etag:
            a, b = (int(m[1]), int(m[2]) + 1 if m[2] else thing.size) if m[1] else (max(0, thing.size - int(m[2])), thing.size)
            if a >= thing.size or b <= a:
                return web.Reply(416, headers=[("Content-Range", "bytes */%d" % thing.size)])
            start, end, status = a, min(b, thing.size), 206
            headers.append(("Content-Range", "bytes %d-%d/%d" % (start, end - 1, thing.size)))
        kind = "application/octet-stream"                         # (nothing is shown by the browser itself)
        if req.method == "HEAD":
            return web.Reply(status, b"", kind, headers, length=end - start)
        with self.lock:
            self.count += 1
            n = self.count
        door.say(event="load", id=n, name=thing.name, size=thing.size, at=start)
        state = {"at": start, "told": 0.0}

        def sent(k):
            state["at"] += k
            now = time.monotonic()
            if now - state["told"] > 0.3 and state["at"] < end:
                state["told"] = now
                door.say(event="progress", id=n, at=state["at"])

        def pieces():
            try:
                yield from thing.read(start, end - start)
            except (Changed, OSError):
                door.say(event="changed", id=n)
                raise ConnectionError from None

        def after(ok):
            """(a download that broke off and went on counts as one)"""
            whole = ok and state["at"] == end
            door.say(event="broken" if not whole else "loaded" if end == thing.size else "part", id=n)
            if whole and end == thing.size:
                with self.lock:
                    self.seen.add(which)
                self.enough()
        return web.Reply(status, pieces(), kind, headers, length=end - start, sent=sent, after=after)

    def enough(self):
        with self.lock:
            if self.once and not self.done.is_set() and ("all" in self.seen or len(self.seen - {"all"}) == len(self.things)):
                self.end = time.monotonic() + GRACE
                self.done.set()


PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="color-scheme" content="dark"><link rel="icon" href="data:,">
<title>Files for you</title><style nonce="@NONCE@">
body { margin: 0; background: #000; color: #e4e4e4; font: 16px/1.5 ui-monospace, Menlo, Consolas, monospace; }
main { max-width: 44rem; margin: 0 auto; padding: 2.5rem 1.2rem; }
h1 { font-size: 1.3rem; margin: 0 0 1.4rem; }
ul { list-style: none; margin: 0; padding: 0; }
li { display: flex; gap: 1.5rem; justify-content: space-between; padding: .8rem 0; border-top: 1px solid #222; }
li.all { border-top-color: #4a4a4a; }
a { color: #b9a3e3; overflow-wrap: anywhere; }
span { color: #a8a8a8; white-space: nowrap; }
p { color: #808080; font-size: .85rem; margin-top: 2rem; }
</style></head><body><main><h1>Files for you</h1><ul>@ROWS@</ul>
<p>They come straight from the computer of the person who sent you this link, through Tor. It has to stay switched on until you are done; a download that breaks off can be continued.@ONCE@</p></main></body></html>
"""


def main(paths):
    try:
        offer = Offer(paths)
    except ValueError:
        door.say(event="end", why="many")
        return 1
    except OSError:
        door.say(event="end", why="unreadable")
        return 1
    door.say(event="items", items=[{"name": i.name, "size": i.size, "dir": i.dir, "files": len(i.files)} for i in offer.items],
             size=sum(i.size for i in offer.items), left=sum(i.left for i in offer.items))
    try:
        d = door.Door("onion")
    except door.NoDoor as e:
        door.say(event="end", why=str(e))
        return 1
    # (Tor alone can reach the socket. A visitor who only reads slowly may stay: Tor is slow)
    server = web.Server(d.listener, offer.answer, most=48, patience=180, idle=300)
    threading.Thread(target=server.run, daemon=True).start()
    url = "http://%s%s" % (d.about["address"], offer.way)
    door.say(event="ready", url=url)

    def order(what):
        if isinstance(what.get("once"), bool):
            offer.once = what["once"]
            offer.enough()
    told = []

    def tick():
        if offer.done.is_set():
            if not told:
                told.append(True)
                door.say(event="end", why="once")
            if time.monotonic() > offer.end and not server.socks:
                raise EOFError
    try:
        why = d.wait(order, lambda news: door.say(event=news), tick, 0.5)
    except EOFError:
        why = ""
    server.close()
    d.close()
    if not told:
        door.say(event="end", why=why)
    return 0


if __name__ == "__main__":
    os.umask(0o077)
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        pass
