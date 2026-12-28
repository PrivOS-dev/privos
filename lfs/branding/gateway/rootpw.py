"""Root's password as the answer to a question of the desktop, with a brake. For the root handlers (gateway-handler, vpn-handler, privos-update)."""
import ctypes, fcntl, hmac, os, time

STATE = '/run/privos/gateway-auth'                    # in /run, and one for all: every handler process shares the count of wrong guesses
MAX_FAILS, LOCK_SECONDS, FAIL_DELAY = 5, 60, 2.0


class Wrong(Exception):
    """'bad-password' | 'no-root-password' | 'locked'"""


def root_hash():
    try:
        with open('/etc/shadow') as f:
            for line in f:
                p = line.rstrip('\n').split(':')
                if p[0] == 'root':
                    return p[1]
    except OSError:
        pass
    return ''


def crypt_matches(pw, h):
    lib = None
    for name in ('libcrypt.so.2', 'libcrypt.so.1', 'libcrypt.so'):
        try:
            lib = ctypes.CDLL(name)
            break
        except OSError:
            continue
    if lib is None:
        return False
    lib.crypt.restype, lib.crypt.argtypes = ctypes.c_char_p, [ctypes.c_char_p, ctypes.c_char_p]
    r = lib.crypt(pw.encode(), h.encode())
    return r is not None and hmac.compare_digest(r, h.encode())


def check(pw):
    """raises Wrong. A wrong guess costs 2 seconds, five in a row lock the question for a minute."""
    if not isinstance(pw, str) or not pw or len(pw) > 256 or '\x00' in pw:
        raise Wrong('bad-password')
    h = root_hash()
    if not h or h[0] in '!*':
        raise Wrong('no-root-password')
    fd = os.open(STATE, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        raw = os.read(fd, 100).decode(errors='replace').split()
        fails, until = (int(raw[0]), float(raw[1])) if len(raw) == 2 else (0, 0.0)
        now = time.clock_gettime(time.CLOCK_BOOTTIME)      # (not the clock on the wall: that one is set back and forth)
        if now < until:
            raise Wrong('locked')
        ok = crypt_matches(pw, h)
        if ok:
            fails, until = 0, 0.0
        else:
            fails += 1
            if fails >= MAX_FAILS:
                fails, until = 0, now + LOCK_SECONDS
        os.lseek(fd, 0, os.SEEK_SET)
        os.ftruncate(fd, 0)
        os.write(fd, ('%d %f\n' % (fails, until)).encode())
        if not ok:
            time.sleep(FAIL_DELAY)
            raise Wrong('bad-password')
    finally:
        os.close(fd)
