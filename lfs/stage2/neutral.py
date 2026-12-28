#!/usr/bin/python3
"""Last step of `./stage2.sh config` (called by 98-neutral.sh): the image must not say which PC built it.

    python3 -I neutral.py [ROOT] [--check]

ROOT is the tree to clean (default /, the chroot of the build). --check only looks: exit status 1 when something would change.

What a build PC leaves behind (found by scanning the images): its host name in the vim binary ("Compiled by user@host"), in perl's
Config.pm / Config_heavy.pl / CORE/config.h (myuname, myhostname, cf_email, perladmin) and in the HTML manuals of OpenSSL (pod2html
writes `mailto:root@host`), and the release of the kernel it was running (`uname -r`: perl's osvers and myuname).
The build runners now start their chroot in a UTS namespace named `privos` and the perl recipes pass -D myuname / -D osvers, so a new
build is clean from the start. This step cleans what an older build left behind, and fails the build if something is still there.

What is looked for is NOT written down anywhere: it is read at run time, from
  * the environment: BUILD_PC_NAME and BUILD_PC_KERNEL (stage2.sh passes `uname -n` / `uname -r` of the PC that runs it: from inside
    the chroot its real name cannot be seen any more),
  * perl's own record of it (Config_heavy.pl: myhostname, myuname, osvers), which also finds the name of a PC that built it earlier,
  * this namespace (`uname -r`; its host name is `privos`, the neutral one).

Text files are rewritten: perl's uname and osvers lines as a whole (the kernel build date and options in `uname -v` are a fingerprint
too), any other whole-word hit of the host name becomes `privos` and of the kernel release `0`. A binary gets a replacement of EXACTLY
the same length: a name that ends a C string becomes `privos` plus NUL bytes, anything else `privos-privos-...`. A file is changed in
place (owner, mode, links and extended attributes stay) and only when something was found, so a second run changes nothing.
Prints counts and paths, never what it found."""
import glob
import os
import re
import sys

NEUTRAL = 'privos'
SKIP_TOP = {'proc', 'sys', 'dev', 'run', 'tmp', 'sources', 'recipes', '.state', 'tools', 'mnt', 'lost+found'}
MAX_SIZE = 256 << 20
NOT_A_NAME = {'', NEUTRAL, 'localhost', 'localhost.localdomain', '(none)', 'unknown', 'noname', 'linux'}
SHORT = 6                                       # a host name shorter than this is too common a word to be searched for in every file

# perl records `uname -a` and `uname -r`: these lines are rewritten as a whole, in the three files that carry them
PERL_FILES = ('Config.pm', 'Config_heavy.pl', 'config.h')
PERL_RULES = [
    (re.compile(rb"(?m)^(myuname=)'[^'\n]*'"), rb"\1'linux privos'"),
    (re.compile(rb"(?m)^(osvers=)'[^'\n]*'"), rb"\1'0'"),
    (re.compile(rb"(?m)^([ \t]*osvers[ \t]*=>[ \t]*)'[^'\n]*'"), rb"\1'0'"),
    (re.compile(rb'(?m)^(#define OSVERS )"[^"\n]*"'), rb'\1"0"'),
    (re.compile(rb"(?m)^([ \t]*(?:##|\*)[ \t]*Target system[ \t]*:[ \t]*).*$"), rb"\1linux privos"),
]


