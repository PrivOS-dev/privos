"""Secure Boot with keys that this computer has made itself (docs/INSTALL.md, "Secure Boot").

The UEFI then starts only what one of its certificates has signed. PrivOS puts its own certificate there, and from then on nothing on the way to the question
for the passphrase can be exchanged unnoticed:

    UEFI       --(certificate "db")-->   GRUB, one file with its first menu and its checking key inside
    GRUB       --(OpenPGP signature)-->  the menu, the kernel, the initramfs, the microcode: every file has a FILE.sig next to it
    initramfs  --(a secret on it)-->     the disk that it has opened

The kernel has no signature for the UEFI, and GRUB starts it without asking the UEFI (stage3/grub-2.14-privos.patch). With one it could be started without GRUB, by whoever
has the computer, and be given another initramfs and another command line.

The keys lie on the disk (/var/lib/privos/secureboot, for root only), so whoever can read the disk can sign: this is worth something on an encrypted disk.
A computer whose UEFI is not in setup mode takes no keys.

Nothing is ever signed only because it lies in /boot: somebody may have put it there while the computer was off. Whoever writes a file of the start hands it to
place() or replace(); all of them are signed when it is turned on, and when a person says so. Used by privos-secureboot, privos-update and privos-mkinitramfs."""
import fcntl
import hashlib
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import uuid

ROOT = os.environ.get('PRIVOS_ROOT', '') if os.geteuid() else ''        # (tests, never as root)
KEYS = ROOT + '/var/lib/privos/secureboot'
BOOT = ROOT + '/boot'
ESP = BOOT + '/efi'
VARS = ROOT + '/sys/firmware/efi/efivars'
FRESH = ROOT + '/run/privos/secureboot-new'                            # the UEFI has got the keys since the last start
SBSIGN = '/usr/lib/systemd/systemd-sbsign'
GLOBAL, SECURITY = uuid.UUID('8be4df61-93ca-11d2-aa0d-00e098032b8c'), uuid.UUID('d719b2cb-3d3a-4596-a3bc-dad00e67656f')
X509, PKCS7 = uuid.UUID('a5c059a1-94e4-4aa7-87b5-ab155c2bf072'), uuid.UUID('4aafd29d-68df-49ee-8aa9-347d375665a7')
WHERE = {'PK': GLOBAL, 'KEK': GLOBAL, 'db': SECURITY, 'dbx': SECURITY}
SIGNED = 0x27                                                          # stays, for the start and for the system, and only with a signature that has a date
# what GRUB needs inside its file: it takes no module from the disk any more
MODULES = ('normal configfile memdisk tar part_gpt part_msdos fat ext2 search search_fs_uuid search_label test true echo sleep loadenv linux chain boot '
           'efifwsetup reboot halt minicmd all_video efi_gop efi_uga video video_fb pgp gcry_rsa gcry_sha1 gcry_sha256 gcry_sha512').split()
FILES = re.compile(r'(?:vmlinuz-privos(?:-[0-9]+)?|initramfs-privos(?:-[0-9]+)?\.img|ucode\.img)')
MENUS = {'grub/grub.cfg': 'grub/grub.old.cfg', 'grub/builds.cfg': 'grub/builds.old.cfg'}                               # -> what is read when the first one is not whole
ENTRY = re.compile(rb'''^([ \t]*(?:menuentry|submenu)[ \t]+(?:"(?:[^"\\\n]|\\.)*"|'[^'\n]*'|[^\s{"']+))(?![^\n]*[ \t]--(?:unrestricted|users)\b)''', re.M)
NEWEST = 1798502400                                                    # (2026-12-29. A clock that is wrong shall not make keys that are older than this program)


class Trouble(Exception):
    """what: a word for the settings (they have the sentence), text: the sentence in English"""

    def __init__(self, what, text=''):
        super().__init__(text or what)
        self.what = what


def run(*cmd, data=b'', check=True):
    r = subprocess.run(cmd, input=data, capture_output=True, env={'PATH': '/usr/bin:/usr/sbin', 'LC_ALL': 'C.UTF-8', 'OPENSSL_CONF': '/dev/null', 'HOME': '/'})
    if check and r.returncode:
        raise Trouble('failed', '%s: %s' % (os.path.basename(cmd[0]), (r.stderr or r.stdout).decode('utf-8', 'replace').strip()[-400:]))
    return r


def read(path):
    try:
        with open(path, 'rb') as f:
            return f.read()
    except OSError:
        return b''


