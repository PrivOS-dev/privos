"""A small web server for a friend or a phone (standard library only). It says nothing about itself or this computer, takes only what it knows, and has
a limit for everything: visitors, sizes, and how long somebody may stay silent.

    Server(listener, answer).run()      answer(Request) -> Reply; every visitor has a thread of its own
"""
import re
import socket
import threading
import time

MAX_HEAD = 16384
NAME = re.compile(r"[!#$%&'*+.^_`|~0-9A-Za-z-]{1,64}\Z")
WORDS = {200: "OK", 206: "Partial Content", 400: "Bad Request", 403: "Forbidden", 404: "Not Found", 405: "Method Not Allowed", 409: "Conflict", 410: "Gone",
         413: "Content Too Large", 416: "Range Not Satisfiable", 500: "Internal Server Error", 503: "Service Unavailable", 507: "Insufficient Storage"}


class Refused(Exception):
    """the answer is this number, and the connection is over"""

    def __init__(self, status):
        super().__init__(status)
        self.status = status


class Reply:
    """body: bytes, or something that gives bytes piece by piece (then `length` says how many). sent(n) is called after every piece. after(ok) is called
    once at the end: ok when the other side has taken everything (the connection is closed for that)"""

    def __init__(self, status=200, body=b"", kind="", headers=(), length=None, sent=None, after=None, close=False):
        self.status, self.body, self.kind, self.headers = status, body, kind, list(headers)
        self.length = len(body) if length is None else length
        self.sent, self.after, self.close = sent, after, close or after is not None


class Request:
    def __init__(self, conn, method, path, headers, length):
        self.conn, self.method, self.path, self.headers, self.length = conn, method, path, headers, length
        self.left = length

    def body(self, most):
        """everything that was sent with it"""
        if self.length > most:
            raise Refused(413)
        out = self.conn.take(self.left)
        self.left = 0
        return out


class Conn:
    """one visitor: reading with an end in sight"""

    def __init__(self, sock, patience):
        self.sock, self.patience, self.buf = sock, patience, bytearray()

    def more(self, end):
        """-> False when nobody is there any more"""
        rest = end - time.monotonic()
        if rest <= 0:
            return False
        self.sock.settimeout(rest)
        try:
            got = self.sock.recv(262144)
        except (OSError, ValueError):
            return False
        self.buf += got
        return bool(got)

    def head(self, wait):
        """the lines before the empty line; None when nothing comes any more. (Whoever has begun has to be done with it soon.)"""
        end = time.monotonic() + wait
        begun = False
        while True:
            at = self.buf.find(b"\r\n\r\n")
            if at > MAX_HEAD or at < 0 and len(self.buf) > MAX_HEAD:
                raise Refused(400)
            if at >= 0:
                out = bytes(self.buf[:at])
                del self.buf[:at + 4]
                return out
            if self.buf and not begun:
                begun, end = True, min(end, time.monotonic() + self.patience)
            if not self.more(end):
                return None

    def take(self, n):
        while len(self.buf) < n:
            if not self.more(time.monotonic() + self.patience):
                raise ConnectionError
        out = bytes(self.buf[:n])
        del self.buf[:n]
        return out

    def request(self, wait):
        raw = self.head(wait)
        if raw is None:
            return None
        lines = raw.decode("latin-1").split("\r\n")
        m = re.match(r"(GET|HEAD|POST) (/[!-~]{0,2000}) HTTP/1\.[01]\Z", lines[0])
        if m is None:
            raise Refused(405 if re.match(r"[A-Z]{1,20} /[!-~]* HTTP/1\.[01]\Z", lines[0]) else 400)
        headers = {}
        for line in lines[1:]:
            name, colon, value = line.partition(":")
            name = name.lower()
            if not colon or not NAME.match(name) or "\0" in value or "\n" in value or "\r" in value or name in headers and name in ("content-length", "range", "host"):
                raise Refused(400)
            headers[name] = value.strip(" \t")
        if "transfer-encoding" in headers:
            raise Refused(400)
        size = headers.get("content-length", "0")
        if not re.match(r"[0-9]{1,15}\Z", size) or m[1] != "POST" and int(size):
            raise Refused(400)
        return Request(self, m[1], m[2], headers, int(size))

    def answer(self, reply, keep, bare=False):
        head = ["HTTP/1.1 %d %s" % (reply.status, WORDS[reply.status]), "Content-Length: %d" % reply.length]
        if reply.kind:
            head.append("Content-Type: " + reply.kind)
        head += ["%s: %s" % h for h in reply.headers]
        head += ["Cache-Control: no-store", "Referrer-Policy: no-referrer", "X-Content-Type-Options: nosniff", "Connection: " + ("keep-alive" if keep else "close")]
        self.sock.settimeout(self.patience)
        self.sock.sendall(("\r\n".join(head) + "\r\n\r\n").encode("latin-1"))
        if bare:
            return
        whole = 0
        for piece in (reply.body,) if isinstance(reply.body, (bytes, bytearray)) else reply.body:
            at = memoryview(piece)
            whole += len(at)
            if whole > reply.length:
                raise ConnectionError
            while at:                                          # (piece by piece: whoever still takes something is not cut off)
                n = self.sock.send(at[:65536])
                at = at[n:]
                if reply.sent:
                    reply.sent(n)
        if whole != reply.length:
            raise ConnectionError


class Server:
    def __init__(self, listener, answer, most=16, patience=30, idle=60):
        self.listener, self.do, self.patience, self.idle = listener, answer, patience, idle
        self.room = threading.BoundedSemaphore(most)
        self.lock, self.socks, self.over = threading.Lock(), set(), False

    def run(self):
        while not self.over:
            try:
                sock = self.listener.accept()[0]
            except OSError:
                if self.over:
                    return
                time.sleep(0.2)                                # (too many files are open: it goes on when one is closed)
                continue
            if not self.room.acquire(blocking=False):
                sock.close()
                continue
            with self.lock:
                self.socks.add(sock)
            threading.Thread(target=self._visitor, args=(sock,), daemon=True).start()

    def close(self, now=True):
        """no new visitors; now: the ones who are here have to go, too"""
        self.over = True
        try:
            self.listener.shutdown(socket.SHUT_RDWR)           # (wakes accept)
        except OSError:
            pass
        self.listener.close()
        if now:
            with self.lock:
                for s in self.socks:
                    try:
                        s.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass

    def _visitor(self, sock):
        conn, reply = Conn(sock, self.patience), None
        try:
            while not self.over:
                try:
                    req = conn.request(self.idle)
                    if req is None:
                        break
                    reply = self.do(req)
                except Refused as e:
                    reply, req = Reply(e.status, close=True), None
                keep = req is not None and req.left == 0 and not reply.close and req.headers.get("connection", "").lower() != "close"
                conn.answer(reply, keep, bare=req is not None and req.method == "HEAD")
                if not keep:
                    break
            sock.shutdown(socket.SHUT_WR)
            conn.buf.clear()
            end = time.monotonic() + (600 if reply and reply.after else 5)     # what is still on its way in is taken, or the last answer would not arrive
            while conn.more(end) and len(conn.buf) < 1 << 20:
                pass
            if reply and reply.after:
                done, reply.after = reply.after, None
                done(time.monotonic() < end)
        except (OSError, ConnectionError, ValueError):
            pass
        except Exception as e:                                 # (nothing about the visitor, only what went wrong here)
            print("web: %s" % type(e).__name__, flush=True, file=__import__("sys").stderr)
        finally:
            if reply and reply.after:
                reply.after(False)
            sock.close()
            with self.lock:
                self.socks.discard(sock)
            self.room.release()
