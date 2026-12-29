#!/usr/bin/env python3
"""Release helper: what may be published, a check that nothing private is in it, and the files of a release.

    python3 -I tools/release.py check                    scrub the source tree that would be published (exit status 1: findings)
    python3 -I tools/release.py export DIR               copy that tree into the NEW folder DIR (refuses an existing one), then scrub the copy
    python3 -I tools/release.py key SOURCE               once: makes the key that signs updates (you choose its passphrase; it goes to
                                                         ~/.config/privos-release/release.key, never into the tree) and writes what every
                                                         image needs to accept them: branding/update/release.pem and update.conf.
                                                         SOURCE: https://github.com/OWNER/REPO/releases
    python3 -I tools/release.py dist IMAGE VERSION [--level N] [--no-sources] [--notes FILE] [--sign-later]
                                                         ../dist/: the image as privos-VERSION-x86_64.img.zst, SHA256SUMS, the build tree
                                                         as privos-VERSION-build-tree.tar.zst and a copy of the source archives (sources/);
                                                         refuses when `check` or `image` (below) has findings. With IMAGE's update file
                                                         next to it (UPDATE=... of mkimage.sh) and a key: privos-VERSION-x86_64.update,
                                                         UPDATE (what it is, with the lines of --notes) and UPDATE.sig (asks for the passphrase;
                                                         --sign-later: `sign` does that, for somebody who does not want to wait for all of this).
                                                         With IMAGE's ISO next to it (mkiso.sh): privos-VERSION-x86_64.iso
    python3 -I tools/release.py sign                     signs the UPDATE in ../dist/ (asks for the passphrase)
    python3 -I tools/release.py iso ISO VERSION          puts an ISO into the release that lies in ../dist/ already: when PrivOS on it is, file by file, the one
                                                         of the update file there, and nothing private is in the rest (dist does the same)
    python3 -I tools/release.py image IMAGE [--no-deep]  read-only scan of a disk image for the same private words and for the kernel
                                                         release of this PC (exit status 1: hits; labels and places are printed, never
                                                         the words). See "Scanning an image" below.

The published source tree is an ALLOWLIST (TOP and LFS below): logs, test pictures, images, the LFS book (its licence forbids
commercial use), build trees and caches are never in it. `check` looks for what must not be published:

  * the account name, home folder, host name and git identity of whoever runs it, and every line of the file
    ~/.config/privos-release/private.txt (your own list of private words: a name, an address, hardware you do not want to show; one
    per line, # starts a comment). Nothing of this is kept in the repository.
  * any other /home/NAME/ path, e-mail addresses, private keys.
  * a fill-in marker (FILL-IN between two pairs of at-signs) that is still there: something only the maintainer can write (a
    contact address, for example).
  * files that are suspiciously large.
  * a .gitignore that does not agree with the allowlist: a git repository made in the project folder has to take exactly this tree
    (git add -A), nothing more, nothing less.

Scanning an image (`image`): every byte of the file is searched, case-insensitively: the partitions, the gaps, the free space. A word
shorter than 8 characters has to stand between bytes that are no letters or digits (the account name must not be found in "sNAME").
Compressed data cannot be seen that way, so, unless --no-deep, the root filesystem is unpacked into a scratch folder next to the image
(debugfs, nothing is mounted, the image is never written) and the kernel image's payload, the initramfs and every .zst .gz .xz .bz2
.zip .whl file is decompressed and searched too. What is NOT looked into is listed in the output (data inside PNG/JPEG/fonts, formats
without a decoder here, nested archives beyond one level). The words are read at run time and never printed: a hit is shown as its label,
its byte offset, the partition and the file it sits in, and a few bytes around it with every private word replaced by <W>.
A very few words of upstream programs are ordinary words that are also an account name (a CSS class and an emoji keyword in the browser's
own omni.ja): KNOWN_UPSTREAM names the one file and the exact bytes around each. Such a hit is listed as a "known upstream word" with its
number and not counted; the same word anywhere else, also elsewhere in that file, still is.

Nothing is uploaded here, and SHA256SUMS is not signed here (gpg --detach-sign --armor SHA256SUMS): both are yours to do; the steps for
GitHub are in site/README.md."""
import bz2
import getpass
import gzip
import hashlib
import lzma
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
LFS_DIR = os.path.dirname(HERE)
PROJ = os.path.dirname(LFS_DIR)

TOP = ['README.md', 'README.de.md', 'LICENSE', 'docs', 'assets', 'site', '.github', '.gitignore']
LFS = ['all.sh', 'build.sh', 'config.env', 'fetch.sh', 'grub-image.sh', 'mkimage.sh', 'mkiso.sh', 'run-recipe.sh', 'run-vm.sh', 'stage2.sh', 'stage3.sh',
       'recipes', 'stage2', 'stage3', 'branding', 'iso', 'tools']
SKIP_DIRS = {'__pycache__', '.git', '.mypy_cache'}
SKIP_PATHS = {'site/public'}                  # what site/build.py makes; it is built from the files that are published, not published itself
SKIP_SUFFIX = ('.pyc', '.log', '.img', '.iso', '.part', '.swp', '~', '.orig', '.rej')
BIG = 3 * 1024 * 1024            # a file this large in the source tree is a mistake until it is listed in BIG_OK
BIG_OK = {'assets/logo/privos-original.png'}
MAIL_OK = re.compile(r'@(example\.(com|org|net)|users\.noreply\.github\.com|noreply\.)|^noreply@|\.invalid$', re.I)
MAIL_KNOWN = {'roryo@roryo.dynup.net'}      # in the header of an upstream (LFS book) script
TLDS = set('com org net edu gov de io me info eu uk us ru cn fr nl se no fi pl cz es it ch at dev app xyz co tv ai ca jp br in au'.split())
PATH_OK = ('/home/user', '/home/guest', '/home/NAME', '/home/you', '/home/someone', '/home/alice')


def tree_files():
    """[(relative path, absolute path)] of everything that may be published, sorted"""
    out = []
    for name in TOP:
        p = os.path.join(PROJ, name)
        if os.path.isfile(p):
            out.append((name, p))
        elif os.path.isdir(p):
            out += walk(p, name)
    for name in LFS:
        p = os.path.join(LFS_DIR, name)
        rel = 'lfs/' + name
        if os.path.isfile(p):
            out.append((rel, p))
        elif os.path.isdir(p):
            out += walk(p, rel)
    return sorted(out)