def write(path, data, mode=0o644):
    """all of it or nothing, and really on the disk"""
    fd = os.open(path + '.tmp', os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, 'wb') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(path + '.tmp', path)


# ------------------------------------------------------------------------------------------------ DER, only as much as is needed here
def der(data, at=0):
    """-> (kind, first byte of the content, end)"""
    n, body = data[at + 1], at + 2
    if n & 0x80:
        k = n & 0x7f
        n, body = int.from_bytes(data[body:body + k], 'big'), body + k
    return data[at], body, body + n


def inside(data, at=0):
    """the parts of the thing that begins there: [(kind, first byte, content, end)]"""
    _, here, end = der(data, at)
    out = []
    while here < end:
        kind, body, stop = der(data, here)
        out.append((kind, here, body, stop))
        here = stop
    return out


# ------------------------------------------------------------------------------------------------ what the UEFI keeps
def get(name, where=GLOBAL):
    """the value of a variable, or None"""
    data = read('%s/%s-%s' % (VARS, name, where))
    return data[4:] if len(data) >= 4 else None


def put(name, value, where, attributes=SIGNED):
    path = '%s/%s-%s' % (VARS, name, where)
    if os.path.exists(path):                                           # (the kernel protects them against rm -rf)
        fd = os.open(path, os.O_RDONLY)
        try:
            flags = struct.unpack('i', fcntl.ioctl(fd, 0x80086601, b'\0\0\0\0'))[0]                                     # FS_IOC_GETFLAGS
            if flags & 0x10:
                fcntl.ioctl(fd, 0x40086602, struct.pack('i', flags & ~0x10))                                            # FS_IOC_SETFLAGS, without "immutable"
        except OSError:
            pass
        finally:
            os.close(fd)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o644)
        try:
            os.write(fd, struct.pack('<I', attributes) + value)        # (in one piece, or it is refused)
        finally:
            os.close(fd)
    except OSError as e:
        raise Trouble('refused', 'the UEFI does not take "%s": %s' % (name, e.strerror))


def certificates(data):
    """the X.509 certificates of a list of the UEFI: [(owner, der)]; what else is in it is left alone"""
    out, at = [], 0
    while data and at + 28 <= len(data):
        size, head, each = struct.unpack_from('<III', data, at + 16)
        if size < 28 or at + size > len(data) or each < 17:
            break
        if data[at:at + 16] == X509.bytes_le:
            for i in range(at + 28 + head, at + size - each + 1, each):
                out.append((uuid.UUID(bytes_le=data[i:i + 16]), data[i + 16:i + each]))
        at += size
    return out


def listed(certs):
    """-> such a list, for the UEFI"""
    return b''.join(X509.bytes_le + struct.pack('<III', 28 + 16 + len(c), 0, 16 + len(c)) + owner.bytes_le + c for owner, c in certs)


def dated(name, where, value, key, when, attributes=SIGNED):
    """what the UEFI wants to be written: the value, with a signature over its name, the date and itself"""
    t = time.gmtime(when)
    stamp = struct.pack('<HBBBBBBIhBB', t.tm_year, t.tm_mon, t.tm_mday, t.tm_hour, t.tm_min, t.tm_sec, 0, 0, 0, 0, 0)
    text = name.encode('utf-16-le') + where.bytes_le + struct.pack('<I', attributes) + stamp + value
    cms = run('openssl', 'cms', '-sign', '-binary', '-noattr', '-md', 'sha256', '-signer', KEYS + '/%s.crt' % key, '-inkey', KEYS + '/%s.key' % key, '-outform', 'DER', data=text).stdout
    _, _, wrapped, _ = inside(cms)[1]                                  # (the UEFI wants what is inside of the wrapping: SignedData itself)
    signed = cms[wrapped:der(cms, wrapped)[2]]
    return stamp + struct.pack('<IHH', 24 + len(signed), 0x0200, 0x0ef1) + PKCS7.bytes_le + signed + value


# ------------------------------------------------------------------------------------------------ the keys
def pem(path):
    return run('openssl', 'x509', '-in', path, '-outform', 'DER').stdout


def owner():
    """a number under which the certificates of this computer stand in the UEFI; it says nothing"""
    return uuid.UUID(read(KEYS + '/owner').decode().strip())


def made():
    return all(os.path.exists(KEYS + '/' + n) for n in ('owner', 'PK.key', 'PK.crt', 'KEK.key', 'KEK.crt', 'db.key', 'db.crt', 'files.key', 'files.pub'))


