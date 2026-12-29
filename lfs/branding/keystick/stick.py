"""Key sticks: what is written on them, and the ways to open the encrypted disk of PrivOS (docs/INSTALL.md, "The key stick").

The other end is branding/src/privos-unlock.c, which reads all of this at the start. Used by the installer (branding/install/privos_install.py) and by the
root side of the settings (branding/keystick/keystick).

A key is 64 random bytes. On the stick it is a record of 96 bytes that look like noise, at the start of a block of 4 KiB:
    16   by which it is found: sha256("privos-key-stick:KIND:NUMBER OF THE DISK")     (KIND: stick = it opens the disk alone, both = with a passphrase)
    64   the key
    16   sha256 of these 80 bytes: undamaged
Nothing says what it is for to somebody who does not have the disk. The blocks are where no file system has anything, before the first partition: 64 of
them from 512 KiB on, and the same again from 768 KiB on. So the files on the stick stay, and one stick can be the key of several computers.

Which slot of the disk is opened in which way is in its header, as tokens: {"type": "privos-key", "keyslots": ["0"], "kind": "stick"|"both"|"phrase"|"chip"|"code"}.
"chip" is the chip of the computer (TPM) with a passphrase: 64 random bytes that only this chip gives out, and only for the passphrase, with the passphrase behind them. Its token
has a "blob", too: what branding/src/privos-tpm.c needs to ask the chip."""
import base64
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys

KIB, MIB = 1 << 10, 1 << 20
BLOCK, BLOCKS, FIRST, SECOND = 4096, 64, 512 * KIB, 768 * KIB
KEY = 64
LETTERS = '23456789bcdefghjknprstvx'                 # of the emergency code: nothing that looks alike, nothing that keyboards have in different places
GROUPS = 6
KINDS = ('stick', 'both', 'phrase', 'chip', 'code')
CHIP = ('ok', 'failed', 'none', 'changed', 'wrong', 'locked', 'other', 'blind')          # the exit codes of privos-tpm, which says what they mean
SMALLEST = 8 * MIB
ROOT = os.environ.get('PRIVOS_ROOT', '')             # (tests)


class StickError(Exception):
    """what: a word for the front ends (they have the sentence), text: the sentence in English"""

    def __init__(self, what, text=''):
        super().__init__(text or what)
        self.what = what


# ------------------------------------------------------------------------------------------------ the record
def tag(kind, uuid):
    return hashlib.sha256(('privos-key-stick:%s:%s' % (kind, uuid)).encode()).digest()[:16]


def record(kind, uuid, key):
    assert kind in ('stick', 'both') and len(key) == KEY
    r = tag(kind, uuid) + key
    return r + hashlib.sha256(r).digest()[:16]


def key_id(key):
    """By this the settings recognize a stick (/var/lib/privos/keys.json, inside the encrypted system). It says nothing about the key."""
    return hashlib.sha256(b'privos-key-id:' + key).hexdigest()[:16]


def is_record(block):
    """does this block hold a key (of whatever computer), and nothing else?"""
    return hashlib.sha256(block[:80]).digest()[:16] == block[80:96] and not any(block[96:])


def new_code():
    return '-'.join(''.join(secrets.choice(LETTERS) for _ in range(4)) for _ in range(GROUPS))


def clean_code(text):
    """the code as it was shown, however it was typed, or ''"""
    s = re.sub(r'[\s-]', '', (text or '').lower())
    if len(s) != 4 * GROUPS or set(s) - set(LETTERS):
        return ''
    return '-'.join(s[i:i + 4] for i in range(0, len(s), 4))


def secret(kind, key=b'', phrase=''):
    """what the disk is opened with"""
    return {'stick': key, 'both': key + phrase.encode(), 'phrase': phrase.encode(), 'chip': key + phrase.encode(), 'code': phrase.encode()}[kind]


# ------------------------------------------------------------------------------------------------ the stick
def _run(*cmd, input=None, check=True, fds=()):
    r = subprocess.run(cmd, input=input or b'', capture_output=True, pass_fds=fds)              # (never the terminal: cryptsetup would ask)
    if check and r.returncode:
        raise StickError('failed', '%s: %s' % (cmd[0], (r.stderr or r.stdout).decode('utf-8', 'replace').strip()[-300:]))
    return r