def walk(root, rel):
    out = []
    for d, dirs, files in os.walk(root):
        dirs[:] = sorted(x for x in dirs if x not in SKIP_DIRS and (rel + '/' + os.path.relpath(os.path.join(d, x), root)).replace('/./', '/') not in SKIP_PATHS)
        for f in sorted(files):
            if f.endswith(SKIP_SUFFIX):
                continue
            a = os.path.join(d, f)
            if os.path.islink(a) and not os.path.exists(a):
                continue
            out.append((rel + '/' + os.path.relpath(a, root), a))
    return out


def private_words():
    """[(label, word)] - whatever identifies the person who runs this; only in memory, never written anywhere"""
    words = []
    try:
        words.append(('the account name', getpass.getuser()))
    except Exception:
        pass
    words.append(('the home folder', os.path.expanduser('~')))
    words.append(('the host name', socket.gethostname()))
    for key in ('user.name', 'user.email'):
        try:
            v = subprocess.run(['git', 'config', '--global', key], capture_output=True, text=True, timeout=10).stdout.strip()
        except Exception:
            v = ''
        if v:
            words.append(('git ' + key, v))
            if key == 'user.email' and '@' in v:
                words.append(('the first part of the git e-mail address', v.split('@')[0]))
    f = os.path.expanduser('~/.config/privos-release/private.txt')
    if os.path.isfile(f):
        for n, line in enumerate(open(f, encoding='utf-8', errors='replace'), 1):
            line = line.strip()
            if line and not line.startswith('#'):
                words.append(('line %d of private.txt' % n, line))
    seen, out = set(), []
    for label, w in words:
        if len(w) >= 4 and w.lower() not in seen and w not in ('localhost', 'localhost.localdomain', '/root'):
            seen.add(w.lower())
            out.append((label, w))
    return out


def scrub(files, words):
    """-> list of findings (text)"""
    findings = []
    low = [(label, w, w.lower().encode()) for label, w in words]
    mail = re.compile(rb'[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+')
    home = re.compile(rb'/(?:home|Users)/([A-Za-z0-9_.-]+)')
    key = re.compile(rb'-----BEGIN [A-Z ]*PRIVATE KEY-----')
    fill = re.compile(rb'@@' + rb'FILL-IN[^@\n]*@@')            # a place that only the maintainer can fill in (the contact in docs/SECURITY.md)
    for rel, path in files:
        try:
            size = os.path.getsize(path)
            data = open(path, 'rb').read()
        except OSError as e:
            findings.append('%s: cannot be read (%s)' % (rel, e))
            continue
        if size > BIG and rel not in BIG_OK:
            findings.append('%s: %.1f MB is large for a source file (list it in BIG_OK if it belongs)' % (rel, size / 1048576))
        ldata = data.lower()
        for label, w, lw in low:
            n = ldata.count(lw)
            if n:
                where = ''
                if b'\0' not in data[:4096]:
                    for i, line in enumerate(ldata.split(b'\n'), 1):
                        if lw in line:
                            where = ' (first at line %d)' % i
                            break
                findings.append('%s: contains %s, %d time%s%s' % (rel, label, n, '' if n == 1 else 's', where))
        if b'\0' in data[:4096]:
            continue                                         # binary: the words above are all that is looked for
        for m in key.finditer(data):
            findings.append('%s: a private key' % rel)
            break
        for m in fill.finditer(data):
            findings.append('%s:%d: still to be filled in by the maintainer: %s' % (rel, data.count(b'\n', 0, m.start()) + 1, m.group(0)[2:70].decode('latin-1')))
        for m in home.finditer(data):
            p = '/home/' + m.group(1).decode('latin-1') if m.group(0).startswith(b'/home') else m.group(0).decode('latin-1')
            if not p.startswith(PATH_OK) and not any(p == ok or p.startswith(ok + '/') for ok in PATH_OK):
                line = data.count(b'\n', 0, m.start()) + 1
                findings.append('%s:%d: the path %s' % (rel, line, p))
        for m in mail.finditer(data):
            a = m.group(0).decode('latin-1')
            if a.rsplit('.', 1)[-1].lower() in TLDS and not MAIL_OK.search(a) and a not in MAIL_KNOWN:
                line = data.count(b'\n', 0, m.start()) + 1
                findings.append('%s:%d: an e-mail address (%s)' % (rel, line, a))
    return findings


def git_findings(files):
    """what `git add -A` would take from the project folder must be exactly the allowlist (so that a repository made in the project
    folder publishes nothing else, and a clone has everything). Uses a throw-away git folder: the project is not touched."""
    if not shutil.which('git'):
        return []
    with tempfile.TemporaryDirectory(prefix='privos-release-git-') as g:
        env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
        try:
            subprocess.run(['git', 'init', '-q', '--bare', g], check=True, capture_output=True, env=env)
            p = subprocess.run(['git', '--git-dir', g, '--work-tree', PROJ, 'ls-files', '--others', '--exclude-standard', '-z'],
                               check=True, capture_output=True, env=env, cwd=PROJ)        # the paths are relative to where it runs
        except (OSError, subprocess.CalledProcessError) as e:
            return ['git could not be asked what .gitignore leaves in (%s)' % e]
    taken = set(x.decode('utf-8', 'surrogateescape') for x in p.stdout.split(b'\0') if x)
    listed = set(rel for rel, _ in files)
    out = ['.gitignore: git add -A would also take %s, which is not in the allowlist of tools/release.py' % f for f in sorted(taken - listed)]
    out += ['.gitignore: %s is in the allowlist, but .gitignore leaves it out' % f for f in sorted(listed - taken)]
    return out


def cmd_check(files=None, label='the source tree'):
    whole = files is None
    files = files if files is not None else tree_files()
    words = private_words()
    print('%s: %d files, looking for %d private words and the usual leaks' % (label, len(files), len(words)))
    for f in sorted(set(x for x, _ in files if x.startswith('lfs/') and '/__pycache__/' in x)):
        print('  a cache is in the list: ' + f)
    findings = scrub(files, words)
    if whole:
        findings += git_findings(files)
    for f in findings:
        print('  ' + f)
    print('%d finding%s' % (len(findings), '' if len(findings) == 1 else 's'))
    return 1 if findings else 0


