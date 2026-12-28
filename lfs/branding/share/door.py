"""The user's side of share-handler: a listening socket that was made by root, and the news about it."""
import json
import os
import select
import socket
import sys
import threading

SOCK = "/run/privos/share.sock"


class NoDoor(Exception):
    """why not: gateway, no-network, no-tor, firewall, forbidden, failed"""


def say(**what):
    """a line for the window (or for whoever reads along)"""
    with say.lock:
        sys.stdout.write(json.dumps(what, ensure_ascii=False) + "\n")
        sys.stdout.flush()


say.lock = threading.Lock()


class Door:
    def __init__(self, op):
        self.conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.conn.settimeout(40)
        try:
            self.conn.connect(os.environ.get("PRIVOS_SHARE_SOCK", SOCK))
            self.conn.sendall((json.dumps({"op": op}) + "\n").encode())
            data, fds, _, _ = socket.recv_fds(self.conn, 4096, 1)
        except OSError:
            raise NoDoor("failed") from None
        self.rest = data
        first = self._line()
        if not first.get("ok") or len(fds) != 1:
            for f in fds:
                os.close(f)
            raise NoDoor(str(first.get("error", "failed")))
        self.about, self.listener = first, socket.socket(fileno=fds[0])
        self.listener.setblocking(True)

    def _line(self):
        while b"\n" not in self.rest:
            try:
                more = self.conn.recv(4096)
            except OSError:
                more = b""
            if not more:
                return {}
            self.rest += more
        line, self.rest = self.rest.split(b"\n", 1)
        try:
            out = json.loads(line)
        except ValueError:
            return {}
        return out if isinstance(out, dict) else {}

    def wait(self, order, news, tick=None, every=1.0):
        """Until the window closes its end of stdin, or the door is shut. order(dict): a line from the window; news(name): from the helper; tick(): now and
        then. -> "" (the window is gone, or order() said so by returning True), or "gone" """
        self.conn.settimeout(None)
        buf, inp = b"", sys.stdin.fileno()
        while True:
            ready = select.select([self.conn, inp], [], [], every)[0]
            if self.conn in ready:
                try:
                    more = self.conn.recv(4096)
                except OSError:
                    more = b""
                self.rest += more
                while b"\n" in self.rest:
                    event = self._line().get("event")
                    if event == "gone":
                        return "gone"
                    if event:
                        news(event)
                if not more:
                    return "gone"
            if inp in ready:
                more = os.read(inp, 65536)
                if not more:
                    return ""
                buf += more
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    try:
                        what = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(what, dict) and order(what):
                        return ""
            if tick:
                tick()

    def close(self):
        self.conn.close()