def _sys(dev, what):
    try:
        with open('%s/sys/class/block/%s/%s' % (ROOT, os.path.basename(dev), what)) as f:
            return f.read().strip()
    except OSError:
        return ''


def _area(fd):
    return [os.pread(fd, BLOCKS * BLOCK, at) for at in (FIRST, SECOND)]


def _blocks(area):
    return [area[i * BLOCK:(i + 1) * BLOCK] for i in range(BLOCKS)]


def partitions(dev):
    """-> [(node, first byte)]; the kernel counts in 512 bytes, whatever the disk does"""
    base, out = os.path.basename(dev), []
    folder = '%s/sys/class/block/%s' % (ROOT, base)
    for n in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        start = _sys(n, 'start') if n.startswith(base) else ''
        if start.isdigit():
            out.append((os.path.join(os.path.dirname(dev), n), int(start) * 512))
    return out


def why_not_keep(dev):
    """Can the key be written next to the files that are on the stick? -> '' or why not: 'empty' (nothing is on it), 'whole' (a file system without a
    partition table: there is no gap), 'early' (the first partition begins before 1 MiB), 'taken' (something else is in the gap)"""
    fd = os.open(dev, os.O_RDONLY | os.O_CLOEXEC)
    try:
        head, areas = os.pread(fd, 128 * KIB, 0), _area(fd)
    finally:
        os.close(fd)
    if min(len(a) for a in areas) < BLOCKS * BLOCK:
        raise StickError('small', 'the stick is too small')
    seen = dict(l.split('=', 1) for l in _run('blkid', '-p', '-o', 'export', dev, check=False).stdout.decode('utf-8', 'replace').splitlines() if '=' in l)
    if seen.get('TYPE') or seen.get('USAGE'):
        return 'whole'
    if 'PTTYPE' not in seen:
        return 'whole' if any(head) or any(map(any, areas)) else 'empty'
    if any(at < MIB for _n, at in partitions(dev)):
        return 'early'
    if any(any(b) and not is_record(b) for a in areas for b in _blocks(a)):
        return 'taken'
    return ''


def read_key(dev, uuid):
    """-> (kind, key) of the disk with this number, or None"""
    fd = os.open(dev, os.O_RDONLY | os.O_CLOEXEC)
    try:
        areas = _area(fd)
    finally:
        os.close(fd)
    want = {tag(k, uuid): k for k in ('stick', 'both')}
    for a in areas:
        for b in _blocks(a) if len(a) == BLOCKS * BLOCK else ():
            if b[:16] in want and hashlib.sha256(b[:80]).digest()[:16] == b[80:96]:
                return want[b[:16]], b[16:80]
    return None


def _write(dev, pieces):
    """[(place, bytes)], and then looks whether they are really there (not in the memory of this computer, on the stick)"""
    fd = os.open(dev, os.O_RDWR | os.O_CLOEXEC)
    try:
        for at, data in pieces:
            os.pwrite(fd, data, at)
        os.fsync(fd)
        os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
        for at, data in pieces:
            if os.pread(fd, len(data), at) != data:
                raise StickError('write', 'the stick did not keep what was written to it')
    except OSError as e:
        raise StickError('write', 'the stick could not be written: %s' % e.strerror)
    finally:
        os.close(fd)


def write_key(dev, kind, uuid, key):
    """into the block that this disk has already, or the first free one"""
    fd = os.open(dev, os.O_RDONLY | os.O_CLOEXEC)
    try:
        first, second = map(_blocks, _area(fd))
    finally:
        os.close(fd)
    mine = {tag(k, uuid) for k in ('stick', 'both')}
    place = [i for i in range(BLOCKS) if first[i][:16] in mine or second[i][:16] in mine] or [i for i in range(BLOCKS) if not any(first[i]) and not any(second[i])]
    if not place:
        raise StickError('full', 'there is no room for another key on the stick')
    data = record(kind, uuid, key).ljust(BLOCK, b'\0')
    _write(dev, [(at + i * BLOCK, data if i == place[0] else bytes(BLOCK)) for i in (place if first[place[0]][:16] in mine or second[place[0]][:16] in mine else place[:1])
                 for at in (FIRST, SECOND)])