def cmd_export(dest):
    dest = os.path.abspath(dest)
    if os.path.exists(dest):
        print('release: %s exists already; an export goes into a NEW folder' % dest, file=sys.stderr)
        return 2
    files = tree_files()
    for rel, path in files:
        t = os.path.join(dest, rel)
        os.makedirs(os.path.dirname(t), exist_ok=True)
        shutil.copy2(path, t)
    print('exported %d files to %s' % (len(files), dest))
    return cmd_check([(rel, os.path.join(dest, rel)) for rel, _ in files], 'the copy')


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


RELEASE_KEY = os.path.expanduser('~/.config/privos-release/release.key')
PUBLIC_KEY, UPDATE_CONF = (os.path.join(LFS_DIR, 'branding', 'update', n) for n in ('release.pem', 'update.conf'))


def cmd_key(source, key=RELEASE_KEY, extra=('-aes-256-cbc',)):
    """extra: for the tests, which cannot type a passphrase"""
    source = source.rstrip('/')
    if not re.fullmatch(r'https://[A-Za-z0-9.-]+(:[0-9]+)?(/[A-Za-z0-9._~-]+)*', source):
        print('release: SOURCE is an address like https://github.com/OWNER/REPO/releases', file=sys.stderr)
        return 2
    if os.path.exists(key):
        print('release: %s exists already. A new key would lock out every PrivOS that knows the old one; only the files in the tree are written again.' % key)
    else:
        os.makedirs(os.path.dirname(key), mode=0o700, exist_ok=True)
        old = os.umask(0o077)
        try:
            if subprocess.run(['openssl', 'genpkey', '-algorithm', 'ED25519', *extra, '-out', key + '.new']).returncode:      # (two passphrases that differ, for example)
                return 1
            os.rename(key + '.new', key)
        finally:
            os.umask(old)
    r = subprocess.run(['openssl', 'pkey', '-in', key, '-pubout'], stdout=subprocess.PIPE, text=True)
    if r.returncode or 'BEGIN PUBLIC KEY' not in r.stdout:
        return 1
    with open(PUBLIC_KEY, 'w') as f:
        f.write(r.stdout)
    with open(UPDATE_CONF, 'w') as f:
        f.write('# where `privos-update check` asks (written by tools/release.py key; /etc/privos/update.conf goes before it)\nSOURCE=%s\n' % source)
    print('\nThe key:       %s\n               Keep a copy of this file and its passphrase somewhere else: without them no PrivOS that knows this key takes an update from you.\n'
          'In the tree:   %s\n               %s\nThey go into the next image. An image from before that has no key and cannot check for updates.' % (key, PUBLIC_KEY, UPDATE_CONF))
    return 0


def tool():
    """privos-update as a module: what it accepts is what is written here"""
    import importlib.machinery
    import importlib.util
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_loader('privos_update', importlib.machinery.SourceFileLoader('privos_update', os.path.join(LFS_DIR, 'branding', 'update', 'privos-update')))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def write_update(update, version, notes, out, name, key=RELEASE_KEY, public=PUBLIC_KEY, sign=True):
    """UPDATE and UPDATE.sig in the folder `out`, for the update file that lies there under `name` already -> an error or ''"""
    t = tool()
    build = subprocess.run(['unsquashfs', '-cat', update, 'usr/share/privos/build-epoch'], capture_output=True, text=True).stdout.strip()
    lines = ['PrivOS update 1', 'version ' + version, 'build ' + build, 'file ' + name, 'size %d' % os.path.getsize(update), 'sha256 ' + sha256(update), 'tag v' + version]
    text = '\n'.join(lines + ['note ' + n for n in notes]) + '\n'
    try:
        if len(t.described(text)['notes']) != len(notes):
            return 'the notes may have 40 lines of at most 300 characters'
    except t.Stop as e:
        return str(e)
    with open(os.path.join(out, 'UPDATE'), 'w', encoding='utf-8') as f:
        f.write(text)
    return sign_update(out, key, public) if sign else ''


def sign_update(out, key=RELEASE_KEY, public=PUBLIC_KEY):
    """UPDATE.sig for the UPDATE in the folder `out` -> an error or ''"""
    t, path = tool(), os.path.join(out, 'UPDATE')
    print('signing UPDATE (the passphrase of the release key) ...', flush=True)
    if subprocess.run(['openssl', 'pkeyutl', '-sign', '-rawin', '-inkey', key, '-in', path, '-out', path + '.sig']).returncode:
        return 'UPDATE could not be signed'
    try:
        t.signed(out, public)                              # with the key that is in the tree, that is: in the images
    except t.Stop as e:
        return 'the key in %s is not the public half of %s (%s)' % (public, key, e)
    return ''


def key_inside(update, public=PUBLIC_KEY, conf=UPDATE_CONF):
    """does the system in this update file know the release key and the address of the releases? A system that does not can never be updated -> an error or ''"""
    for path in (public, conf):
        if not os.path.exists(path):
            return '%s is missing: `release.py key SOURCE` writes it again (the key itself stays)' % path
        with open(path, 'rb') as f:
            mine = f.read()
        r = subprocess.run(['unsquashfs', '-cat', update, 'usr/share/privos/' + os.path.basename(path)], capture_output=True)
        if r.stdout != mine:
            return ('this image was built before the release key was made, or with another one (/usr/share/privos/%s): whoever installs it could never get an update. '
                    'Build the image again, then release that one' % os.path.basename(path))
    return ''


def differs(image, update):
    """is the update file the same system as the image? -> what differs (names, at most a few)"""
    scratch = tempfile.mkdtemp(prefix='.release-', dir=os.path.dirname(image))
    try:
        offset = next(p[3] for p in partitions(image) if p[2])
        os.mkdir(scratch + '/i')
        for d in ('usr', 'etc', 'boot', 'var'):
            subprocess.run(['debugfs', '-R', 'rdump /%s %s/i' % (d, scratch), '%s?offset=%d' % (image, offset)], capture_output=True)
        subprocess.run(['unsquashfs', '-q', '-n', '-no-xattrs', '-d', scratch + '/u', update], capture_output=True)
        r = subprocess.run(['diff', '-rq', '--no-dereference', scratch + '/i', scratch + '/u'], capture_output=True, text=True)
        return [l.replace(scratch + '/', '') for l in (r.stdout + r.stderr).splitlines() if 'Permission denied' not in l][:8]
    finally:
        force_rmtree(scratch)