def make_keys():
    """new ones, unless there are some: three for the UEFI, one for the files that GRUB reads"""
    if made():
        return
    os.makedirs(KEYS, 0o700, exist_ok=True)
    os.chmod(KEYS, 0o700)
    for name, says in (('PK', 'platform key'), ('KEK', 'key exchange key'), ('db', 'signature key')):
        # (2048: the one size that every UEFI knows. The date of the end does not count there)
        run('openssl', 'req', '-new', '-x509', '-newkey', 'rsa:2048', '-nodes', '-sha256', '-days', '9000', '-config', '/dev/null', '-subj', '/CN=PrivOS on this computer, %s' % says,
            '-addext', 'basicConstraints=critical,CA:FALSE', '-addext', 'keyUsage=digitalSignature', '-keyout', KEYS + '/%s.key' % name, '-out', KEYS + '/%s.crt' % name)
    run('openssl', 'genpkey', '-algorithm', 'RSA', '-pkeyopt', 'rsa_keygen_bits:3072', '-out', KEYS + '/files.key')
    for f in os.listdir(KEYS):
        os.chmod(KEYS + '/' + f, 0o600)
    write(KEYS + '/files.pub', packet(6, key_body(int(time.time()))), 0o600)
    write(KEYS + '/owner', (str(uuid.uuid4()) + '\n').encode(), 0o600)


