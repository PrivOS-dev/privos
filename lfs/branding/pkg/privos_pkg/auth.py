"""Installing software means code that will run later, so the desktop user has to prove that he is the owner: root's password, asked
again for every session of privos-pkg (never remembered). The brake is the one of the Gateway panel's Direct switch: a wrong guess costs
2 seconds, five wrong guesses in a row lock the question for a minute. The state lives in /run (gone at reboot) and is shared by every
helper process, because a lock on the state file is held while a guess is checked."""
import ctypes
import fcntl
import hmac
import os
import time

from .errors import PkgError

MAX_FAILS, LOCK_SECONDS, FAIL_DELAY = 5, 60, 2.0


def root_hash(shadow='/etc/shadow'):
    try:
        with open(shadow) as f:
            for line in f:
                p = line.rstrip('\n').split(':')
                if p[0] == 'root':
                    return p[1]
    except OSError:
        pass
    return ''


def crypt_matches(password, h):
    """does the password give this hash (yescrypt, sha512, ... whatever libcrypt knows)? False when libcrypt is not there."""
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
    r = lib.crypt(password.encode('utf-8'), h.encode('utf-8'))
    return r is not None and hmac.compare_digest(r, h.encode('utf-8'))


class RootAuth:
    def __init__(self, state='/run/privos/pkg-auth', shadow='/etc/shadow', crypt_fn=None, max_fails=MAX_FAILS, lock_seconds=LOCK_SECONDS,
                 delay=FAIL_DELAY, clock=time.time, sleep=time.sleep):
        self.state, self.shadow = state, shadow
        self.crypt_fn = crypt_fn or crypt_matches
        self.max_fails, self.lock_seconds, self.delay = max_fails, lock_seconds, delay
        self.clock, self.sleep = clock, sleep

    def check(self, password):
        """returns when the password is root's; raises PkgError bad-password / locked / no-root-password"""
        if not isinstance(password, str) or not password or len(password) > 256 or '\x00' in password:
            raise PkgError('bad-password')
        h = root_hash(self.shadow)
        if not h or h[0] in '!*':
            raise PkgError('no-root-password')
        os.makedirs(os.path.dirname(self.state), mode=0o755, exist_ok=True)
        fd = os.open(self.state, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)                      # the next guess of any process waits until this one is done
            raw = os.read(fd, 100).decode(errors='replace').split()
            try:
                fails, until = (int(raw[0]), float(raw[1])) if len(raw) == 2 else (0, 0.0)
            except ValueError:
                fails, until = 0, 0.0
            if self.clock() < until:
                raise PkgError('locked')
            ok = self.crypt_fn(password, h)
            if ok:
                fails, until = 0, 0.0
            else:
                fails += 1
                if fails >= self.max_fails:
                    fails, until = 0, self.clock() + self.lock_seconds
            os.lseek(fd, 0, os.SEEK_SET)
            os.ftruncate(fd, 0)
            os.write(fd, ('%d %f\n' % (fails, until)).encode())
            if not ok:
                self.sleep(self.delay)
                raise PkgError('bad-password')
        finally:
            os.close(fd)
