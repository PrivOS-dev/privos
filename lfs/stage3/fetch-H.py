#!/usr/bin/env python3
"""Group H (Flatpak): download the source files of stage3/H-sources.txt, check each against everything that can vouch for
it, and pin the checksums.

    python3 -I -B stage3/fetch-H.py               the core list (stage3/H-sources.txt)
    python3 -I -B stage3/fetch-H.py --with-fuse   also stage3/H-sources-fuse.txt (libfuse: only if flatpak's build needs it)

The files go to rootfs/sources. They are untrusted data: nothing is unpacked or run on the host. Every tarball is compared with
whatever can vouch for it:
  * the checksum I wrote down from the publisher's release page (PINS below),
  * the publisher's own checksum file (flatpak, json-glib) and PyPI's metadata (pyparsing),
  * the checksum in Arch Linux's PKGBUILD of the same version (a second source; the PKGBUILD texts are only read),
  * a PGP signature (gpgme: against the GnuPG release keys that the host's gnupg ships, no key is downloaded).
A file that one of them contradicts is renamed to *.REJECTED and the run fails. The checksums of the accepted files are pinned in
stage3/H-sources.sha256 (trust on first use, like F-sources.sha256) and stage3/H-sources.verified lists what vouched for what.
NOT checked: the PGP signatures of libseccomp, libxmlb, AppStream and libfuse (that needs the authors' keys, which are not
downloaded); their .asc/.sig files are kept next to the tarballs for a later check of all sources.
"""
import hashlib, json, os, re, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
LFS = os.path.dirname(HERE)
SRC = os.path.join(LFS, 'rootfs', 'sources')
XDIR = os.path.join(SRC, 'H-crosscheck')
PINFILE = os.path.join(HERE, 'H-sources.sha256')
REPORT = os.path.join(HERE, 'H-sources.verified')
DISTSIG = '/usr/share/gnupg/distsigkey.gpg'          # the GnuPG release keys, shipped with gnupg on the host