def iso_findings(iso, update):
    """what speaks against this ISO in the release that this update file belongs to -> [] or a few lines"""
    print('comparing PrivOS on the ISO with the update file, and looking for private words in the rest of it ...', flush=True)
    r = subprocess.run([sys.executable, '-I', '-B', os.path.join(HERE, 'isocheck.py'), iso, update], capture_output=True, text=True)
    if r.returncode:
        return [l.strip() for l in r.stdout.splitlines() if 'PROBLEM' in l] or ['isocheck.py: ' + (r.stdout + r.stderr).strip()[-300:]]
    words, out = image_words(), []               # (the update file is the same system as the image, and that has been searched)
    if not words:
        return ['there is nothing to look for (no private words)']
    d = tempfile.mkdtemp(prefix='.release-', dir=os.path.dirname(os.path.abspath(iso)))
    try:
        subprocess.run(['xorriso', '-osirrox', 'on', '-indev', iso, '-extract', '/privos/live.squashfs', d + '/live'], check=True, capture_output=True)
        subprocess.run(['unsquashfs', '-q', '-n', '-no-xattrs', '-d', d + '/files', d + '/live'], check=True, capture_output=True)
        for path in [iso] + sorted(os.path.join(dp, f) for dp, _, fn in os.walk(d + '/files') for f in fn):
            sc, _ = raw_scan(path, words)
            for label, n in sorted(sc.count.items()):
                if n:
                    out.append('%s: %d x %s, first in ...%s...' % (path.replace(d + '/files', 'live.squashfs: '), n, label, sc.first[label][0][1]))
    finally:
        force_rmtree(d)
    return out


