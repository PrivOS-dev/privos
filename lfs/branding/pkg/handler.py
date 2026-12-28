#!/usr/bin/python3 -I
"""privos-pkg helper (runs as root, one copy per connection; see privos_pkg/server.py for the protocol).

systemd starts it from the socket /run/privos/pkg.sock (group "pkgctl", the desktop user), fd 0 is the connection. It installs and removes
packages for the desktop user AFTER the caller has shown that they know root's password; there is no sudo, no polkit and no setuid
program involved. It never runs a package's code: it only copies verified files."""
import os
import pwd
import socket
import sys

sys.path.insert(0, '/usr/lib/privos/pkg')
from privos_pkg import auth, server, store      # noqa: E402


def main():
    os.umask(0o022)
    try:
        desktop = pwd.getpwnam('user').pw_uid
    except KeyError:
        desktop = None

    def allowed(uid):
        return uid == 0 or (desktop is not None and uid == desktop)       # the group of the socket is the first lock, this the second

    def log(text):
        print('privos-pkg helper: ' + text, file=sys.stderr, flush=True)

    conn = socket.socket(fileno=os.dup(0))
    server.serve(conn, store.Env(''), auth.RootAuth(), allowed=allowed, log=log)


if __name__ == '__main__':
    main()