# SHA-256 written down from the publishers' release pages (2026-12-25). A mismatch alone does not reject a file when an independent
# source (the publisher's checksum file, Arch, PyPI) vouches for the file I actually got: then the note was mistyped.
PINS = {
    'flatpak-1.18.6.tar.xz': ('a822afacfc3a36196dbf7fa567f8d366114779564146903fceef0805b5147a14', 'GitHub release page'),
    'bubblewrap-0.13.1.tar.xz': ('0e85c8702248b8dd64144f594147553650cdd0e4c951690345faace79c217c4d', 'release notes + GitHub release page'),
    'xdg-dbus-proxy-0.1.9.tar.xz': ('5450dda586ec3bb3ca709d311e845487883faa3b09cf562608d7e84f4311dced', 'release notes + GitHub release page'),
    'libostree-2026.8.tar.xz': ('d21add5ffaabfdbacfe267be3d6dfefb739935f07ae8e105ff0d3c1c32c6efb9', 'GitHub release page'),
    'libseccomp-2.6.2.tar.gz': ('6b845d352c6d7887d8d134c43d86850d40f5dcee11ad1675c18197ae4d869d42', 'signed release notes + GitHub release page'),
    'json-glib-1.10.8.tar.xz': ('55c5c141a564245b8f8fbe7698663c87a45a7333c2a2c56f06f811ab73b212dd', 'GNOME .sha256sum'),
    'libxmlb-0.3.30.tar.xz': ('2cb894b873aac5fc9e9b6228d4e795f7236d16e429ed2de8f95179a131be3a68', 'GitHub release page'),
    'libfyaml-0.9.6.tar.gz': ('a59cc3331e2eb903ec36933ad52a45888041cac31e44f553a00511131242c483', 'GitHub release page'),
    'fuse-3.18.3.tar.gz': ('bcd19582c5e30f7fe45dd86a5540e998590aa01903afc7ebcbeea6c8ac5421ee', 'GitHub release page'),
    'pyparsing-3.3.4-py3-none-any.whl': ('908d480b884e4c8418067f47abf4c4a90ac920b2b4e9436d6ca18080337b2dac', 'PyPI file page'),
}
SIZES = {   # bytes, from HTTP HEAD requests of 2026-12-25
    'flatpak-1.18.6.tar.xz': 1366064, 'flatpak-1.18.6.tar.xz.sha256sum': 88, 'bubblewrap-0.13.1.tar.xz': 129472,
    'xdg-dbus-proxy-0.1.9.tar.xz': 48716, 'libostree-2026.8.tar.xz': 2184336, 'libseccomp-2.6.2.tar.gz': 660276,
    'libseccomp-2.6.2.tar.gz.asc': 833, 'json-glib-1.10.8.tar.xz': 1294096, 'json-glib-1.10.8.sha256sum': 178,
    'gpgme-2.3.1.tar.bz2': 1427150, 'gpgme-2.3.1.tar.bz2.sig': 294, 'libxmlb-0.3.30.tar.xz': 117916,
    'libxmlb-0.3.30.tar.xz.asc': 488, 'libfyaml-0.9.6.tar.gz': 1146628, 'AppStream-1.2.3.tar.xz': 3014896,
    'AppStream-1.2.3.tar.xz.asc': 833, 'pyparsing-3.3.4-py3-none-any.whl': 124815, 'fuse-3.18.3.tar.gz': 2579900,
    'fuse-3.18.3.tar.gz.sig': 146,
}
ARCH = {    # tarball -> Arch package whose PKGBUILD (same version) carries a checksum of it
    'flatpak-1.18.6.tar.xz': 'flatpak', 'bubblewrap-0.13.1.tar.xz': 'bubblewrap', 'xdg-dbus-proxy-0.1.9.tar.xz': 'xdg-dbus-proxy',
    'json-glib-1.10.8.tar.xz': 'json-glib', 'libseccomp-2.6.2.tar.gz': 'libseccomp', 'libxmlb-0.3.30.tar.xz': 'libxmlb',
    'libfyaml-0.9.6.tar.gz': 'libfyaml', 'AppStream-1.2.3.tar.xz': 'appstream', 'fuse-3.18.3.tar.gz': 'fuse3',
    'gpgme-2.3.1.tar.bz2': 'gpgme',
}
ARCH_URL = 'https://gitlab.archlinux.org/archlinux/packaging/packages/%s/-/raw/main/PKGBUILD'
PYPI_URL = 'https://pypi.org/pypi/pyparsing/3.3.4/json'
SUMFILES = {'flatpak-1.18.6.tar.xz': 'flatpak-1.18.6.tar.xz.sha256sum', 'json-glib-1.10.8.tar.xz': 'json-glib-1.10.8.sha256sum'}
SIGNED = {'gpgme-2.3.1.tar.bz2': 'gpgme-2.3.1.tar.bz2.sig'}                  # checked against DISTSIG
KEPT_SIGS = {'libseccomp-2.6.2.tar.gz': '.asc', 'libxmlb-0.3.30.tar.xz': '.asc', 'AppStream-1.2.3.tar.xz': '.asc', 'fuse-3.18.3.tar.gz': '.sig'}


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def curl(url, dest):
    part = dest + '.part'
    r = subprocess.run(['curl', '-sSL', '--fail', '--proto', '=https', '--proto-redir', '=https', '--tlsv1.2', '--retry', '3',
                        '--connect-timeout', '20', '--max-time', '900', '-o', part, url], stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        if os.path.exists(part):
            os.unlink(part)
        return False
    os.rename(part, dest)
    return True


def read_list(name):
    out = []
    for line in open(os.path.join(HERE, name), encoding='utf-8'):
        if line.strip() and not line.startswith('#'):
            n, u = line.split()
            out.append((n, u))
    return out


def gpg_check(sig, data):
    """-> (verdict, text): 'match' | 'differs' | 'n/a'"""
    home = tempfile.mkdtemp(prefix='gpgv-')
    os.chmod(home, 0o700)
    try:
        r = subprocess.run(['gpgv', '--homedir', home, '--keyring', DISTSIG, '--status-fd', '1', sig, data],
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        good = re.search(r'\[GNUPG:\] GOODSIG (\w+) (.*)', r.stdout)
        valid = re.search(r'\[GNUPG:\] VALIDSIG (\w+)', r.stdout)
        if r.returncode == 0 and good and valid:
            return 'match', 'good PGP signature of "%s" (key %s), a GnuPG release key' % (good.group(2), valid.group(1))
        nopub = re.search(r'\[GNUPG:\] (?:NO_PUBKEY|ERRSIG) (\w+)', r.stdout)
        if re.search(r'\[GNUPG:\] BADSIG', r.stdout):
            return 'differs', 'BAD PGP signature'
        if nopub and 'NO_PUBKEY' in r.stdout:
            return 'n/a', 'signed by key %s, which is not among the GnuPG release keys of the host: signature NOT checked' % nopub.group(1)
        return 'n/a', 'gpgv could not check it (exit %d): %s' % (r.returncode, (r.stdout + r.stderr).strip()[-200:])
    finally:
        for f in os.listdir(home):
            os.unlink(os.path.join(home, f))
        os.rmdir(home)


def main():
    with_fuse = '--with-fuse' in sys.argv[1:]
    entries = read_list('H-sources.txt') + (read_list('H-sources-fuse.txt') if with_fuse else [])
    os.makedirs(SRC, exist_ok=True)
    os.makedirs(XDIR, exist_ok=True)
    failed = []
    for name, url in entries:
        dest = os.path.join(SRC, name)
        if os.path.exists(dest) and os.path.getsize(dest) > 0:
            print('ok    %s' % name)
        elif curl(url, dest):
            print('new   %s  %d bytes' % (name, os.path.getsize(dest)))
        else:
            print('MISSING %s %s' % (name, url), file=sys.stderr)
            failed.append(name)
            continue
        if name in SIZES and os.path.getsize(dest) != SIZES[name]:
            print('WRONG SIZE %s: %d bytes, the server said %d' % (name, os.path.getsize(dest), SIZES[name]), file=sys.stderr)
            os.rename(dest, dest + '.REJECTED')
            failed.append(name)
    if failed:
        print('FAILED: %s' % ', '.join(failed), file=sys.stderr)
        return 1

    # the second sources: Arch's PKGBUILD texts and PyPI's metadata (small text files, only read)
    for tarball, pkg in ARCH.items():
        if tarball not in dict(entries):
            continue
        dest = os.path.join(XDIR, pkg + '.PKGBUILD')
        if not (os.path.exists(dest) and os.path.getsize(dest) > 0):
            if not curl(ARCH_URL % pkg, dest):
                print('note: no PKGBUILD of %s (no cross-check from Arch)' % pkg)
    pypi = os.path.join(XDIR, 'pyparsing-3.3.4.pypi.json')
    if not (os.path.exists(pypi) and os.path.getsize(pypi) > 0):
        curl(PYPI_URL, pypi)

    report, rejected = [], []
    for name, _ in entries:
        if name not in PINS and name not in SIGNED and name not in ARCH:
            continue
        path = os.path.join(SRC, name)
        have = sha256(path)
        votes = []          # (source, verdict, text); verdict match | differs | n/a
        if name in PINS:
            votes.append(('release page', 'match' if PINS[name][0] == have else 'differs', PINS[name][1]))
        if name in SUMFILES:
            text = open(os.path.join(SRC, SUMFILES[name]), errors='replace').read()
            want = [m.group(1) for m in re.finditer(r'^([0-9a-f]{64})\s+\*?' + re.escape(name) + r'\s*$', text, re.M)]
            votes.append(('publisher checksum file', 'n/a' if not want else ('match' if have in want else 'differs'), SUMFILES[name]))
        if name in ARCH:
            pk = os.path.join(XDIR, ARCH[name] + '.PKGBUILD')
            if os.path.exists(pk):
                text = open(pk, errors='replace').read()
                ver = re.search(r'^pkgver=(\S+)', text, re.M)
                want_ver = re.search(r'-(\d[\w.]*)\.(?:tar|whl)', name)
                same = ver and want_ver and ver.group(1).strip('"\'') == want_ver.group(1)
                sums = re.findall(r'\b[0-9a-f]{64}\b', text)
                source = re.search(r'^source=\((.*?)\)', text, re.M | re.S)
                from_git = bool(source and 'git+' in source.group(1))
                if have in sums:
                    votes.append(('Arch PKGBUILD', 'match', 'Arch packs the same version and lists this checksum'))
                elif from_git:
                    votes.append(('Arch PKGBUILD', 'n/a', 'Arch builds from a git tag, its checksum is of a git checkout, not comparable'))
                elif same and sums and source and '.tar.' in source.group(1):
                    votes.append(('Arch PKGBUILD', 'differs', 'same version and same kind of tarball, but its sha256sums are different'))
                else:
                    votes.append(('Arch PKGBUILD', 'n/a', 'version %s there, no comparable sha256' % (ver.group(1) if ver else '?')))
        if name.endswith('.whl') and os.path.exists(pypi):
            try:
                meta = json.load(open(pypi))
                want = [u['digests']['sha256'] for u in meta.get('urls', []) if u.get('filename') == name]
                votes.append(('PyPI metadata', 'n/a' if not want else ('match' if have in want else 'differs'), 'pypi.org/pypi/pyparsing/3.3.4/json'))
            except (ValueError, KeyError):
                votes.append(('PyPI metadata', 'n/a', 'unreadable'))
        if name in SIGNED:
            verdict, text = gpg_check(os.path.join(SRC, SIGNED[name]), path)
            votes.append(('PGP', verdict, text))
        independent = [v for v in votes if v[0] != 'release page']
        bad = [v for v in votes if v[1] == 'differs']
        # a mistyped note is forgiven only when an independent source vouches for the file I got
        if bad and all(v[0] == 'release page' for v in bad) and any(v[1] == 'match' for v in independent):
            votes = [(s, 'n/a' if s == 'release page' else v, ('MY NOTE WAS WRONG (the file matches the other source): ' + t) if s == 'release page' else t)
                     for s, v, t in votes]
            bad = []
        status = 'REJECTED' if bad else ('ok' if any(v[1] == 'match' for v in votes) else 'TOFU')
        if bad:
            rejected.append(name)
            os.rename(path, path + '.REJECTED')
        print('%-9s %-34s %s' % (status, name, have[:16]))
        for s, v, t in votes:
            print('            %-8s %-24s %s' % (v, s, t))
        report.append((name, have, status, votes))
    if rejected:
        print('REJECTED (renamed to *.REJECTED): %s' % ', '.join(rejected), file=sys.stderr)
        return 1

    # pin: trust on first use; later runs must find the same bytes
    pins = {}
    if os.path.exists(PINFILE):
        for line in open(PINFILE):
            if line.strip():
                h, n = line.split(None, 1)
                pins[n.strip()] = h
    wrong = []
    for name, _ in entries:
        h = sha256(os.path.join(SRC, name))
        if name in pins and pins[name] != h:
            wrong.append(name)
        pins.setdefault(name, h)
    if wrong:
        print('DIFFERENT FROM THE PINNED CHECKSUM: %s' % ', '.join(wrong), file=sys.stderr)
        return 1
    with open(PINFILE, 'w') as f:
        for n in sorted(pins):
            f.write('%s  %s\n' % (pins[n], n))
    with open(REPORT, 'w') as f:
        f.write('# What vouched for the source files of group H (written by fetch-H.py; "TOFU" = nothing else vouched for it)\n')
        for name, have, status, votes in report:
            f.write('%s  %s  %s\n' % (have, name, status))
            for s, v, t in votes:
                f.write('    %-8s %s: %s\n' % (v, s, t))
        f.write('# Signature files kept but NOT checked: %s\n' % ', '.join(n + e for n, e in KEPT_SIGS.items() if os.path.exists(os.path.join(SRC, n + e))))
    print('pinned %d checksums in %s' % (len(pins), os.path.relpath(PINFILE, LFS)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