# ------------------------------------------------------------------------------------------------ OpenPGP (RFC 9580), only what GRUB reads: RSA, version 4, SHA-512
def number(n):
    return struct.pack('>H', n.bit_length()) + n.to_bytes((n.bit_length() + 7) // 8, 'big')


def packet(kind, body):
    return bytes([0x80 | kind << 2 | 1]) + struct.pack('>H', len(body)) + body


def key_body(when):
    spki = run('openssl', 'pkey', '-in', KEYS + '/files.key', '-pubout', '-outform', 'DER').stdout
    _, _, bits, _ = inside(spki)[1]
    n, e = [int.from_bytes(spki[body:end], 'big') for _, _, body, end in inside(spki, bits + 1)]
    return struct.pack('>BIB', 4, when, 1) + number(n) + number(e)


def files_key():
    """-> (n, e, the number of the key)"""
    body = read(KEYS + '/files.pub')[3:]
    bits = struct.unpack('>H', body[6:8])[0]
    end = 8 + (bits + 7) // 8
    return int.from_bytes(body[8:end], 'big'), int.from_bytes(body[end + 2:], 'big'), hashlib.sha1(b'\x99' + struct.pack('>H', len(body)) + body).digest()[-8:]


def digest(path, tail):
    h = hashlib.sha512()
    with open(path, 'rb') as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    h.update(tail + b'\x04\xff' + struct.pack('>I', len(tail)))
    return h.digest()


def sign_file(path):
    """FILE.sig, the signature that GRUB asks for"""
    n, _, ident = files_key()
    dated_ = b'\x05\x02' + struct.pack('>I', int(time.time()))
    head = b'\x04\x00\x01\x0a' + struct.pack('>H', len(dated_)) + dated_                                                # version 4, a file, RSA, SHA-512
    d = digest(path, head)
    made_ = run('openssl', 'pkeyutl', '-sign', '-inkey', KEYS + '/files.key', '-pkeyopt', 'digest:sha512', data=d).stdout
    write(path + '.sig', packet(2, head + b'\x00\x0a\x09\x10' + ident + d[:2] + number(int.from_bytes(made_, 'big'))))


def is_signed(path):
    """does FILE.sig belong to this file and to the key of this computer?"""
    s = read(path + '.sig')
    if len(s) < 40 or s[0] != 0x89 or s[3:7] != b'\x04\x00\x01\x0a':
        return False
    head = s[3:9 + struct.unpack('>H', s[7:9])[0]]
    at = 3 + len(head)
    at += 2 + struct.unpack('>H', s[at:at + 2])[0] + 2
    n, e, _ = files_key()
    want = bytes.fromhex('3051300d060960864801650304020305000440') + digest(path, head)
    size = (n.bit_length() + 7) // 8
    return pow(int.from_bytes(s[at + 2:], 'big'), e, n).to_bytes(size, 'big') == b'\x00\x01' + b'\xff' * (size - 3 - len(want)) + b'\x00' + want


def trusted(name):
    """what the boot loader has read of this menu ('grub/grub.cfg'): the one that is signed, or the one before it -> the text, '' if there is none. Whoever goes on
    writing at a menu takes this: what somebody has put there while the computer was off would get a signature otherwise"""
    for n in (name, MENUS[name]):
        if is_signed(BOOT + '/' + n):
            return read(BOOT + '/' + n).decode('utf-8', 'replace')
    return ''


# ------------------------------------------------------------------------------------------------ programs that the UEFI starts
def has_our_signature(path):
    """is the certificate of this computer in the signatures of this program? (whether they are right is for the UEFI to say)"""
    data = read(path)
    if data[:2] != b'MZ':
        return False
    pe = struct.unpack_from('<I', data, 0x3c)[0]
    at, size = struct.unpack_from('<II', data, pe + 24 + (112 if data[pe + 24:pe + 26] == b'\x0b\x02' else 96) + 4 * 8)
    return size > 0 and pem(KEYS + '/db.crt') in data[at:at + size]


def sign_program(path):
    """a boot loader gets the signature that the UEFI looks for"""
    with tempfile.TemporaryDirectory(prefix='privos-secureboot-') as d:                                                 # (not next to it: /boot is small)
        run(SBSIGN, 'sign', '--private-key=' + KEYS + '/db.key', '--certificate=' + KEYS + '/db.crt', '--output=' + d + '/signed', path)
        data = read(d + '/signed')
    if not data:
        raise Trouble('failed', 'systemd-sbsign has written nothing')
    write(path, data)


# ------------------------------------------------------------------------------------------------ the files of the start
def boot_files():
    names = sorted(n for n in os.listdir(BOOT) if FILES.fullmatch(n)) if os.path.isdir(BOOT) else []
    return names + [n for pair in MENUS.items() for n in pair if os.path.exists(BOOT + '/' + n)]


def startable(menu):
    """Without its command line (--disable-cli) GRUB also has no question for a name and a password any more, and starts only entries that say they need none:
    those of an older PrivOS, or made by hand, do not. One that somebody has given --users stays as it is"""
    return ENTRY.sub(rb'\1 --unrestricted', menu)


def sign():
    """signs all of them as they are now -> the names of those that had no signature, or a wrong one"""
    done = []
    for name in boot_files():
        path = BOOT + '/' + name
        if name in MENUS and startable(read(path)) != read(path):
            place(path, read(path))
            done.append(name)
        if not is_signed(path):
            sign_file(path)
            done.append(name)
    for folder in (BOOT, BOOT + '/grub'):
        for n in os.listdir(folder):
            if n.endswith('.sig') and not os.path.exists(folder + '/' + n[:-4]):
                os.unlink(folder + '/' + n)
    os.sync()
    return done


def unsigned():
    """what the boot loader would refuse now"""
    return [n for n in boot_files() if not is_signed(BOOT + '/' + n)] if made() else []


def replace(tmp, path):
    """tmp, just written by this system, becomes path. The power may go at any moment: there is always something that starts"""
    if not made():
        return os.replace(tmp, path)
    sign_file(tmp)
    before = MENUS.get(os.path.relpath(path, BOOT))
    if before and os.path.exists(path) and is_signed(path):
        for end in ('', '.sig'):
            write(BOOT + '/' + before + end, read(path + end))
    elif os.path.basename(path) == 'ucode.img' and os.path.exists(path):
        os.unlink(path)                                                # (without it the computer starts, with a wrong signature it would not)
    os.replace(tmp + '.sig', path + '.sig')
    os.replace(tmp, path)
    d = os.open(os.path.dirname(path), os.O_RDONLY)
    os.fsync(d)
    os.close(d)


def place(path, data):
    """a menu with this in it"""
    data = data if isinstance(data, bytes) else data.encode()
    write(path + '.new', startable(data) if made() else data)
    replace(path + '.new', path)


# ------------------------------------------------------------------------------------------------ the boot loader
def mark():
    """by this the initramfs knows the disk that it has opened (stage2/initramfs-init): a secret on it, of which the signed GRUB has the SHA-256. Somebody could give this computer
    another disk with the same names and a passphrase or a stick of theirs. What is on it would run here, and could imitate the question for your passphrase"""
    if not read(KEYS + '/disk'):
        write(KEYS + '/disk', os.urandom(32).hex().encode() + b'\n', 0o600)
    return hashlib.sha256(read(KEYS + '/disk')).hexdigest()


def early_menu():
    """the menu inside of the signed GRUB: it only finds the real one"""
    where = run('grub-probe', '--target=fs_uuid', BOOT + '/grub').stdout.decode().strip()
    folder = run('grub-mkrelpath', BOOT + '/grub').stdout.decode().strip()
    if not re.fullmatch(r'[0-9A-Fa-f-]{8,40}', where) or not re.fullmatch(r'[A-Za-z0-9._/@+-]+', folder):
        raise Trouble('failed', 'where /boot is cannot be told')
    return ('''# PrivOS with Secure Boot: this menu is inside of the signed GRUB. It reads nothing from the disk that has no signature of this computer.
set check_signatures=enforce
export check_signatures
if [ "${lockdown}" = y ]; then
    # Secure Boot is on: the first program gives nobody a shell, and starts only the disk with this secret (its SHA-256)
    set privos_locked=privos.locked=%s
    export privos_locked
fi
search --no-floppy --fs-uuid --set=root %s
set prefix=($root)%s
export prefix
if [ -s "${prefix}/grub.cfg" ]; then configfile "${prefix}/grub.cfg"; fi
if [ -s "${prefix}/grub.old.cfg" ]; then configfile "${prefix}/grub.old.cfg"; fi
set timeout=-1
menuentry "PrivOS does not start: the files for its start are damaged, or somebody has changed them." --unrestricted { true }
if [ "${lockdown}" != y ]; then
    # Secure Boot is switched off, so somebody else could have exchanged this program as well: whoever is here may start without the check, too
    menuentry "Start it all the same (Secure Boot is switched off)" --unrestricted {
        set check_signatures=no
        configfile "${prefix}/grub.cfg"
    }
fi
menuentry "UEFI firmware settings" --unrestricted { fwsetup }
menuentry "Switch off" --unrestricted { halt }
''' % (mark(), where, folder)).encode()


def modules():
    """by this one can tell that the GRUB of this system is another one now"""
    h = hashlib.sha256()
    for m in ['kernel.img'] + [m + '.mod' for m in MODULES]:
        h.update(read('%s/usr/lib/grub/x86_64-efi/%s' % (ROOT, m)))
    return h.hexdigest()


def esp():
    """the EFI partition is where it belongs"""
    if not os.path.ismount(ESP):
        run('mount', ESP, check=False)
    if not os.path.isdir(ESP + '/EFI/PrivOS'):
        raise Trouble('esp', 'the EFI partition is not there, or PrivOS is not on it')


def build_loader():
    """GRUB as one signed file -> its bytes"""
    with tempfile.TemporaryDirectory(prefix='privos-secureboot-') as d:
        os.makedirs(d + '/boot/grub')
        write(d + '/boot/grub/grub.cfg', early_menu())
        run('tar', '-C', d, '--owner=0', '--group=0', '--mtime=@0', '-cf', d + '/m.tar', 'boot')
        run('grub-mkimage', '-O', 'x86_64-efi', '-d', ROOT + '/usr/lib/grub/x86_64-efi', '-o', d + '/grub.efi', '-m', d + '/m.tar', '-p', '(memdisk)/boot/grub', '-k', KEYS + '/files.pub',
            '--disable-shim-lock', '--disable-cli', *MODULES)
        sign_program(d + '/grub.efi')
        return read(d + '/grub.efi')


def loader(plain=False):
    """puts the signed GRUB where the UEFI looks for it (plain: the one that was there before)"""
    esp()
    mine, fallback, kept = ESP + '/EFI/PrivOS/grubx64.efi', ESP + '/EFI/BOOT/BOOTX64.EFI', KEYS + '/grubx64.efi.before'
    was = read(mine)
    if plain:
        new = read(kept)
        if not new:
            raise Trouble('failed', 'the boot loader from before is not there')
    else:
        new = build_loader()
        if not has_our_signature(mine):
            write(kept, was, 0o600)
    if read(fallback) == was:                                          # (of another system on the same partition: it stays)
        write(fallback, new)
    write(mine, new)
    os.sync()
    if not plain:
        write(KEYS + '/grub.modules', (modules() + '\n').encode(), 0o600)


# ------------------------------------------------------------------------------------------------ the whole
def flag(name):
    v = get(name)
    return bool(v) and v[0] == 1


def ours_in_db():
    if not made():
        return False
    mine = pem(KEYS + '/db.crt')
    return any(c == mine for _, c in certificates(get('db', SECURITY) or b''))


def factory(name):
    """the certificates that the computer came with: what is in there now, and what it keeps for "factory defaults" """
    out = []
    mine = [pem(KEYS + '/%s.crt' % n) for n in ('PK', 'KEK', 'db')] if made() else []
    for data in (get(name, WHERE[name]), get(name + 'Default')):
        for o, c in certificates(data or b''):
            if c not in mine and all(c != x for _, x in out):
                out.append((o, c))
    return out


def encrypted():
    """is the disk that this system runs from?"""
    dev = os.stat(ROOT + '/').st_dev
    return read('/sys/dev/block/%d:%d/dm/uuid' % (os.major(dev), os.minor(dev))).startswith(b'CRYPT-')


def state():
    uefi = read(ROOT + '/sys/firmware/efi/fw_platform_size').strip() == b'64' and get('SetupMode') is not None
    s = {'uefi': uefi, 'made': made(), 'encrypted': encrypted()}
    if uefi:
        can = (get('OsIndicationsSupported') or b'').ljust(8, b'\0')
        s |= {'on': flag('SecureBoot'), 'setup': flag('SetupMode'), 'mine': ours_in_db(), 'signed': made() and has_our_signature(ESP + '/EFI/PrivOS/grubx64.efi'), 'menu': bool(can[0] & 1),
              'old': made() and read(KEYS + '/grub.modules').decode().strip() != modules(), 'fresh': os.path.exists(FRESH), 'unsigned': unsigned()}
        if s['setup']:
            s['factory'] = len(factory('db'))
    return s


def later():
    """the date for the UEFI: now, but in any case after the last one. Clocks are wrong sometimes, and it refuses what is older"""
    last = read(KEYS + '/date').decode().strip()
    now = max(int(time.time()), NEWEST, int(last) + 1 if last.isdigit() else 0)
    write(KEYS + '/date', b'%d\n' % now, 0o600)
    return now


def turn_on(foreign=True):
    """makes keys, signs what is on the disk, and gives the certificates to the UEFI. foreign: those of the factory stay (Windows, the firmware of graphics cards)"""
    s = state()
    if not s['uefi']:
        raise Trouble('bios', 'this computer was not started by a 64-bit UEFI')
    if not s['setup']:
        raise Trouble('setup', 'the UEFI is not in setup mode: it takes no new keys')
    esp()
    make_keys()
    sign()
    loader()
    now = later()
    me = owner()
    for name, by in (('db', 'KEK'), ('KEK', 'PK'), ('PK', 'PK')):       # the platform key is the last one: with it the setup mode ends
        certs = [(me, pem(KEYS + '/%s.crt' % name))] + (factory(name) if foreign and name != 'PK' else [])
        put(name, dated(name, WHERE[name], listed(certs), by, now), WHERE[name])
        if name == 'db' and get('dbx', SECURITY) is None and get('dbxDefault'):                                         # what the factory has called back stays called back
            put('dbx', dated('dbx', SECURITY, get('dbxDefault'), 'KEK', now), SECURITY)
    if flag('SetupMode') or not ours_in_db():
        raise Trouble('refused', 'the UEFI has not kept the keys')
    os.makedirs(os.path.dirname(FRESH), exist_ok=True)
    write(FRESH, b'')                                                  # (it counts from the next start on)


def turn_off():
    """the plain boot loader again; and when the UEFI has our platform key, it goes back to setup mode"""
    if not made():
        raise Trouble('failed', 'there are no keys')
    if get('SetupMode') is not None and not flag('SetupMode') and any(c == pem(KEYS + '/PK.crt') for _, c in certificates(get('PK') or b'')):
        put('PK', dated('PK', GLOBAL, b'', 'PK', later()), GLOBAL)
    loader(plain=True)
    for folder in (BOOT, BOOT + '/grub'):
        for n in os.listdir(folder):
            if n.endswith('.sig') or 'grub/' + n in MENUS.values() and folder != BOOT:
                os.unlink(folder + '/' + n)
    shutil.rmtree(KEYS)
    if os.path.exists(FRESH):
        os.unlink(FRESH)
    os.sync()


def to_the_menu():
    """the next start goes into the menu of the UEFI"""
    can, now = [(get(n) or b'').ljust(8, b'\0')[:8] for n in ('OsIndicationsSupported', 'OsIndications')]
    if not can[0] & 1:
        raise Trouble('menu', 'this UEFI cannot be told to open its menu')
    put('OsIndications', bytes([now[0] | 1]) + now[1:], GLOBAL, 0x7)