def fill(n):
    """a visible neutral string of exactly n bytes"""
    t = NEUTRAL + '-'
    return (t * (n // len(t) + 1))[:n].encode()


def whole_word(s):
    return re.compile(rb'(?<![A-Za-z0-9])' + re.escape(s.encode()) + rb'(?![A-Za-z0-9])', re.I)


def usable_host(h):
    h = h.strip().lower()
    return bool(re.fullmatch(r'[a-z0-9][a-z0-9.-]*', h)) and h not in NOT_A_NAME and NEUTRAL not in h


def usable_kernel(k):
    k = k.strip().lower()
    return bool(re.fullmatch(r'[a-z0-9][a-z0-9._+~-]*', k)) and len(k) >= 5 and re.search(r'\d', k) is not None and NEUTRAL not in k


def candidates(root):
    hosts, kernels = set(), set()
    for var, into in (('BUILD_PC_NAME', hosts), ('BUILD_PC_KERNEL', kernels)):
        if os.environ.get(var):
            into.add(os.environ[var])
    for cfg in glob.glob(root.rstrip('/') + '/usr/lib/perl5/*/core_perl/Config_heavy.pl'):
        try:
            text = open(cfg, errors='replace').read()
        except OSError:
            continue
        for rx, into in ((r"^myhostname='([^'\n]*)'", hosts), (r"^osvers='([^'\n]*)'", kernels)):
            m = re.search(rx, text, re.M)
            if m:
                into.add(m.group(1))
        m = re.search(r"^myuname='linux (\S+) (\S+) ", text, re.M)       # (a neutral myuname has no second word: nothing to learn)
        if m:
            hosts.add(m.group(1))
            kernels.add(m.group(2))
    u = os.uname()
    hosts.add(u.nodename)
    kernels.add(u.release)
    return sorted(h.lower() for h in hosts if usable_host(h)), sorted(k.lower() for k in kernels if usable_kernel(k))


class Cleaner:
    def __init__(self, hosts, kernels):
        self.lits = [x.encode() for x in hosts + kernels]
        self.hosts = [(whole_word(h), len(h)) for h in hosts if len(h) >= SHORT]
        self.short = [re.compile(rb'(?<=\0)' + re.escape(h.encode()) + rb'(?=\0)', re.I) for h in hosts if len(h) < SHORT]
        self.kernels = [whole_word(k) for k in kernels]

    def find(self, data):
        """is there something fix() would change?"""
        low = data.lower()
        if not any(x in low for x in self.lits):
            return False
        rxs = [r for r, _ in self.hosts] + self.kernels + (self.short if b'\0' in data else [])
        return any(r.search(data) for r in rxs)

    def fix(self, data, name):
        if b'\0' in data:                                                    # a binary: the same number of bytes, always
            def host(m):
                s = len(m.group(0))
                return NEUTRAL.encode() + b'\0' * (s - len(NEUTRAL)) if s >= len(NEUTRAL) and m.string[m.end():m.end() + 1] == b'\0' else fill(s)
            for rx, _ in self.hosts:
                data = rx.sub(host, data)
            for rx in self.short:
                data = rx.sub(lambda m: NEUTRAL.encode()[:len(m.group(0))], data)
            for rx in self.kernels:
                data = rx.sub(lambda m: fill(len(m.group(0))), data)
            return data
        if os.path.basename(name) in PERL_FILES and '/perl5/' in name:
            for rx, rep in PERL_RULES:
                data = rx.sub(rep, data)
        for rx, _ in self.hosts:
            data = rx.sub(NEUTRAL.encode(), data)
        for rx in self.kernels:
            data = rx.sub(b'0', data)
        return data


def files(root):
    seen = set()
    for d, dirs, names in os.walk(root):
        if os.path.abspath(d) == os.path.abspath(root):
            dirs[:] = [x for x in dirs if x not in SKIP_TOP]
        for f in names:
            p = os.path.join(d, f)
            try:
                st = os.lstat(p)
            except OSError:
                continue
            if not os.path.isfile(p) or os.path.islink(p) or (st.st_dev, st.st_ino) in seen:
                continue
            seen.add((st.st_dev, st.st_ino))
            yield p, st


def write_in_place(p, data, st):
    """the same inode (owner, mode, links, attributes stay), the same modification time; a read-only file is opened for a moment"""
    mode = st.st_mode & 0o7777
    try:
        f = open(p, 'r+b')
    except PermissionError:                           # not root: a file with mode 0444 cannot be opened for writing
        os.chmod(p, mode | 0o200)
        f = open(p, 'r+b')
    try:
        with f:
            f.write(data)
            f.truncate()
    finally:
        os.chmod(p, mode)
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))


def main(argv):
    check = '--check' in argv
    args = [a for a in argv if not a.startswith('--')]
    root = args[0] if args else '/'
    hosts, kernels = candidates(root)
    print('neutral: looking for %d host name(s) and %d kernel release(s) of the build PC in %s%s' % (len(hosts), len(kernels), root, ' (check only)' if check else ''))
    cl = Cleaner(hosts, kernels)
    changed, left, too_big, unreadable = [], [], 0, 0
    for p, st in files(root):
        rel = os.path.relpath(p, root)
        if st.st_size > MAX_SIZE:
            too_big += 1
            continue
        try:
            data = open(p, 'rb').read()
        except OSError:
            unreadable += 1
            continue
        is_perl = os.path.basename(p) in PERL_FILES and '/perl5/' in p and b'\0' not in data
        if not cl.find(data) and not (is_perl and any(rx.search(data) and rx.sub(rep, data) != data for rx, rep in PERL_RULES)):
            continue                                                         # (the perl uname lines go even when their name is not known)
        new = cl.fix(data, p)
        if b'\0' in data:
            assert len(new) == len(data), 'a binary must keep its size: ' + rel
        if new == data:
            left.append(rel)
            continue
        if not check:
            write_in_place(p, new, st)
            if cl.find(new):
                left.append(rel)
        changed.append((rel, b'\0' in data))
    for rel, binary in changed[:12]:
        print('  %s %s' % ('would change' if check else ('binary, same length:' if binary else 'rewritten:'), rel))
    if len(changed) > 12:
        print('  ... and %d more' % (len(changed) - 12))
    if too_big or unreadable:
        print('  not looked at: %d file(s) larger than %d MiB, %d unreadable' % (too_big, MAX_SIZE >> 20, unreadable))
    if any(len(h) < SHORT for h in hosts):
        print('  note: a host name shorter than %d characters is only replaced where it is a string of its own in a binary' % SHORT)
    if check:
        print('neutral: %d file(s) would change' % len(changed))
        return 1 if changed else 0
    if left:
        print('neutral: STILL THERE after the rewrite (%d file(s)); extend neutral.py or fix the recipe that wrote them:' % len(left))
        for rel in left[:20]:
            print('  ' + rel)
        return 1
    print('neutral: ' + ('%d file(s) changed' % len(changed) if changed else 'nothing to do, the tree is neutral'))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