def forget_key(dev, uuid):
    """takes the key of this disk off the stick -> was there one?"""
    fd = os.open(dev, os.O_RDONLY | os.O_CLOEXEC)
    try:
        areas = list(map(_blocks, _area(fd)))
    finally:
        os.close(fd)
    mine = {tag(k, uuid) for k in ('stick', 'both')}
    gone = [(at + i * BLOCK, bytes(BLOCK)) for at, blocks in zip((FIRST, SECOND), areas) for i, b in enumerate(blocks) if b[:16] in mine]
    if gone:
        _write(dev, gone)
    return bool(gone)


def erase(dev, make_fat32, label='STICK'):
    """an empty stick with one partition for files, as sticks are sold; the gap before it is empty"""
    for node, _at in partitions(dev):
        _run('wipefs', '-a', '-f', node, check=False)
    _run('wipefs', '-a', '-f', dev)
    _write(dev, [(0, bytes(MIB))])
    _run('sfdisk', '--quiet', '--no-reread', '--wipe', 'always', dev, input=b'label: dos\n\nstart=1MiB, type=c\n')
    _run('partx', '-u', dev, check=False)
    _run('blockdev', '--rereadpt', dev, check=False)
    _run('udevadm', 'settle', '--timeout=10', check=False)
    parts = partitions(dev)
    if len(parts) != 1 or parts[0][1] != MIB or not os.path.exists(parts[0][0]):
        raise StickError('erase', 'the stick could not be set up anew')
    make_fat32(parts[0][0], label)
    with open(dev, 'rb') as f:
        first = f.read(512)
    _write(dev, [(0, b'\xcd\x18\xf4\xeb\xfd' + first[5:])])           # (an old BIOS that starts from sticks first: int 18h = "not me, the next one"; then hlt)


def usable(disk):
    """Is this disk (an entry of `lsblk -J -b -p`, or of list_disks() of the installer) something that can be a key stick? A stick or a memory card."""
    return (disk.get('tran') == 'usb' or os.path.basename(disk['path']).startswith('mmcblk')) and int(disk['size']) >= SMALLEST


def starts_computers(disk):
    """Can a computer be started from this stick, as far as its partitions say? (a firmware that prefers sticks would start it instead of the disk)"""
    return any((p.get('parttype') or '').lower() in ('c12a7328-f81f-11d2-ba4b-00a0c93ec93b', '0xef', '21686148-6449-6e6f-744e-656564454649') or p.get('fstype') == 'iso9660'
               for p in disk.get('partitions') or disk.get('children') or [])


# ------------------------------------------------------------------------------------------------ the chip of this computer
def _chip(*args, input=b''):
    """-> (one of CHIP, what it said)"""
    try:
        r = subprocess.run(['privos-tpm', *args], input=input, capture_output=True, timeout=90)
    except (OSError, subprocess.TimeoutExpired) as e:
        print('privos-tpm: %s' % e.__class__.__name__, file=sys.stderr)
        return 'failed', b''
    if r.stderr:
        print(r.stderr.decode('utf-8', 'replace').strip()[-300:], file=sys.stderr)
    return CHIP[r.returncode] if 0 <= r.returncode < len(CHIP) else 'failed', r.stdout


def chip():
    """'ok': there is one that can be used; 'none', 'locked' (after too many wrong passphrases, for a while), 'blind' (the UEFI tells it nothing about the start)"""
    return _chip('state')[0]


def chip_check(blob):
    """would it open the disk now? 'ok', or 'changed' (the computer starts differently), 'other' (another chip, or a cleared one), 'locked', 'none', 'failed'"""
    return _chip('check', blob)[0]


def chip_open(blob, phrase):
    """-> the 64 bytes. A wrong passphrase counts, and after some the chip takes a break"""
    word, out = _chip('open', blob, input=phrase.encode())
    if word != 'ok' or len(out) != KEY:
        raise StickError('chip-' + word, 'the chip does not open it: ' + word)
    return out


def chip_make(phrase):
    """a new key in the chip -> (blob, 64 bytes); it has opened it once already"""
    word, out = _chip('make', input=phrase.encode())
    parts = out.decode('ascii', 'replace').split()
    if word != 'ok' or len(parts) != 2 or len(parts[1]) != 2 * KEY:
        raise StickError('chip-' + (word if word != 'ok' else 'failed'), 'the chip takes no key: ' + word)
    base64.b64decode(parts[0], validate=True)
    key = bytes.fromhex(parts[1])
    if chip_open(parts[0], phrase) != key:
        raise StickError('chip-failed', 'the chip gives back something else')
    return parts[0], key