def cmd_iso(iso, version):
    out, base = os.path.join(PROJ, 'dist'), 'privos-%s-x86_64' % version
    sums, target = os.path.join(out, 'SHA256SUMS'), os.path.join(out, base + '.iso')
    lines = open(sums, encoding='utf-8').read().splitlines() if os.path.isfile(sums) else []
    names = [l.split('  ', 1)[-1] for l in lines]
    if not os.path.isfile(iso) or base + '.img.zst' not in names or base + '.update' not in names:
        print('release: %s, or a release %s with its update file in %s, is not there' % (iso, version, out), file=sys.stderr)
        return 2
    if os.path.exists(target) or base + '.iso' in names:
        print('release: this release has an ISO already', file=sys.stderr)
        return 2
    d = iso_findings(iso, os.path.join(out, base + '.update'))
    if d:
        print('release: the ISO cannot be a part of this release:\n  ' + '\n  '.join(d), file=sys.stderr)
        return 1
    subprocess.run(['cp', '--reflink=auto', iso, target + '.part'], check=True)
    os.replace(target + '.part', target)
    lines.insert(names.index(base + '.img.zst') + 1, '%s  %s' % (sha256(target), base + '.iso'))
    with open(sums + '.new', 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')
    os.replace(sums + '.new', sums)
    print('%s (%.1f MB) is a part of the release now, and SHA256SUMS names it' % (target, os.path.getsize(target) / 1048576))
    return 0


def cmd_sign():
    out = os.path.join(PROJ, 'dist')
    if not os.path.isfile(os.path.join(out, 'UPDATE')):
        print('release: there is no UPDATE in %s: `release.py dist` makes it' % out, file=sys.stderr)
        return 2
    why = sign_update(out)
    if why:
        print('release: ' + why, file=sys.stderr)
        return 1
    print('signed: ' + os.path.join(out, 'UPDATE.sig'))
    return 0


def pack_crates(folder, name, to):
    """a folder of small Rust packages as one archive (a release on a code host has no folders); the same files give the same archive"""
    with tarfile.open(to, 'w') as tf:
        for f in sorted(os.listdir(folder)):
            ti = tf.gettarinfo(os.path.join(folder, f), name + '/' + f)
            ti.uid = ti.gid = ti.mtime = 0
            ti.uname = ti.gname = ''
            ti.mode = 0o644
            with open(os.path.join(folder, f), 'rb') as g:
                tf.addfile(ti, g)


def cmd_dist(image, version, level, with_sources, notes=(), sign=True):
    if not re.fullmatch(r'[0-9A-Za-z][0-9A-Za-z._+-]*', version):
        print('release: the version may only have letters, digits and . _ + -', file=sys.stderr)
        return 2
    image = os.path.abspath(image)
    if not os.path.isfile(image):
        print('release: %s is not a file' % image, file=sys.stderr)
        return 2
    out = os.path.join(PROJ, 'dist')
    base = 'privos-%s-x86_64' % version
    names = [base + '.img.zst', 'privos-%s-build-tree.tar.zst' % version, 'SHA256SUMS']
    update = re.sub(r'\.img$', '', image) + '.update'
    if os.path.exists(update) and os.path.exists(RELEASE_KEY):
        names += [base + '.update', 'UPDATE', 'UPDATE.sig']
    else:
        print('note: no update file in this release (%s): nobody can update to it with `privos-update get`' % ('there is no key: release.py key' if os.path.exists(update) else 'there is no ' + update))
        update = ''
    iso = re.sub(r'\.img$', '', image) + '.iso'
    if os.path.exists(iso) and update:
        names.append(base + '.iso')
    else:
        print('note: no ISO in this release: there is no %s' % iso if update else 'note: no ISO in this release: it is compared with the update file')
        iso = ''
    why = key_inside(update) if update else ''
    if why:
        print('release: ' + why, file=sys.stderr)
        return 1
    os.makedirs(out, exist_ok=True)
    for n in names + (['sources'] if with_sources else []):
        if os.path.exists(os.path.join(out, n)):
            print('release: %s exists already; move the old release away first' % os.path.join(out, n), file=sys.stderr)
            return 2
    if cmd_check() != 0:
        print('release: the source tree has findings (above); a release is not made from it', file=sys.stderr)
        return 1
    print('\nlooking into the image for private words and the kernel release of this PC (see `image`) ...')
    if cmd_image(image) != 0:
        print('release: the image has findings (above); a release is not made from it', file=sys.stderr)
        return 1
    if update:
        print('comparing the update file with the image ...')
        d = differs(image, update)
        if d:
            print('release: the update file is not the same system as the image:\n  ' + '\n  '.join(d), file=sys.stderr)
            return 1
    if iso:
        d = iso_findings(iso, update)
        if d:
            print('release: the ISO cannot be a part of this release:\n  ' + '\n  '.join(d), file=sys.stderr)
            return 1
    sums = []
    print('hashing the image ...')
    sums.append((sha256(image), base + '.img'))
    print('compressing the image (zstd -%d) ...' % level)
    subprocess.run(['zstd', '-T0', '-%d' % level, '--long=27', '-q', '-o', os.path.join(out, base + '.img.zst'), image], check=True)
    subprocess.run(['zstd', '-t', '-q', os.path.join(out, base + '.img.zst')], check=True)
    sums.append((sha256(os.path.join(out, base + '.img.zst')), base + '.img.zst'))
    if iso:
        subprocess.run(['cp', '--reflink=auto', iso, os.path.join(out, base + '.iso')], check=True)
        sums.append((sha256(os.path.join(out, base + '.iso')), base + '.iso'))
    print('packing the build tree ...')
    tpath = os.path.join(out, names[1])
    tmp = tpath[:-len('.zst')]
    prefix = 'privos-%s/' % version
    with tarfile.open(tmp, 'w') as tf:
        for rel, path in tree_files():
            ti = tf.gettarinfo(path, prefix + rel)
            ti.uid = ti.gid = 0
            ti.uname = ti.gname = ''
            ti.mtime = int(os.path.getmtime(path))
            with open(path, 'rb') as f:
                tf.addfile(ti, f)
    subprocess.run(['zstd', '-T0', '-19', '-q', '--rm', '-o', tpath, tmp], check=True)
    sums.append((sha256(tpath), names[1]))
    if with_sources:
        src = os.path.join(LFS_DIR, 'rootfs', 'sources')
        dst = os.path.join(out, 'sources')
        os.makedirs(dst, exist_ok=True)
        n = 0
        for f in sorted(os.listdir(src)):
            p = os.path.join(src, f)
            if os.path.isdir(p) and f.startswith('crates-'):         # (small pieces of Rust source, stage3 J and K)
                f += '.tar'
                pack_crates(p, f[:-4], os.path.join(dst, f))
            elif os.path.isfile(p) and not f.endswith(('.part', '.log')) and f not in ('md5sums',):
                subprocess.run(['cp', '--reflink=auto', p, os.path.join(dst, f)], check=True)
            else:
                continue
            n += 1
            sums.append((sha256(os.path.join(dst, f)), 'sources/' + f))
        print('%d source archives copied' % n)
    if update:
        there = os.path.join(out, base + '.update')
        subprocess.run(['cp', '--reflink=auto', update, there], check=True)
        sums.append((sha256(there), base + '.update'))
        why = write_update(there, version, notes, out, base + '.update', sign=sign)
        if why:
            print('release: ' + why, file=sys.stderr)
            return 1
    with open(os.path.join(out, 'SHA256SUMS'), 'w') as f:
        for h, n in sums:
            f.write('%s  %s\n' % (h, n))
    print('\n%s:' % out)
    for n in names:
        if os.path.exists(os.path.join(out, n)):
            print('  %-52s %8.1f MB' % (n, os.path.getsize(os.path.join(out, n)) / 1048576))
    if update and not sign:
        print('Next: python3 -I %s sign   (asks for the passphrase of the release key)' % os.path.abspath(__file__))
    print('Next: gpg --detach-sign --armor %s/SHA256SUMS   (with your key), then upload.' % out)
    return 0


# ---------------------------------------------------------------- scanning an image
CHUNK = 64 << 20
ALNUM = frozenset(b'0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz')
SHORT_WORD = 8                       # a word shorter than this has to stand between bytes that are no letters or digits
WEAKABLE = ('the account name',)     # an account name can be an ordinary word ("rocket" is a glyph name in icon fonts and an emoji keyword):
IDENT = frozenset(b'/@~=:"\'<>\\')      # it counts when it looks like a name (/home/NAME, NAME@host, USER=NAME, "NAME", Author: NAME), else it is a weak hit: listed, not counted
LINUX_FS_GUID = bytes.fromhex('af3dc60f838472478e793d69d8477de4')       # 0FC63DAF-8483-4772-8E79-3D69D8477DE4 as a GPT entry stores it
MAGICS = [(b'\x28\xb5\x2f\xfd', 'zstd'), (b'\xfd7zXZ\x00', 'xz'), (b'\x1f\x8b\x08', 'gzip'), (b'BZh', 'bzip2')]
EXT_KIND = {'.zst': 'zstd', '.zstd': 'zstd', '.gz': 'gzip', '.tgz': 'gzip', '.xz': 'xz', '.txz': 'xz', '.lzma': 'xz', '.bz2': 'bzip2',
            '.zip': 'zip', '.whl': 'zip', '.jar': 'zip', '.egg': 'zip'}
NO_DECODER = ('.lz4', '.br', '.7z', '.rar', '.z', '.cab', '.rpm', '.deb', '.lzo', '.sz')
DEEP_MAX = 1 << 30                   # a compressed file bigger than this is not unpacked (and said so)
AT_MAX = 64                          # the places of this many strong hits per word are kept (to look at the bytes around them)
# Words of an upstream program that happen to be an ordinary word, the account name for one: its own data, not ours to change. Such a
# hit is excused ONLY when the file it is in AND the exact bytes around it are those of an entry; it is then listed as a "known upstream
# word" with its number, never dropped silently. The same word anywhere else, also elsewhere in that file, still counts. A new release of
# the program may phrase these differently: then they count again, and this table is looked at anew.
# (label of the word, the file in the image, the bytes before the word, the bytes after it, what it is)
KNOWN_UPSTREAM = [
    ('the account name', '/usr/lib/zen/browser/omni.ja', b'className: "filter-', b'"\n    }, ', 'a CSS class name of the browser\'s own about:asrouter page'),
    ('the account name', '/usr/lib/zen/browser/omni.ja', b'"medicine",\n      "', b'",\n      "sick",\n', 'a list of emoji keywords of the browser'),
]
UPSTREAM_CTX = max(max(len(e[2]), len(e[3])) for e in KNOWN_UPSTREAM)


def image_words():
    """[(label, word)]: the private words of this PC and the release of the kernel it runs (perl and friends record `uname -r` when they
    are built). A release that names PrivOS is the kernel of the image itself, and a bare version number is too common to look for."""
    words = private_words()
    k = os.uname().release
    if len(k) >= 5 and re.search(r'[A-Za-z]', k) and 'privos' not in k.lower():
        words.append(('the kernel release of this PC', k))
    return words


class Scanner:
    """Looks for the words in a stream that comes in pieces (feed, then feed(b'', final=True)); case-insensitive; a word shorter than
    SHORT_WORD characters has to stand between bytes that are no letters or digits (the ends of the stream count as such).
    Keeps how often each label was found and where the first few hits are, with the bytes around them (private words masked)."""
    KEEP = 8
    weakable = WEAKABLE

    def __init__(self, words):
        self.words = []
        for label, w in words:
            b = w.lower().encode('utf-8', 'surrogateescape')
            if b:
                self.words.append((label, b, len(b) < SHORT_WORD))
        self.maxlen = max([len(b) for _, b, _ in self.words] or [1])
        self.tail, self.base, self.done = b'', 0, 0
        self.count, self.first, self.error = {}, {}, ''
        self.weak, self.weak_first = {}, {}
        self.at = {}                                   # label -> [(offset, length)] of the first AT_MAX strong hits

    def mask(self, left, right):
        """printable text of the bytes around a hit: every private word, and a piece of one cut off at the edge, becomes <W>"""
        text = []
        for part, edge in ((left, 'left'), (right, 'right')):
            low = part.lower()
            marks = bytearray(len(part))
            for _, w, _ in self.words:
                i = low.find(w)
                while i != -1:
                    marks[i:i + len(w)] = b'\x01' * len(w)
                    i = low.find(w, i + 1)
                for k in range(min(len(w) - 1, len(part)), 2, -1):        # a word that the edge of the window cuts in two
                    if edge == 'left' and low.startswith(w[-k:]):
                        marks[:k] = b'\x01' * k
                    if edge == 'right' and low.endswith(w[:k]):
                        marks[len(part) - k:] = b'\x01' * k
            out, prev = [], False
            for c, m in zip(part, marks):
                if m:
                    if not prev:
                        out.append('<W>')
                else:
                    out.append(chr(c) if 32 <= c < 127 else '.')
                prev = bool(m)
            text.append(''.join(out))
        return text[0] + '<W>' + text[1]

    def feed(self, chunk, final=False):
        data = self.tail + chunk
        base = self.base
        end = base + len(data)
        limit = end + 1 if final else end - self.maxlen          # a match starting before `limit` has its following byte in `data`
        low = data.lower()
        for label, w, need in self.words:
            i = low.find(w)
            while i != -1:
                s = base + i
                if self.done <= s < limit and self.bounded(data, i, len(w), need):
                    j = i + len(w)
                    weak = (label in self.weakable and not ((i > 0 and data[i - 1] in IDENT) or (j < len(data) and data[j] in IDENT)
                                                            or (i > 1 and data[i - 1] in b' \t' and data[i - 2] == 58)))     # ("Author: NAME")
                    cnt, first = (self.weak, self.weak_first) if weak else (self.count, self.first)
                    cnt[label] = cnt.get(label, 0) + 1
                    lst = first.setdefault(label, [])
                    if len(lst) < self.KEEP:
                        lst.append((s, self.mask(data[max(0, i - 16):i], data[j:j + 16])))
                    if not weak and len(self.at.setdefault(label, [])) < AT_MAX:
                        self.at[label].append((s, len(w)))
                i = low.find(w, i + 1)
        if final:
            self.tail = b''
        else:
            self.done = max(self.done, limit)
            cut = max(0, limit - 2 - base)                          # keep two bytes before the first undecided start (its left neighbours)
            self.tail, self.base = data[cut:], base + cut

    @staticmethod
    def bounded(data, i, n, need):
        if not need:
            return True
        if data[i] in ALNUM and i > 0 and data[i - 1] in ALNUM:
            return False
        j = i + n
        return not (data[j - 1] in ALNUM and j < len(data) and data[j] in ALNUM)


def raw_scan(path, words, chunk=CHUNK):
    """-> (Scanner, sha256 of the file): every byte of the file, in pieces"""
    sc, h = Scanner(words), hashlib.sha256()
    with open(path, 'rb', buffering=0) as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
            sc.feed(b)
    sc.feed(b'', final=True)
    return sc, h.hexdigest()


def partitions(path):
    """[(number, name, is a Linux filesystem, first byte, byte after the last)] from the GPT; [] when there is none"""
    with open(path, 'rb') as f:
        f.seek(512)
        h = f.read(92)
        if len(h) < 92 or h[:8] != b'EFI PART':
            return []
        lba = struct.unpack_from('<Q', h, 72)[0]
        n, size = struct.unpack_from('<II', h, 80)
        f.seek(lba * 512)
        raw = f.read(n * size)
    out = []
    for k in range(n):
        e = raw[k * size:(k + 1) * size]
        if len(e) >= 128 and any(e[:16]):
            first, last = struct.unpack_from('<QQ', e, 32)
            out.append((k + 1, e[56:128].decode('utf-16-le', 'replace').split('\0')[0], e[:16] == LINUX_FS_GUID, first * 512, (last + 1) * 512))
    return out


def debugfs(image, offset, cmd):
    try:
        r = subprocess.run(['debugfs', '-R', cmd, '%s?offset=%d' % (image, offset)], capture_output=True, text=True, errors='replace', timeout=300)
    except (OSError, subprocess.TimeoutExpired):
        return '', ''
    return r.stdout, r.stderr


def locate(image, part, abs_off):
    """the path of the file that owns the filesystem block at abs_off (read with debugfs), '' when there is none"""
    with open(image, 'rb') as f:
        f.seek(part[3] + 1024)
        sb = f.read(1024)
    if len(sb) < 1024 or sb[56:58] != b'\x53\xef':
        return ''
    blk = (abs_off - part[3]) // (1024 << struct.unpack_from('<I', sb, 24)[0])
    ino = ''
    for line in debugfs(image, part[3], 'icheck %d' % blk)[0].splitlines():
        m = re.match(r'^\s*%d\s+(\d+)\s*$' % blk, line)
        if m:
            ino = m.group(1)
    if ino:
        for line in debugfs(image, part[3], 'ncheck %s' % ino)[0].splitlines():
            m = re.match(r'^\s*%s\s+(/.*)$' % ino, line)
            if m:
                return m.group(1).strip()
    return ''


def zstd_open(path):
    try:
        from compression import zstd            # Python 3.14
        return zstd.open(path, 'rb')
    except ImportError:
        p = subprocess.Popen(['zstd', '-dcq', path], stdout=subprocess.PIPE)
        return p.stdout


def open_unpacked(path, kind):
    return {'zstd': zstd_open, 'gzip': lambda x: gzip.open(x, 'rb'), 'xz': lambda x: lzma.open(x, 'rb'), 'bzip2': lambda x: bz2.open(x, 'rb')}[kind](path)


def carve(data, kind_order=MAGICS, tries=8):
    """what scripts/extract-vmlinux does, roughly: the first piece of `data` that unpacks to at least 1 MiB -> (kind, bytes) or None"""
    for magic, kind in kind_order:
        i, n = data.find(magic), 0
        while i != -1 and n < tries:
            try:
                blob = data[i:]
                if kind == 'zstd':
                    from compression import zstd
                    out = zstd.ZstdDecompressor().decompress(blob)
                elif kind == 'xz':
                    out = lzma.LZMADecompressor(format=lzma.FORMAT_XZ).decompress(blob)
                elif kind == 'gzip':
                    import zlib
                    out = zlib.decompressobj(31).decompress(blob)
                else:
                    out = bz2.BZ2Decompressor().decompress(blob)
                if len(out) >= 1 << 20:
                    return kind, out
            except Exception:
                pass
            i, n = data.find(magic, i + 1), n + 1
    return None


def scan_pieces(read, words, piece=4 << 20):
    sc = Scanner(words)
    try:
        while True:
            b = read(piece)
            if not b:
                break
            sc.feed(b)
    except Exception as e:                                     # a decoder that gives up in the middle: what it gave is searched
        sc.error = '%s: %s' % (type(e).__name__, str(e)[:60])
    sc.feed(b'', final=True)
    return sc


def force_rmtree(path):
    def fix(func, p, exc_info):
        try:
            os.chmod(os.path.dirname(p), 0o700)
            os.chmod(p, 0o700)
            func(p)
        except OSError:
            pass
    shutil.rmtree(path, onerror=fix)


def deep_scan(image, part, words, scratch_parent):
    """unpack the root filesystem (debugfs, into a scratch folder) and search what is compressed.
    -> (hits [(path, Scanner)], looked into {what: n}, not looked into [text])"""
    hits, looked, notes = [], {}, []
    if not shutil.which('debugfs'):
        return hits, looked, ['everything compressed (debugfs is not installed, so the filesystem cannot be unpacked)']
    scratch = tempfile.mkdtemp(prefix='.imgscan-', dir=scratch_parent)
    try:
        out, err = debugfs(image, part[3], 'rdump / ' + scratch)
        bad = [l for l in (out + err).splitlines() if re.match(r'^(rdump|dump_file|dump_inode)', l) and 'changing ownership' not in l]
        if bad:
            notes.append('%d file(s) the unpacking reported a problem with' % len(bad))
        failed, big, unknown = [], 0, 0

        def done(rel, sc, what):
            looked[what] = looked.get(what, 0) + 1
            if sc.error:
                failed.append('%s (%s)' % (rel, sc.error))
            if sc.count or sc.weak:
                hits.append((rel, sc))

        for d, dirs, files in os.walk(scratch):
            dirs.sort()
            for f in sorted(files):
                p = os.path.join(d, f)
                rel = '/' + os.path.relpath(p, scratch)
                if os.path.islink(p) or not os.path.isfile(p):
                    continue
                low = f.lower()
                ext = os.path.splitext(low)[1]
                boot = rel.startswith('/boot/')
                try:
                    os.chmod(p, 0o600)
                    size = os.path.getsize(p)
                    if ext in NO_DECODER:
                        unknown += 1
                    elif boot and (low.startswith('vmlinuz') or low.startswith('initramfs') or low.startswith('initrd')):
                        data = open(p, 'rb').read()
                        kind = next((k for m, k in MAGICS if data.startswith(m)), None)
                        if kind:                                                  # the initramfs: one compressed stream from the first byte
                            with open_unpacked(p, kind) as g:
                                done(rel, scan_pieces(g.read, words), 'initramfs (%s)' % kind)
                        elif data[:6] == b'070701':
                            notes.append('%s is an uncompressed cpio archive (the raw scan has seen it)' % rel)
                        else:                                                     # a kernel image: the compressed payload sits somewhere inside
                            c = carve(data)
                            if c:
                                sc = Scanner(words)
                                sc.feed(c[1], final=True)
                                done(rel, sc, 'kernel image payload (%s)' % c[0])
                            else:
                                notes.append('%s: no compressed payload found' % rel)
                    elif ext in EXT_KIND and EXT_KIND[ext] != 'zip':
                        if size > DEEP_MAX:
                            big += 1
                        else:
                            with open_unpacked(p, EXT_KIND[ext]) as g:
                                done(rel, scan_pieces(g.read, words), ext)
                    elif ext in EXT_KIND:
                        with zipfile.ZipFile(p) as z:
                            for m in z.infolist():
                                if not m.is_dir() and m.file_size <= DEEP_MAX:
                                    with z.open(m) as g:
                                        sc = scan_pieces(g.read, words)
                                    if sc.count or sc.weak:
                                        hits.append(('%s [%s]' % (rel, m.filename), sc))
                            looked[ext] = looked.get(ext, 0) + 1
                except Exception as e:
                    failed.append('%s (%s)' % (rel, type(e).__name__))
        if big:
            notes.append('%d compressed file(s) bigger than %d MiB' % (big, DEEP_MAX >> 20))
        if unknown:
            notes.append('%d file(s) in a format without a decoder here (%s)' % (unknown, ' '.join(NO_DECODER)))
        if failed:
            notes.append('%d compressed file(s) that would not unpack (first: %s)' % (len(failed), '; '.join(failed[:3])))
    finally:
        force_rmtree(scratch)
    return hits, looked, notes


def excuse_upstream(image, parts, sc):
    """Takes the strong hits of a raw scan that are a KNOWN_UPSTREAM word out of `sc` and returns them as [(file, what, number)] to be
    listed. A hit is excused only when the bytes around it (read from the image) AND the file it is in (debugfs) are those of one entry;
    everything else stays a finding. A hit whose surroundings run over the edge of a file's blocks does not match: it counts."""
    gone, kinds = {}, {}
    if any(label in sc.at for label, *_ in KNOWN_UPSTREAM):
        with open(image, 'rb') as f:
            for label, hits in sc.at.items():
                for off, n in hits:
                    start = max(0, off - UPSTREAM_CTX)
                    f.seek(start)
                    data = f.read(off - start + n + UPSTREAM_CTX)
                    left, right = data[:off - start], data[off - start + n:]
                    cands = [e for e in KNOWN_UPSTREAM if e[0] == label and left.endswith(e[2]) and right.startswith(e[3])]
                    if not cands:
                        continue
                    path = next((locate(image, p, off) for p in parts if p[2] and p[3] <= off < p[4]), '')
                    for e in cands:
                        if e[1] == path:
                            gone[(label, off)] = e
                            kinds[(e[1], e[4])] = kinds.get((e[1], e[4]), 0) + 1
                            break
    for (label, off) in gone:
        sc.count[label] -= 1
        sc.first[label] = [x for x in sc.first.get(label, []) if x[0] != off]
        if sc.count[label] <= 0:
            sc.count.pop(label)
            sc.first.pop(label, None)
    return [(f, what, n) for (f, what), n in sorted(kinds.items())]


def place_lines(image, parts, sc, locate_files, out, show=3):
    """print the hits of a raw scan: label, count, then the first few places (partition, file) with the masked bytes around them"""
    for kind, cnt, first in (('', sc.count, sc.first), ('weak: ', sc.weak, sc.weak_first)):
        for label in sorted(cnt):
            out('  %s%-34s %6d hit%s%s' % (kind, label, cnt[label], '' if cnt[label] == 1 else 's',
                                       '   (not a name by its neighbours, e.g. a glyph or emoji name: listed, not counted)' if kind else ''))
            for off, ctx in first[label][:show]:
                where = next(('partition %d "%s"' % (n, nm) for n, nm, _, a, b in parts if a <= off < b), 'outside the partitions')
                path = ''
                for part in parts:
                    if locate_files and part[2] and part[3] <= off < part[4]:
                        path = locate(image, part, off)
                out('      at byte %-12d %s%s   ...%s...' % (off, where, (', file ' + path) if path else '', ctx))


def scan_image(image, words, deep=True, chunk=CHUNK, out=print):
    """-> number of findings (hits that count; weak ones are listed only). Reads the image, never writes it."""
    image = os.path.abspath(image)
    t0 = time.time()
    out('image: %s' % image)
    sc, digest = raw_scan(image, words, chunk)
    parts = partitions(image)
    known = excuse_upstream(image, parts, sc)
    out('sha256 %s' % digest)
    out('looking for %d word(s): %s' % (len(words), ', '.join(l for l, _ in words)))
    total = sum(sc.count.values())
    weak = sum(sc.weak.values())
    out('raw scan (every byte of the file: all partitions, the gaps, free space; %.0f s): %s%s' % (
        time.time() - t0, 'no hit' if not total else '%d hit(s)' % total, ', %d weak' % weak if weak else ''))
    place_lines(image, parts, sc, True, out)
    if known:
        out('  known upstream words, not counted (the file and the bytes around the word are those of an entry of KNOWN_UPSTREAM): %d' % sum(n for _, _, n in known))
        for f, what, n in known:
            out('      %s: %d x %s' % (f, n, what))

    def done(total):
        if known:
            out('known upstream words (listed above, not counted): %d' % sum(n for _, _, n in known))
        out('image scan: %d finding%s' % (total, '' if total == 1 else 's'))
        return total
    if not deep:
        out('compressed content: NOT looked into (--no-deep)')
        return done(total)
    root = next((p for p in parts if p[2]), None) or ((0, 'whole file', True, 0, os.path.getsize(image)) if not parts else None)
    if root is None:
        out('compressed content: no Linux filesystem partition found, NOT looked into')
        return done(total)
    t1 = time.time()
    hits, looked, notes = deep_scan(image, root, words, os.path.dirname(image))
    deep_total = sum(sum(h.count.values()) for _, h in hits)
    deep_weak = sum(sum(h.weak.values()) for _, h in hits)
    out('compressed content, unpacked and searched (%.0f s): %s' % (time.time() - t1, ', '.join('%d %s' % (n, w) for w, n in sorted(looked.items())) or 'nothing found to unpack'))
    out('  result: %s%s' % ('no hit' if not deep_total else '%d hit(s) in %d file(s)' % (deep_total, len([1 for _, h in hits if h.count])),
                            ', %d weak' % deep_weak if deep_weak else ''))
    for rel, h in hits:
        for kind, cnt, first in (('', h.count, h.first), ('weak: ', h.weak, h.weak_first)):
            for label in sorted(cnt):
                out('  %s%-34s %6d hit%s in %s' % (kind, label, cnt[label], '' if cnt[label] == 1 else 's', rel))
                for off, ctx in first[label][:2]:
                    out('      at byte %-12d of the unpacked data   ...%s...' % (off, ctx))
    for n in notes:
        out('  not looked into: ' + n)
    out('  not looked into: data inside PNG/JPEG/fonts and other formats with a compression of their own, archives inside archives')
    return done(total + deep_total)


def cmd_image(image, deep=True):
    if not os.path.isfile(image):
        print('release: %s is not a file' % image, file=sys.stderr)
        return 2
    words = image_words()
    if not words:
        print('release: there is nothing to look for (no private words)', file=sys.stderr)
        return 2
    return 1 if scan_image(image, words, deep) else 0


def main(argv):
    if not argv or argv[0] in ('-h', '--help'):
        print(__doc__)
        return 0
    if argv[0] == 'check' and len(argv) == 1:
        return cmd_check()
    if argv[0] == 'export' and len(argv) == 2:
        return cmd_export(argv[1])
    if argv[0] == 'image' and len(argv) >= 2 and all(a == '--no-deep' for a in argv[2:]):
        return cmd_image(argv[1], '--no-deep' not in argv[2:])
    if argv[0] == 'key' and len(argv) == 2:
        return cmd_key(argv[1])
    if argv == ['sign']:
        return cmd_sign()
    if argv[0] == 'iso' and len(argv) == 3 and re.fullmatch(r'[0-9A-Za-z][0-9A-Za-z._+-]*', argv[2]):
        return cmd_iso(argv[1], argv[2])
    if argv[0] == 'dist' and len(argv) >= 3:
        level, notes = 19, []
        rest = argv[3:]
        if '--level' in rest:
            level = int(rest[rest.index('--level') + 1])
        if '--notes' in rest:
            with open(rest[rest.index('--notes') + 1], encoding='utf-8') as f:
                notes = [l.strip() for l in f if l.strip()]
        return cmd_dist(argv[1], argv[2], level, '--no-sources' not in rest, notes, '--sign-later' not in rest)
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
