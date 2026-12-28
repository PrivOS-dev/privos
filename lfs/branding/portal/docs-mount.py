#!/usr/bin/python3 -I
"""The root side of handing single files to apps (one connection of /run/privos/docs.sock, made by systemd).

An app from Flathub sees its own folders and nothing else. When you choose a file for it, a program of the desktop (xdg-document-portal) shows it that one file in a
small file system of its own, /run/user/UID/doc. Only root may mount a file system. Elsewhere everybody has a program for that which runs as root
(fusermount3, setuid); here there is none, and this helper mounts one place only: that one, for the user who asks. What is in it is made by
the user's own program, so nothing in it can be a device or run with other rights (nodev, nosuid).

    "mount"     -> "ok" and the open /dev/fuse, or "no" and why
    "umount"    -> "ok", or "no" and why"""
import ctypes, os, socket, stat, struct, sys

NOSUID, NODEV = 2, 4
DETACH, NOFOLLOW = 2, 8
KIND = 'fuse.portal'
RUN = '/run/user'


class No(Exception):
    pass


def libc(name, *args):
    f = getattr(ctypes.CDLL(None, use_errno=True), name)
    if f(*args) != 0:
        raise No(os.strerror(ctypes.get_errno()))


def there(path):
    """what is mounted at exactly this place -> [kind of file system, ...]"""
    out = []
    with open('/proc/self/mountinfo') as f:
        for line in f:
            left, _, right = line.partition(' - ')
            if left.split(' ')[4] == path:
                out.append(right.split(' ')[0])
    return out


def mount(uid, gid):
    """-> the open /dev/fuse of the new file system"""
    if there('%s/%d/doc' % (RUN, uid)):
        raise No('it is there already')
    # step by step and never through a link: the folder belongs to the user, who could swap it
    run = os.open('%s/%d' % (RUN, uid), os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW)
    doc = os.open('doc', os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=run)
    for fd in run, doc:
        st = os.fstat(fd)
        if st.st_uid != uid or not stat.S_ISDIR(st.st_mode):
            raise No('that folder belongs to somebody else')
    fuse = os.open('/dev/fuse', os.O_RDWR)
    libc('mount', b'portal', b'/proc/self/fd/%d' % doc, KIND.encode(), ctypes.c_ulong(NOSUID | NODEV), b'fd=%d,rootmode=40000,user_id=%d,group_id=%d' % (fuse, uid, gid))
    return fuse


def umount(uid):
    path = '%s/%d/doc' % (RUN, uid)
    if there(path)[-1:] != [KIND]:
        raise No('nothing is mounted there')
    libc('umount2', path.encode(), DETACH | NOFOLLOW)


def main():
    s = socket.socket(fileno=0)
    s.settimeout(5)
    _, uid, gid = struct.unpack('3i', s.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    try:
        word = s.recv(16).strip()
        fds = []
        if word == b'mount':
            fds = [mount(uid, gid)]
        elif word == b'umount':
            umount(uid)
        else:
            raise No('what?')
        socket.send_fds(s, [b'ok'], fds)
    except (No, OSError) as e:
        print('privos-docs: user %d: %s' % (uid, e), file=sys.stderr)
        try:
            s.sendall(b'no ' + str(e).encode()[:200])
        except OSError:
            pass


if __name__ == '__main__':
    main()