# ------------------------------------------------------------------------------------------------ the disk
def header(luks):
    """-> {'uuid', 'slots': {number: kind or ''}, 'tokens': {number: json}, 'blobs': {slot: for the chip}} of an encrypted disk"""
    text = _run('cryptsetup', 'luksDump', '--dump-json-metadata', luks).stdout
    d = json.loads(text)
    out = {'uuid': _run('cryptsetup', 'luksUUID', luks).stdout.decode().strip(), 'slots': {int(n): '' for n in d['keyslots']}, 'tokens': {}, 'blobs': {}}
    for n, t in d.get('tokens', {}).items():
        if t.get('type') == 'privos-key' and t.get('kind') in KINDS:
            out['tokens'][int(n)] = t
            for s in t.get('keyslots', []):
                if int(s) in out['slots']:
                    out['slots'][int(s)] = t['kind']
                    if t['kind'] == 'chip':
                        out['blobs'][int(s)] = str(t.get('blob') or '')
    return out


def _secret_file(data):
    fd = os.memfd_create('privos-key', os.MFD_CLOEXEC)
    os.write(fd, data)
    os.set_inheritable(fd, True)
    return fd, '/proc/self/fd/%d' % fd


def _cost(kind):
    """The bytes of a key stick are random: nobody can try them, so nothing has to be slow. What somebody has made up, or has to type, is slow to try."""
    return ['--pbkdf', 'pbkdf2', '--pbkdf-force-iterations', '1000'] if kind == 'stick' else ['--pbkdf', 'argon2id']


def _mark(luks, slot, kind, **more):
    _run('cryptsetup', 'token', 'import', luks, input=json.dumps({'type': 'privos-key', 'keyslots': [str(slot)], 'kind': kind} | more).encode())


def format_disk(luks, kind, first):
    """a new encrypted disk; `first` opens slot 0"""
    _run('cryptsetup', 'luksFormat', '--batch-mode', '--type', 'luks2', *_cost(kind), '--key-file=-', luks, input=first)
    _mark(luks, 0, kind)


def opens(luks, data, slot=None):
    """-> the slot that this opens, or None"""
    r = _run('cryptsetup', 'open', '--test-passphrase', '--verbose', '--key-file=-', *(['--key-slot', str(slot)] if slot is not None else []), luks, input=data, check=False)
    m = re.search(rb'[Kk]ey slot (\d+) unlocked', r.stdout + r.stderr)
    return int(m[1]) if r.returncode == 0 and m else (slot if r.returncode == 0 else None)


def open_disk(luks, name, data):
    _run('cryptsetup', 'open', '--allow-discards', '--key-file=-', luks, name, input=data)


def add(luks, have, kind, new, **more):
    """another way to open the disk -> its slot. have: something that opens it now; more: goes into its token"""
    used = header(luks)['slots']
    slot = next((i for i in range(32) if i not in used), None)
    if slot is None:
        raise StickError('full', 'the disk has no room for another key')
    a, pa = _secret_file(have)
    b, pb = _secret_file(new)
    try:
        r = _run('cryptsetup', 'luksAddKey', '--batch-mode', *_cost(kind), '--key-file', pa, '--new-key-slot', str(slot), luks, pb, fds=(a, b), check=False)
    finally:
        os.close(a)
        os.close(b)
    if r.returncode:
        raise StickError('wrong' if r.returncode == 2 else 'failed', 'cryptsetup luksAddKey: %s' % r.stderr.decode('utf-8', 'replace').strip()[-300:])
    try:
        if opens(luks, new, slot) != slot:
            raise StickError('failed', 'the new key does not open the disk')
        _mark(luks, slot, kind, **more)
    except StickError:
        remove(luks, slot)
        raise
    return slot


def remove(luks, slot):
    """this way of opening the disk is gone; a token without a slot goes with it"""
    if len(header(luks)['slots']) < 2:
        raise StickError('last', 'this is the only key of the disk')
    _run('cryptsetup', 'luksKillSlot', '--batch-mode', luks, str(slot))
    for n, t in header(luks)['tokens'].items():
        if not t.get('keyslots'):
            _run('cryptsetup', 'token', 'remove', '--token-id', str(n), luks, check=False)
