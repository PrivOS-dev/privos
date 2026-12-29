#!/usr/bin/python3 -I
"""PrivOS installer, backend: copies the running system to a disk and makes that disk bootable.

The screens of the start menu (branding/ui/install_ui.py) and the command `privos-install` both use this module:

    privos-install list                    disks, partitions and free space as JSON
    privos-install describe PLAN|-         what the plan would do, in words (JSON list of lines, or {"error": ...})
    privos-install apply PLAN|-            do it; progress as JSON lines on stdout ("-" = the plan comes on stdin: it holds
                                           the passwords, so the screens never write it to a file)

A plan:

    {"disk": "/dev/sda",                              the disk that gets the boot loader (and the new partitions)
     "layout": "wipe" | "free" | "manual",            wipe: the whole disk is erased and partitioned
                                                      free: the biggest free area of a GPT disk; the other partitions stay
                                                      manual: partitions the user made before ("manual" below)
     "encrypt": false, "passphrase": "",              LUKS2 around the root partition (+ an unencrypted /boot partition)
     "unlock": "phrase" | "stick" | "both",           what opens it at the start: the passphrase, a key stick, or both together (docs/INSTALL.md)
     "stick": {"path": "/dev/sdb", "erase": false},   the key stick; erase: it is set up anew (else the key goes into the gap before the first partition)
     "code": "k7mf-...",                              with a key stick: the emergency code (stick.new_code()), the way in without it
     "swap_mib": 0,                                   a swap partition (zram swap is always there; 0 = none)
     "manual": {"root": "/dev/sda3", "esp": "/dev/sda2", "boot": null, "home": null, "swap": null,
                "format": ["root"]},                  which of them get a new file system (an EFI partition shared with another
                                                      system is NOT formatted)
     "hostname": "privos", "language": "en" | "de", "keymap": "us" (console), "kb_layout": "us", "kb_variant": "",
     "timezone": "UTC", "root_password": "...", "user_password": "...",
     "firmware": "auto" | "uefi" | "bios"}            which boot loader MUST work (auto = how this computer started)

Nothing here asks questions or prints anything but JSON lines: that makes every path testable without a screen."""
import fcntl
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import uuid

for _d in (os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'keystick'),):       # /usr/lib/privos/keystick, or next to this folder in the source tree
    if os.path.isdir(_d) and _d not in sys.path:
        sys.path.insert(0, _d)
import stick

GUID_BIOS = '21686148-6449-6E6F-744E-656564454649'
GUID_ESP = 'C12A7328-F81F-11D2-BA4B-00A0C93EC93B'
GUID_LINUX = '0FC63DAF-8483-4772-8E79-3D69D8477DE4'
GUID_SWAP = '0657FD6D-A4AB-43C4-84E5-0933C84B4F4F'
MIB = 1 << 20
GIB = 1 << 30
TARGET = '/mnt/target'
ISO = '/run/initramfs/privos'                 # this PrivOS was started from the ISO (iso/init): medium/ the ISO, stick/ the stick with the ISO as a file, system/ the files of PrivOS, live/ what is different on the ISO
LIVE_MARK = '/etc/privos/live'                # there: this system can install itself; on the ISO it says how many bytes that are
SHARE = '/usr/lib/privos/install'
MIN_DISK_GIB = 10            # the system itself is about 6 GB
MIN_ROOT_GIB = 8

# What is NOT copied from the running system: the kernel's virtual file systems, and the live system's own history
# (logs, the owner's files, host keys, the machine id). Everything else under / is copied.
EXCLUDES = ['./proc/*', './sys/*', './dev/*', './run/*', './tmp/*', './mnt/*', './media/*', './lost+found',
            './home/*', './root/*', './var/log/*', './var/tmp/*', './var/cache/*',
            './var/lib/systemd/random-seed', './var/lib/privos/start-last', './var/lib/privos/keys.json', './var/lib/privos/keystick.json', './var/lib/privos/secureboot', './var/lib/privos/spoof-trying', './var/lib/privos-update/*', './var/lib/privos-zen/*',
            './etc/machine-id', './etc/ssh/ssh_host_*', './etc/privos/growfs', './etc/privos/live', './etc/issue.d/50-privos-install.issue',
            './boot/efi/*', './boot/*.sig', './boot/grub/*.old.cfg', './.privos-*']                       # (*.sig: Secure Boot of this computer; .privos-*: another version, see privos-update)
# files under /var/log that other parts of the system expect to exist (made empty, with the live system's owner and mode)
EMPTY_LOGS = ['var/log/wtmp', 'var/log/btmp', 'var/log/lastlog', 'var/log/faillog']
EMPTY_DIRS = ['var/log/journal', 'var/cache', 'var/tmp']


class InstallError(Exception):
    pass


def say(event, **kw):
    print(json.dumps(dict(event=event, **kw)), flush=True)


def run(*cmd, input=None, check=True, timeout=None):
    try:
        r = subprocess.run(cmd, input=input, text=True, capture_output=True, timeout=timeout)
    except FileNotFoundError:
        if check:
            raise InstallError('%s is not installed in this image' % cmd[0])
        return subprocess.CompletedProcess(cmd, 127, '', '%s: not found' % cmd[0])
    if check and r.returncode != 0:
        raise InstallError('%s failed (%d): %s' % (' '.join(cmd[:3]), r.returncode, (r.stderr or r.stdout).strip()[-600:]))
    return r


def have(tool):
    return any(os.access(os.path.join(d, tool), os.X_OK) for d in ('/usr/bin', '/usr/sbin', '/bin', '/sbin'))


def truthy(v):
    return v is True or str(v).lower() in ('1', 'true')


def gib(b):
    return '%.1f GiB' % (b / GIB)


# ------------------------------------------------------------------------------------------------ what is there
def firmware_type():
    return 'uefi' if os.path.isdir('/sys/firmware/efi') else 'bios'


def sector_size(dev):
    try:
        return int(open('/sys/class/block/%s/queue/logical_block_size' % os.path.basename(dev)).read())
    except OSError:
        return 512


def make_fat32(dev, label='PRIVOS-ESP'):
    """An empty FAT32 file system, written here because dosfstools is not part of the image (the EFI system partition needs one).
    Layout as in the specification: 32 reserved sectors (boot sector, FSInfo, their backups at 6 and 7), two FATs, the root directory
    in cluster 2. Used only when /usr/sbin/mkfs.fat is missing; `dev` may also be a plain file (tests)."""
    ss = sector_size(dev)
    fd = os.open(dev, os.O_RDWR)
    try:
        size = os.lseek(fd, 0, os.SEEK_END)
        total = size // ss
        try:
            hidden = int(open('/sys/class/block/%s/start' % os.path.basename(dev)).read()) * 512 // ss
        except (OSError, ValueError):
            hidden = 0
        rsvd, nfats = 32, 2
        spc = max(1, (4096 if size <= 8 * GIB else 8192 if size <= 16 * GIB else 16384 if size <= 32 * GIB else 32768) // ss)    # (clusters as everybody makes them)
        while True:
            fatsz = 1
            for _ in range(10):
                clusters = (total - rsvd - nfats * fatsz) // spc
                need = ((clusters + 2) * 4 + ss - 1) // ss
                if need == fatsz:
                    break
                fatsz = need
            clusters = (total - rsvd - nfats * fatsz) // spc
            if clusters >= 65525 or spc == 1:
                break
            spc //= 2
        if clusters < 65525:
            raise InstallError('%s is too small for FAT32 (%s)' % (dev, gib(size)))
        if clusters > 0x0FFFFFF0:
            raise InstallError('%s is too big for this formatter (%s)' % (dev, gib(size)))
        vol_id = int.from_bytes(os.urandom(4), 'little')
        lab = label.upper().encode('ascii', 'replace')[:11].ljust(11, b' ')
        bs = bytearray(ss)
        bs[0:3] = b'\xeb\x58\x90'
        bs[3:11] = b'PRIVOS  '
        struct.pack_into('<HBHBHHBHHHLL', bs, 11, ss, spc, rsvd, nfats, 0, 0, 0xF8, 0, 63, 255, hidden, total)
        struct.pack_into('<LHHLHH12sBBBL11s8s', bs, 36, fatsz, 0, 0, 2, 1, 6, bytes(12), 0x80, 0, 0x29, vol_id, lab, b'FAT32   ')
        msg = b'Not a bootable disk. Insert a system disk and press a key.\r\n\0'
        tail = bytes([0xfc, 0xac, 0x84, 0xc0, 0x74, 0x06, 0xb4, 0x0e, 0xcd, 0x10, 0xeb, 0xf5, 0xf4, 0xeb, 0xfd])    # cld; print the message; halt
        code = bytes([0xfa, 0x31, 0xc0, 0x8e, 0xd8, 0xbe]) + struct.pack('<H', 0x7c00 + 90 + 8 + len(tail)) + tail      # cli; ds=0; si=message
        bs[90:90 + len(code) + len(msg)] = code + msg
        bs[510:512] = b'\x55\xaa'
        info = bytearray(ss)
        struct.pack_into('<L', info, 0, 0x41615252)
        struct.pack_into('<L', info, 484, 0x61417272)
        struct.pack_into('<LL', info, 488, clusters - 1, 3)                      # free clusters, where to look next
        struct.pack_into('<L', info, 508, 0xAA550000)
        fat0 = bytearray(ss)
        struct.pack_into('<LLL', fat0, 0, 0x0FFFFFF8, 0x0FFFFFFF, 0x0FFFFFFF)   # media, end marker, the root directory (cluster 2)
        zeros = bytes(1 << 20)
        for sector, data in ((0, bs), (1, info), (6, bs), (7, info)):
            os.pwrite(fd, bytes(data), sector * ss)
        data_start = rsvd + nfats * fatsz
        for f in range(nfats):                                                      # clear both FATs and the root directory cluster, then the first FAT sector
            start, end = (rsvd + f * fatsz) * ss, (rsvd + f * fatsz + fatsz) * ss
            for pos in range(start, end, len(zeros)):
                os.pwrite(fd, zeros[:min(len(zeros), end - pos)], pos)
            os.pwrite(fd, bytes(fat0), start)
        root = bytearray(spc * ss)
        root[0:11] = lab
        root[11] = 0x08                                                              # volume label entry
        os.pwrite(fd, bytes(root), data_start * ss)
        os.fsync(fd)
    finally:
        os.close(fd)


def _walk(node):
    yield node
    for c in node.get('children') or []:
        yield from _walk(c)


def sfdisk_table(disk):
    """The partition table as sfdisk sees it, or None when the disk has none."""
    r = run('sfdisk', '-J', disk, check=False)
    if r.returncode != 0 or not r.stdout.strip():
        return None
    return json.loads(r.stdout)['partitiontable']


def free_regions(disk):
    """[(first_sector, last_sector)] of free space of at least 1 MiB, starts aligned to 1 MiB. GPT or empty disks only."""
    ss = sector_size(disk)
    per_mib = MIB // ss
    total = int(open('/sys/class/block/%s/size' % os.path.basename(disk)).read()) * 512 // ss
    t = sfdisk_table(disk)
    if t is None:
        first, last, parts = per_mib, total - 34 - 1, []
    elif t.get('label') != 'gpt':
        return []
    else:
        first, last, parts = int(t.get('firstlba', per_mib)), int(t.get('lastlba', total - 34)), t.get('partitions', [])
    gaps, cur = [], first
    for s, e in sorted((int(p['start']), int(p['start']) + int(p['size']) - 1) for p in parts):
        if s > cur:
            gaps.append((cur, s - 1))
        cur = max(cur, e + 1)
    if last >= cur:
        gaps.append((cur, last))
    res = []
    for a, b in gaps:
        a = -(-a // per_mib) * per_mib
        b = ((b + 1) // per_mib) * per_mib - 1                     # end on a MiB boundary too
        if b - a + 1 >= per_mib:
            res.append((a, b))
    return res


def list_disks():
    """-> [{path, model, size, tran, removable, readonly, live, mounted, pttype, sector_size,
            partitions: [{path, size, fstype, label, uuid, parttype, partlabel, number, start, mounts}],
            free: [{start, end, size}]}]"""
    cols = 'NAME,PATH,SIZE,TYPE,MODEL,TRAN,RM,RO,PTTYPE,FSTYPE,LABEL,UUID,PARTTYPE,PARTLABEL,PARTN,START,MOUNTPOINTS'
    out = []
    for d in json.loads(run('lsblk', '-J', '-b', '-p', '-o', cols).stdout)['blockdevices']:
        if d['type'] != 'disk' or re.match(r'/dev/(zram|ram|loop|nbd|fd|sr)', d['path']):
            continue
        mounts = [m for n in _walk(d) for m in (n.get('mountpoints') or []) if m]
        parts = []
        for c in d.get('children') or []:
            if c.get('type') != 'part':
                continue
            parts.append({'path': c['path'], 'size': int(c['size']), 'fstype': c.get('fstype'), 'label': c.get('label'),
                          'uuid': c.get('uuid'), 'parttype': (c.get('parttype') or '').upper(), 'partlabel': c.get('partlabel'),
                          'number': int(c['partn']) if c.get('partn') else None, 'start': int(c['start']) if c.get('start') else None,
                          'mounts': [m for m in (c.get('mountpoints') or []) if m]})
        ss = sector_size(d['path'])
        free = [{'start': a, 'end': b, 'size': (b - a + 1) * ss} for a, b in free_regions(d['path'])]
        out.append({'path': d['path'], 'model': (d.get('model') or '').strip(), 'size': int(d['size']), 'tran': d.get('tran'),
                    'removable': truthy(d.get('rm')), 'readonly': truthy(d.get('ro')), 'pttype': d.get('pttype'),
                    'live': any(m in ('/', '/boot', '/boot/efi', ISO + '/medium', ISO + '/stick') for m in mounts),
                    'mounted': bool(mounts), 'partitions': parts, 'free': free, 'sector_size': ss})
    return out


def stick_state(d):
    """Can this disk be the key stick? -> None (it is no stick), or {"why": '' = yes, and what is on it stays | why it can only be one after everything on it was erased:
    'empty', 'whole', 'early', 'taken' (stick.why_not_keep) | why it cannot be one: 'live', 'mounted', 'readonly', 'small', 'error',
    "boots": a computer can be started from it}"""
    if not stick.usable(d):
        return None
    out = {'why': 'live' if d['live'] else 'mounted' if d['mounted'] else 'readonly' if d['readonly'] else '', 'boots': stick.starts_computers(d)}
    if not out['why']:
        try:
            out['why'] = stick.why_not_keep(d['path'])
        except stick.StickError as e:
            out['why'] = e.what
        except OSError:
            out['why'] = 'error'
    return out


STICK_ERASE = ('empty', 'whole', 'early', 'taken')         # ... a stick that has to be erased first


def disk_by_path(path, disks=None):
    for d in disks if disks is not None else list_disks():
        if d['path'] == path:
            return d
    raise InstallError('disk %s not found' % path)


def find_partition(dev, disks=None):
    for d in disks if disks is not None else list_disks():
        for q in d['partitions']:
            if q['path'] == dev:
                return d, q
    return None, None


# ------------------------------------------------------------------------------------------------ the plan
def normalize(plan):
    p = dict(plan)
    p.setdefault('layout', 'wipe'); p.setdefault('encrypt', False); p.setdefault('swap_mib', 0)
    p.setdefault('hostname', 'privos'); p.setdefault('language', 'en'); p.setdefault('keymap', 'us')
    p.setdefault('kb_layout', 'us'); p.setdefault('kb_variant', ''); p.setdefault('timezone', 'UTC')
    p.setdefault('firmware', 'auto'); p.setdefault('manual', {}); p.setdefault('passphrase', '')
    p.setdefault('unlock', 'phrase'); p.setdefault('stick', {}); p.setdefault('code', '')
    if p['firmware'] == 'auto':
        p['firmware'] = firmware_type()
    return p


def build_layout(p):
    """The partitions the installer creates (empty for "manual"): [{role, mib or None (= the rest), type, name}]."""
    if p['layout'] == 'manual':
        return []
    d = disk_by_path(p['disk'])
    free = p['layout'] == 'free'
    out = []
    if p['layout'] == 'wipe' or p['firmware'] == 'bios':
        if not (free and any(q['parttype'] == GUID_BIOS for q in d['partitions'])):
            out.append({'role': 'bios', 'mib': 1, 'type': GUID_BIOS, 'name': 'BIOS boot'})
    if p['layout'] == 'wipe' or p['firmware'] == 'uefi':
        if not (free and any(q['parttype'] == GUID_ESP for q in d['partitions'])):       # an ESP that is there is shared
            out.append({'role': 'esp', 'mib': 512, 'type': GUID_ESP, 'name': 'EFI system'})
    if p['encrypt']:
        out.append({'role': 'boot', 'mib': 1024, 'type': GUID_LINUX, 'name': 'PrivOS boot'})
    if p['swap_mib']:
        out.append({'role': 'swap', 'mib': int(p['swap_mib']), 'type': GUID_SWAP, 'name': 'PrivOS swap'})
    out.append({'role': 'root', 'mib': None, 'type': GUID_LINUX, 'name': 'PrivOS encrypted' if p['encrypt'] else 'PrivOS'})
    return out


def keymap_exists(name):
    for _dp, _dn, fn in os.walk('/usr/share/keymaps'):
        if name + '.map.gz' in fn or name + '.map' in fn:
            return True
    return False


def check_plan(p):
    """Raises InstallError when the plan cannot work. Looks at the disks as they are right now."""
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]{0,62}', p['hostname']):
        raise InstallError('the host name may only have letters, digits and hyphens')
    tz = p['timezone']
    if '..' in tz or not re.fullmatch(r'[A-Za-z0-9_+/-]+', tz) or not os.path.isfile('/usr/share/zoneinfo/' + tz):
        raise InstallError('unknown time zone %s' % tz)
    if p['language'] not in ('en', 'de'):
        raise InstallError('unknown language')
    for k, who in (('root_password', 'root'), ('user_password', 'user')):
        if len(p.get(k) or '') < 6:
            raise InstallError('the password of %s needs at least 6 characters' % who)
    if not re.fullmatch(r'[a-z0-9_]{2,10}', p['kb_layout']) or not re.fullmatch(r'[a-z0-9_]*', p['kb_variant']):
        raise InstallError('unknown keyboard layout')
    if not re.fullmatch(r'[A-Za-z0-9_.-]+', p['keymap']) or not keymap_exists(p['keymap']):
        raise InstallError('unknown console keymap %s' % p['keymap'])
    if p['encrypt']:
        if not have('cryptsetup'):
            raise InstallError('disk encryption needs cryptsetup, which this image does not have')
        if p['unlock'] not in ('phrase', 'stick', 'both'):
            raise InstallError('unknown way to open the disk %s' % p['unlock'])
        if p['unlock'] != 'stick' and len(p.get('passphrase') or '') < 8:
            raise InstallError('the disk passphrase needs at least 8 characters')
        if p['layout'] == 'manual':
            raise InstallError('encryption is only offered together with automatic partitioning')
        if p['swap_mib']:
            raise InstallError('a swap partition would stay unencrypted and leak what the memory held: with encryption only zram swap is used')
    if p['swap_mib'] and not (0 < int(p['swap_mib']) <= 65536):
        raise InstallError('the swap size is not reasonable')
    disks = list_disks()
    d = disk_by_path(p['disk'], disks)
    if d['readonly']:
        raise InstallError('%s is read-only' % p['disk'])
    if d['live']:
        raise InstallError('%s holds the system you are running now (the installation medium)' % p['disk'])
    if p['encrypt'] and p['unlock'] != 'phrase':
        check_stick(p, disks)
    if p['layout'] == 'wipe':
        if d['mounted']:
            raise InstallError('%s has mounted partitions: unmount them first' % p['disk'])
        if d['size'] < MIN_DISK_GIB * GIB:
            raise InstallError('%s is too small: at least %d GiB are needed' % (p['disk'], MIN_DISK_GIB))
    elif p['layout'] == 'free':
        if d['pttype'] not in ('gpt', None) and d['partitions']:
            raise InstallError('"use the free space" needs a GPT disk; this one has a %s partition table - use manual partitioning' % d['pttype'])
        big = max([r['size'] for r in d['free']] or [0])
        need = MIN_ROOT_GIB * GIB + sum((x['mib'] or 0) for x in build_layout(p)) * MIB
        if big < need:
            raise InstallError('no free area of at least %s on %s (the biggest is %s)' % (gib(need), p['disk'], gib(big)))
    elif p['layout'] == 'manual':
        m = p['manual']
        if not m.get('root'):
            raise InstallError('choose the root partition')
        used = {}
        for role in ('root', 'esp', 'boot', 'home', 'swap'):
            dev = m.get(role)
            if not dev:
                continue
            pd, q = find_partition(dev, disks)
            if q is None:
                raise InstallError('%s (%s) is not a partition on this computer' % (dev, role))
            if dev in used:
                raise InstallError('%s is used twice (%s and %s)' % (dev, used[dev], role))
            used[dev] = role
            if pd['live'] or any(x for x in q['mounts'] if x in ('/', '/boot', '/boot/efi')):
                raise InstallError('%s holds the running system' % dev)
            if q['mounts'] and role != 'swap':
                raise InstallError('%s is mounted (%s): unmount it first' % (dev, q['mounts'][0]))
            fmt = m.get('format', [])
            if role == 'root' and q['size'] < MIN_ROOT_GIB * GIB and role in fmt:
                raise InstallError('the root partition is too small: at least %d GiB are needed' % MIN_ROOT_GIB)
            if role == 'esp' and role not in fmt and q['fstype'] != 'vfat':
                raise InstallError('%s is not FAT32: format it or pick another EFI partition' % dev)
            if role in ('root', 'boot', 'home') and role not in fmt and q['fstype'] not in ('ext4', 'ext3', 'ext2'):
                raise InstallError('%s has no ext4 file system: format it (it is %s)' % (dev, q['fstype'] or 'empty'))
        if p['firmware'] == 'uefi' and not m.get('esp'):
            raise InstallError('this computer starts in UEFI mode: choose an EFI system partition')
        rd, _ = find_partition(m['root'], disks)
        bd, _ = find_partition(m.get('boot') or m['root'], disks)
        if p['disk'] not in (rd['path'], bd['path']):
            raise InstallError('the boot loader disk must be the disk of the root (or boot) partition')
    else:
        raise InstallError('unknown layout %s' % p['layout'])
    for tool in ('tar', 'sfdisk', 'wipefs', 'mkfs.ext4', 'grub-install', 'chpasswd', 'blkid', 'mount', 'umount', 'chroot'):
        if not have(tool):
            raise InstallError('%s is missing in this image' % tool)
    return disks


def check_stick(p, disks):
    if stick.clean_code(p['code']) != p['code'] or not p['code']:
        raise InstallError('the emergency code is missing')
    path = (p['stick'] or {}).get('path')
    s = disk_by_path(path, disks) if path else None
    state = stick_state(s) if s else None
    if not state:
        raise InstallError('choose the USB stick that will be the key')
    if path == p['disk']:
        raise InstallError('the key stick cannot be the disk PrivOS is installed on')
    if state['why'] and state['why'] not in STICK_ERASE:
        raise InstallError({'live': '%s holds the system you are running now: take another stick as the key', 'mounted': 'something on the stick %s is in use: unmount it first',
                            'readonly': 'the stick %s is read-only', 'small': 'the stick %s is too small'}.get(state['why'], 'the stick %s cannot be read') % path)
    if state['why'] and not p['stick'].get('erase'):
        raise InstallError('the key has no room next to what is on %s: the stick has to be erased, or take another one' % path)


def describe(plan):
    """The plan in words: what will be erased, created, formatted and installed."""
    p = normalize(plan)
    disks = check_plan(p)
    d = disk_by_path(p['disk'], disks)
    lines = []
    name = '%s (%s%s)' % (d['path'], gib(d['size']), ', ' + d['model'] if d['model'] else '')
    if p['layout'] == 'wipe':
        lines.append('ERASE the whole disk %s' % name)
        if d['partitions']:
            lines.append('   there is now on it: ' + ', '.join(
                '%s %s%s' % (os.path.basename(q['path']), q['fstype'] or '?', ' "%s"' % q['label'] if q['label'] else '') for q in d['partitions']))
    elif p['layout'] == 'free':
        big = max(d['free'], key=lambda r: r['size'])
        lines.append('Use %s of free space on %s; the partitions that are there stay as they are' % (gib(big['size']), name))
    else:
        m = p['manual']
        lines.append('Install on the partitions you made (disk %s)' % name)
        for role in ('root', 'esp', 'boot', 'home', 'swap'):
            if m.get(role):
                erase = role in m.get('format', [])
                lines.append('   %s: %s %s' % (role, m[role], '- formatted, everything on it is ERASED' if erase else '- kept as it is'))
    for part in build_layout(p):
        lines.append('   new partition: %s (%s)' % (part['name'], '%d MiB' % part['mib'] if part['mib'] else 'the rest'))
    if p['encrypt'] and p['unlock'] == 'phrase':
        lines.append('The root partition is encrypted (LUKS2); you type the passphrase at every start')
    elif p['encrypt']:
        s = disk_by_path(p['stick']['path'], disks)
        lines.append('The root partition is encrypted (LUKS2); PrivOS starts only with the key stick %s (%s%s)%s, or with the emergency code' % (
            s['path'], gib(s['size']), ', ' + s['model'] if s['model'] else '', ' and the passphrase' if p['unlock'] == 'both' else ''))
        lines.append('   ERASE everything on this stick' if p['stick'].get('erase') else '   the files on this stick stay as they are')
    lines.append('Boot loader: %s' % ('UEFI' if p['firmware'] == 'uefi' else 'BIOS (legacy)'))
    lines.append('Host name %s, language %s, keyboard %s, time zone %s' % (
        p['hostname'], p['language'], p['kb_layout'] + ('/' + p['kb_variant'] if p['kb_variant'] else ''), p['timezone']))
    return lines


# ------------------------------------------------------------------------------------------------ the steps
class Job:
    def __init__(self, plan):
        self.p = normalize(plan)
        self.mounts = []                    # mount points made here, in order
        self.luks = None
        self.dev = {}                       # role -> device node: root esp boot home swap
        self.created = set()                # roles whose partition was made now (they get a file system)
        self.uuid = {}                      # role -> file system UUID (+ 'luks')
        self.keys = {}                      # slot of the encrypted disk -> {kind, name and id of the stick} (/var/lib/privos/keys.json)
        self.boot = None                    # UEFI installs: where the boot entry ended up (efi_add_entry), or {'error': ...}; for the front ends

    def step(self, name, pct):
        say('step', name=name, pct=pct)

    def log(self, text):
        say('log', text=text)

    def root_dev(self):
        return '/dev/mapper/privos-root' if self.p['encrypt'] else self.dev['root']

    # ---- the key stick, before anything on the disk is changed: a stick that cannot be written should not cost a disk
    def prepare_stick(self):
        path = self.p['stick']['path']
        try:
            if self.p['stick'].get('erase'):
                stick.erase(path, make_fat32)
            stick.write_key(path, 'stick', 'a try', os.urandom(stick.KEY))
            stick.forget_key(path, 'a try')
        except (stick.StickError, OSError) as e:
            raise InstallError('the key stick %s: %s. Nothing was changed on %s' % (path, e, self.p['disk']))

    # ---- partitions
    def partition(self):
        p, disk = self.p, self.p['disk']
        if p['layout'] == 'manual':
            for role in ('root', 'esp', 'boot', 'home', 'swap'):
                if p['manual'].get(role):
                    self.dev[role] = p['manual'][role]
            self.created = set(p['manual'].get('format', [])) & set(self.dev)
            return
        layout = build_layout(p)
        per_mib = MIB // sector_size(disk)
        if p['layout'] == 'wipe':
            lo, hi = 0, 1 << 62
            script = ['label: gpt', '']
            for i, part in enumerate(layout):
                script.append(', '.join(filter(None, ['start=1MiB' if i == 0 else None, 'size=%dMiB' % part['mib'] if part['mib'] else None,
                                                      'type=' + part['type'], 'name="%s"' % part['name']])))
            run('wipefs', '-a', '-f', disk)
            run('sfdisk', '--quiet', '--no-reread', disk, input='\n'.join(script) + '\n')
        else:
            big = max(free_regions(disk), key=lambda r: r[1] - r[0])
            lo, hi = big
            cur, script = lo, []
            for part in layout:
                size = part['mib'] * per_mib if part['mib'] else (hi + 1 - cur)
                script.append('start=%d, size=%d, type=%s, name="%s"' % (cur, size, part['type'], part['name']))
                cur += size
            if disk_by_path(disk)['pttype'] is None:
                run('wipefs', '-a', '-f', disk)
                run('sfdisk', '--quiet', '--no-reread', disk, input='label: gpt\n\n' + '\n'.join(script) + '\n')
            else:
                run('sfdisk', '--quiet', '--no-reread', '--append', disk, input='\n'.join(script) + '\n')
        run('partx', '-u', disk, check=False)
        run('blockdev', '--rereadpt', disk, check=False)
        run('udevadm', 'settle', '--timeout=10', check=False)
        mine = sorted((q for q in sfdisk_table(disk)['partitions'] if lo <= int(q['start']) <= hi), key=lambda q: int(q['start']))
        if len(mine) != len(layout):
            raise InstallError('the new partitions are not as expected (%d instead of %d)' % (len(mine), len(layout)))
        for part, q in zip(layout, mine):
            self.wait_node(q['node'])
            if part['role'] == 'bios':
                continue
            self.dev[part['role']] = q['node']
            self.created.add(part['role'])
        if 'esp' not in self.dev:                                    # shared: the EFI partition that is already there
            for q in disk_by_path(disk)['partitions']:
                if q['parttype'] == GUID_ESP and q['fstype'] == 'vfat':
                    self.dev['esp'] = q['path']
                    break

    def wait_node(self, dev):
        for _ in range(100):
            if os.path.exists(dev):
                return
            time.sleep(0.1)
        raise InstallError('%s did not show up' % dev)

    # ---- file systems
    def fmt(self):
        p = self.p
        for role in self.created:
            run('wipefs', '-a', '-f', self.dev[role], check=False)
        if p['encrypt']:
            try:
                self.encrypt()
            except stick.StickError as e:
                raise InstallError(str(e))
        for role in ('root', 'boot', 'home'):
            if role in self.created:
                run('mkfs.ext4', '-q', '-F', '-m', '1', '-L', 'privos-' + role, self.root_dev() if role == 'root' else self.dev[role])
        if 'esp' in self.created:
            if have('mkfs.fat'):
                run('mkfs.fat', '-F', '32', '-n', 'PRIVOS-ESP', self.dev['esp'])
            else:
                make_fat32(self.dev['esp'], 'PRIVOS-ESP')
        if 'swap' in self.created:
            run('mkswap', '-q', '-L', 'privos-swap', self.dev['swap'])
        run('udevadm', 'settle', '--timeout=10', check=False)
        for role, dev in self.dev.items():
            real = self.root_dev() if role == 'root' else dev
            self.uuid[role] = run('blkid', '-c', '/dev/null', '-o', 'value', '-s', 'UUID', real).stdout.strip()
            if not self.uuid[role]:
                raise InstallError('%s has no file system' % real)
        if p['encrypt']:
            self.uuid['luks'] = run('blkid', '-c', '/dev/null', '-o', 'value', '-s', 'UUID', self.dev['root']).stdout.strip()

    def encrypt(self):
        p, dev, kind = self.p, self.dev['root'], self.p['unlock']
        key = os.urandom(stick.KEY) if kind != 'phrase' else b''
        secret = stick.secret(kind, key, p['passphrase'])
        stick.format_disk(dev, kind, secret)
        self.keys['0'] = {'kind': kind}
        if key:
            path, number = p['stick']['path'], stick.header(dev)['uuid']
            self.keys['0'].update(name=disk_by_path(path)['model'], id=stick.key_id(key))
            stick.write_key(path, kind, number, key)
            if stick.read_key(path, number) != (kind, key):
                raise InstallError('the key could not be read back from the stick %s' % path)
            self.keys[str(stick.add(dev, secret, 'code', stick.secret('code', phrase=p['code'])))] = {'kind': 'code'}
            self.log('the key is on the stick %s' % path)
        stick.open_disk(dev, 'privos-root', secret)
        self.luks = 'privos-root'

    # ---- mounting
    def mount(self, src, dst, *opts):
        os.makedirs(dst, exist_ok=True)
        run('mount', *opts, src, dst)
        self.mounts.append(dst)

    def mount_target(self):
        self.mount(self.root_dev(), TARGET)
        if 'boot' in self.dev:
            self.mount(self.dev['boot'], TARGET + '/boot')
        if 'esp' in self.dev:
            self.mount(self.dev['esp'], TARGET + '/boot/efi', '-o', 'umask=0077')
        if 'home' in self.dev:
            self.mount(self.dev['home'], TARGET + '/home')

    def umount_all(self):
        for dst in reversed(self.mounts):
            run('umount', '-R', dst, check=False)
        self.mounts = []
        if self.luks:
            run('cryptsetup', 'close', self.luks, check=False)
            self.luks = None

    def chroot_mounts(self):
        """/dev /proc /sys /run of the running system inside the target, for programs that run in the chroot."""
        for d in ('dev', 'proc', 'sys', 'run'):
            os.makedirs('%s/%s' % (TARGET, d), exist_ok=True)
            run('mount', '--rbind', '/' + d, '%s/%s' % (TARGET, d))
            run('mount', '--make-rslave', '%s/%s' % (TARGET, d), check=False)

    def chroot_umounts(self):
        for d in ('run', 'sys', 'proc', 'dev'):
            if os.path.ismount('%s/%s' % (TARGET, d)):
                run('umount', '-R', '%s/%s' % (TARGET, d), check=False)

    # ---- copying the system
    def size(self):
        """about how many bytes there are to copy"""
        try:
            return int(open(LIVE_MARK).read())                       # the ISO: what is in / there does not take room in a file system that could be asked
        except (OSError, ValueError):
            st = os.statvfs('/')
            return max(1, (st.f_blocks - st.f_bfree) * st.f_frsize)

    def copy_system(self, lo, hi):
        total = self.size()
        help_text = run('tar', '--help').stdout
        flags = [f for f in ('--xattrs', '--acls') if f in help_text]
        if '--xattrs' in flags:
            flags.append('--xattrs-include=*')
        errs = tempfile.TemporaryFile()
        src = subprocess.Popen(['tar', '-C', '/', '--one-file-system', '--numeric-owner', '--sparse', *flags, '-cf', '-',
                                *['--exclude=' + e for e in EXCLUDES], '.'], stdout=subprocess.PIPE, stderr=errs)
        dst = subprocess.Popen(['tar', '-C', TARGET, '-xpf', '-', '--numeric-owner', *flags], stdin=subprocess.PIPE, stderr=errs)
        done, last = 0, -1.0
        try:
            while True:
                chunk = src.stdout.read(4 * MIB)
                if not chunk:
                    break
                dst.stdin.write(chunk)
                done += len(chunk)
                pct = lo + (hi - lo) * min(1.0, done / total)
                if pct - last >= 0.5:
                    last = pct
                    say('progress', pct=round(pct, 1))
            dst.stdin.close()
        except BrokenPipeError:
            pass
        a, b = src.wait(), dst.wait()
        if a not in (0, 1) or b != 0:                                  # tar exits 1 for "a file changed while it was read"
            errs.seek(0)
            raise InstallError('copying the system failed: ' + errs.read().decode(errors='replace').strip()[-500:])
        # what was left out: directories (and a few empty files) that the system expects
        for d, mode in (('proc', 0o755), ('sys', 0o755), ('dev', 0o755), ('run', 0o755), ('tmp', 0o1777), ('mnt', 0o755), ('media', 0o755),
                        ('root', 0o700), ('home', 0o755), ('boot/efi', 0o755)):
            os.makedirs(os.path.join(TARGET, d), exist_ok=True)
            os.chmod(os.path.join(TARGET, d), mode)
        for rel, is_dir in [(x, True) for x in EMPTY_DIRS] + [(x, False) for x in EMPTY_LOGS]:
            try:
                st = os.stat('/' + rel)
            except OSError:
                continue
            path = os.path.join(TARGET, rel)
            if is_dir:
                os.makedirs(path, exist_ok=True)
            elif not os.path.exists(path):
                open(path, 'wb').close()
            os.chown(path, st.st_uid, st.st_gid)
            os.chmod(path, st.st_mode & 0o7777)
        for dp, _, fn in os.walk(ISO + '/live'):                      # what is different on the ISO is not for the disk
            for n in fn:
                rel = os.path.relpath(os.path.join(dp, n), ISO + '/live')
                src, path = os.path.join(ISO, 'system', rel), os.path.join(TARGET, rel)
                if os.path.lexists(path):
                    os.remove(path)
                if os.path.exists(src) and '/' + rel != LIVE_MARK:
                    shutil.copy2(src, path)                            # (all of them are plain files of root)

    # ---- settings of the new system
    def configure(self):
        p, T = self.p, TARGET

        def w(path, text, mode=0o644):
            with open(T + path, 'w') as f:
                f.write(text)
            os.chmod(T + path, mode)
        fs = []
        fs.append('%-45s /          ext4   defaults,noatime  0 1' % ('/dev/mapper/privos-root' if p['encrypt'] else 'UUID=' + self.uuid['root']))
        if 'boot' in self.dev:
            fs.append('%-45s /boot      ext4   defaults,noatime  0 2' % ('UUID=' + self.uuid['boot']))
        if 'esp' in self.dev:
            fs.append('%-45s /boot/efi  vfat   umask=0077,nofail,x-systemd.device-timeout=5s  0 2' % ('UUID=' + self.uuid['esp']))
        if 'home' in self.dev:
            fs.append('%-45s /home      ext4   defaults,noatime  0 2' % ('UUID=' + self.uuid['home']))
        if 'swap' in self.dev:
            fs.append('%-45s none       swap   sw                0 0' % ('UUID=' + self.uuid['swap']))
        fs.append('%-45s /tmp       tmpfs  nosuid,nodev,noexec,mode=1777,size=512M  0 0' % 'tmpfs')
        w('/etc/fstab', '\n'.join(fs) + '\n')
        w('/etc/hostname', p['hostname'] + '\n')
        w('/etc/hosts', '127.0.0.1 localhost %s\n::1       localhost ip6-localhost ip6-loopback\n' % p['hostname'])
        w('/etc/machine-id', '', 0o444)
        w('/etc/locale.conf', 'LANG=%s\n' % {'en': 'en_US.UTF-8', 'de': 'de_DE.UTF-8'}[p['language']])
        vc = open(T + '/etc/vconsole.conf').read() if os.path.exists(T + '/etc/vconsole.conf') else ''
        vc = ''.join(l for l in vc.splitlines(True) if not l.startswith('KEYMAP='))
        w('/etc/vconsole.conf', 'KEYMAP=%s\n' % p['keymap'] + vc)
        if os.path.lexists(T + '/etc/localtime'):
            os.remove(T + '/etc/localtime')
        os.symlink('/usr/share/zoneinfo/' + p['timezone'], T + '/etc/localtime')
        if p['encrypt']:
            w('/etc/crypttab', '# the root volume is opened by the initramfs (rd.luks.uuid on the kernel command line)\n')
            os.makedirs(T + '/var/lib/privos', exist_ok=True)
            w('/var/lib/privos/keys.json', json.dumps({n: k | {'made': int(time.time())} for n, k in self.keys.items()}) + '\n', 0o600)     # (Settings > Privacy: names)
        # the desktop's keyboard layout: the template for new accounts and the account's own settings (what Settings > Input edits)
        skel = T + '/etc/skel/.config/hypr/hyprland.lua'
        if os.path.exists(skel):
            s = open(skel).read()
            s = re.sub(r'kb_layout(\s*)=\s*"[^"]*",', lambda m: 'kb_layout%s= "%s",' % (m.group(1), p['kb_layout']), s, count=1)
            if p['kb_variant']:
                s = re.sub(r'(kb_layout\s*=\s*"[^"]*",)', lambda m: m.group(1) + '\n        kb_variant   = "%s",' % p['kb_variant'], s, count=1)
            open(skel, 'w').write(s)
        m = re.search(r'(?m)^user:[^:]*:(\d+):(\d+):', open(T + '/etc/passwd').read())
        if not m:
            raise InstallError('the account "user" is missing in the image')
        uid, gid = int(m.group(1)), int(m.group(2))
        home = T + '/home/user'
        shutil.copytree(T + '/etc/skel', home, symlinks=True, dirs_exist_ok=True)
        os.makedirs(home + '/.config/privos', exist_ok=True)
        with open(home + '/.config/privos/settings.json', 'w') as f:
            json.dump({'kbLayouts': [{'layout': p['kb_layout'], 'variant': p['kb_variant']}]}, f, indent=2)
            f.write('\n')
        for dp, dn, fn in os.walk(home):
            for n in dn + fn:
                os.lchown(os.path.join(dp, n), uid, gid)
        os.chown(home, uid, gid)
        os.chmod(home, 0o700)
        st = os.stat('/home/guest')                                   # the Private session's (empty) mount point
        os.makedirs(T + '/home/guest', exist_ok=True)
        os.chown(T + '/home/guest', st.st_uid, st.st_gid)
        os.chmod(T + '/home/guest', st.st_mode & 0o7777)
        run('chpasswd', '-R', T, input='root:%s\nuser:%s\n' % (p['root_password'], p['user_password']))
        for f in ('/etc/privos/growfs', LIVE_MARK, '/etc/issue.d/50-privos-install.issue'):            # (not copied anyway)
            if os.path.exists(T + f):
                os.remove(T + f)

    # ---- boot loader
    def bootloader(self):
        p, T, fw = self.p, TARGET, self.p['firmware']
        extra = self.other_systems()
        boot_dir = '' if 'boot' in self.dev else '/boot'
        if p['encrypt']:
            root_spec = 'root=/dev/mapper/privos-root rd.luks.uuid=%s rd.luks.name=privos-root rd.keymap=%s rd.lang=%s' % (self.uuid['luks'], p['keymap'], p['language'])
        else:
            root_spec = 'root=UUID=' + self.uuid['root']
        cfg = (open(SHARE + '/grub.cfg.in').read()
               .replace('@BOOT@', boot_dir).replace('@ROOT@', root_spec)
               .replace('@TIMEOUT@', '5' if extra else '1').replace('@STYLE@', 'menu' if extra else 'hidden')
               .replace('@EXTRA@', extra_entries(extra)))
        os.makedirs(T + '/boot/grub', exist_ok=True)
        with open(T + '/boot/grub/grub.cfg', 'w') as f:
            f.write(cfg)
        if not os.path.exists(T + '/boot/grub/grubenv'):           # saved_entry etc. (privos-gfxwatch, privos-gfxmode); the menu reads it
            r = run('grub-editenv', T + '/boot/grub/grubenv', 'create', check=False)
            if r.returncode != 0:
                self.log('no boot loader environment block: ' + (r.stderr or r.stdout).strip()[-200:])
        # what privos-graphics knows about the graphics card is good to know in the copy, too; but not that a desktop is just being tried (this one)
        try:
            with open(T + '/var/lib/privos/graphics.json') as f:
                if json.load(f).get('state') not in ('good', 'bad'):
                    os.remove(f.name)
        except (OSError, ValueError, AttributeError):
            pass
        if os.path.exists('/usr/sbin/privos-update'):              # a stick that was updated has two versions: the copy has the one that runs
            run('/usr/sbin/privos-update', 'alone', '--root', T)
        want_efi = 'esp' in self.dev and (fw == 'uefi' or p['layout'] != 'free')
        want_bios = fw == 'bios' or p['layout'] == 'wipe'
        self.chroot_mounts()
        try:
            if want_efi:
                r = run('chroot', T, 'grub-install', '--target=x86_64-efi', '--efi-directory=/boot/efi', '--boot-directory=/boot',
                        '--bootloader-id=PrivOS', '--no-nvram', '--recheck', check=False)
                if r.returncode == 0:
                    self.log('boot loader for UEFI installed')
                    fresh = 'esp' in self.created
                    if fresh or not os.path.exists(T + '/boot/efi/EFI/BOOT/BOOTX64.EFI'):      # the path every firmware knows
                        os.makedirs(T + '/boot/efi/EFI/BOOT', exist_ok=True)
                        shutil.copyfile(T + '/boot/efi/EFI/PrivOS/grubx64.efi', T + '/boot/efi/EFI/BOOT/BOOTX64.EFI')
                    if fresh:                                           # 32-bit UEFI (some tablets) on a portable install
                        r2 = run('chroot', T, 'grub-install', '--target=i386-efi', '--efi-directory=/boot/efi', '--boot-directory=/boot',
                                 '--removable', '--no-nvram', check=False)
                        if r2.returncode != 0:
                            self.log('32-bit UEFI loader not installed: ' + (r2.stderr or r2.stdout).strip()[-200:])
                    if firmware_type() == 'uefi':
                        try:
                            self.boot = efi_add_entry('PrivOS', self.dev['esp'], '\\EFI\\PrivOS\\grubx64.efi')
                            self.log(boot_log(self.boot))
                        except Exception as e:                           # the fallback file still boots
                            self.boot = {'error': str(e)[:200]}
                            self.log('no UEFI boot entry (%s); the fallback loader will be used' % e)
                elif fw == 'uefi':
                    raise InstallError('installing the UEFI boot loader failed: ' + (r.stderr or r.stdout).strip()[-500:])
                else:
                    self.log('UEFI boot loader not installed: ' + (r.stderr or r.stdout).strip()[-200:])
            if want_bios:
                r = run('chroot', T, 'grub-install', '--target=i386-pc', '--boot-directory=/boot', '--recheck', p['disk'], check=False)
                if r.returncode == 0:
                    self.log('boot loader for BIOS installed')
                elif fw == 'bios':
                    raise InstallError('installing the BIOS boot loader failed: ' + (r.stderr or r.stdout).strip()[-500:])
                else:
                    self.log('BIOS boot loader not installed: ' + (r.stderr or r.stdout).strip()[-200:])
        finally:
            self.chroot_umounts()
        # The disk has to stay readable for strict UEFI firmware. A BIOS-only install into partitions that were made before leaves the
        # MBR as it is (the flag may be there on purpose for an old BIOS; PrivOS' own BIOS boot does not need it either way).
        if want_efi or p['layout'] != 'manual':
            if clear_pmbr_flag(p['disk']):
                self.log('boot flag of the protective MBR of %s cleared (some UEFI firmware ignores a disk that has it)' % p['disk'])

    def other_systems(self):
        """Other operating systems that have an EFI boot loader on an EFI system partition: [{title, uuid, path}]."""
        found = []
        for d in list_disks():
            for q in d['partitions']:
                if q['parttype'] != GUID_ESP or q['path'] == self.dev.get('esp') or q['fstype'] != 'vfat':
                    continue
                tmp = tempfile.mkdtemp(prefix='privos-esp-')
                try:
                    if run('mount', '-o', 'ro', q['path'], tmp, check=False).returncode == 0:
                        try:
                            found += scan_esp(tmp, fs_uuid(q['path'], q['uuid']))
                        finally:
                            run('umount', tmp, check=False)
                finally:
                    os.rmdir(tmp)
        if 'esp' in self.dev and 'esp' not in self.created:           # the EFI partition we share
            found += scan_esp(TARGET + '/boot/efi', fs_uuid(self.dev['esp'], self.uuid['esp']))
        seen, out = set(), []
        for f in found:
            key = (f['uuid'], f['path'].lower())
            if key not in seen:
                seen.add(key)
                out.append(f)
        return out


def clear_pmbr_flag(dev):
    """Clears the boot flag (0x80) of a PROTECTIVE MBR. EDK2-based UEFI firmware from before July 2021 ignores a GPT disk whose
    protective entry has it (no EFI partition, no boot entry), although the UEFI specification says the flag must be ignored.
    PrivOS images up to 0.1.0-rc1 had it, so a disk that once held one may still carry it (and a partition table made by hand can have
    it too). Only a protective entry over a valid GPT header is touched: on a disk with an ordinary MBR the flag marks the active
    partition and is not ours to change. `dev` may be a plain file (tests). -> True when the flag was set and is cleared now."""
    ss = sector_size(dev)
    fd = os.open(dev, os.O_RDWR)
    try:
        mbr = bytearray(os.pread(fd, 512, 0))
        if mbr[510:512] != b'\x55\xaa' or mbr[450] != 0xEE or mbr[446] == 0 or os.pread(fd, 8, ss) != b'EFI PART':
            return False
        mbr[446] = 0
        os.pwrite(fd, bytes(mbr), 0)
        os.fsync(fd)
        return True
    finally:
        os.close(fd)


def fs_uuid(dev, fallback):
    """The UUID the way GRUB's `search --fs-uuid` writes it."""
    r = run('grub-probe', '--target=fs_uuid', '--device', dev, check=False)
    return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else (fallback or '').lower()


# What is looked for in each folder of EFI/ on an EFI partition, in this order: (file name in lower case, title or None = the folder's name).
# systemd-boot lives in EFI/systemd/, a folder name that says nothing to someone who reads a boot menu.
BOOT_MANAGERS = (('shimx64.efi', None), ('grubx64.efi', None), ('bootx64.efi', None), ('systemd-bootx64.efi', 'systemd-boot'))


def scan_esp(mnt, uuid_):
    """The other systems on the EFI partition mounted at `mnt`: [{title, uuid, path}] for the PrivOS menu (it chain-loads them)."""
    out = []
    base = os.path.join(mnt, 'EFI')
    if not os.path.isdir(base):
        return out
    for name in sorted(os.listdir(base)):
        low = name.lower()
        d = os.path.join(base, name)
        if low in ('boot', 'privos') or not os.path.isdir(d):
            continue
        if low == 'microsoft':
            if os.path.exists(os.path.join(d, 'Boot', 'bootmgfw.efi')):
                out.append({'title': 'Windows Boot Manager', 'uuid': uuid_, 'path': '/EFI/%s/Boot/bootmgfw.efi' % name})
            continue
        names = {f.lower(): f for f in os.listdir(d)}
        for cand, title in BOOT_MANAGERS:
            if cand in names:
                out.append({'title': title or name, 'uuid': uuid_, 'path': '/EFI/%s/%s' % (name, names[cand])})
                break
    return out


def extra_entries(found):
    if not found:
        return ''
    out = ['if [ "$grub_platform" = efi ]; then']
    for f in found:
        title = re.sub(r'[^A-Za-z0-9 ._()-]', '', f['title'])
        out.append('    menuentry "%s" --unrestricted {\n        insmod part_gpt\n        insmod fat\n        insmod chain\n'
                   '        search --no-floppy --fs-uuid --set=root %s\n        chainloader %s\n    }' % (title, f['uuid'], f['path']))
    out.append('fi')
    return '\n'.join(out) + '\n'


# ------------------------------------------------------------------------------------------------ UEFI boot entry
EFI_GLOBAL = '8be4df61-93ca-11d2-aa0d-00e098032b8c'
EFIVARS = '/sys/firmware/efi/efivars'


def _efi_write(name, data):
    path = '%s/%s-%s' % (EFIVARS, name, EFI_GLOBAL)
    if os.path.exists(path):                                          # drop the "immutable" flag a variable may carry
        try:
            fd = os.open(path, os.O_RDONLY)
            flags = struct.unpack('I', fcntl.ioctl(fd, 0x80086601, struct.pack('I', 0)))[0]      # FS_IOC_GETFLAGS
            fcntl.ioctl(fd, 0x40086602, struct.pack('I', flags & ~0x10))                          # FS_IOC_SETFLAGS
            os.close(fd)
        except OSError:
            pass
    fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o644)
    try:
        os.write(fd, struct.pack('<I', 7) + data)                     # NON_VOLATILE | BOOTSERVICE_ACCESS | RUNTIME_ACCESS
    finally:
        os.close(fd)


def efi_add_entry(label, esp_dev, loader):
    """A UEFI boot entry that starts `loader` (e.g. \\EFI\\PrivOS\\grubx64.efi) from the EFI partition esp_dev, first in BootOrder.
    Written straight into efivarfs, so efibootmgr is not needed."""
    if not os.path.isdir(EFIVARS) or not os.listdir(EFIVARS):
        run('mount', '-t', 'efivarfs', 'efivarfs', EFIVARS, check=False)
    if not os.path.isdir(EFIVARS) or not os.listdir(EFIVARS):
        raise InstallError('the UEFI variables are not available')
    sysdir = '/sys/class/block/' + os.path.basename(esp_dev)
    number = int(open(sysdir + '/partition').read())
    disk = os.path.basename(os.path.dirname(os.path.realpath(sysdir)))
    lbs = sector_size('/dev/' + disk)
    start = int(open(sysdir + '/start').read()) * 512 // lbs
    size = int(open(sysdir + '/size').read()) * 512 // lbs
    guid = run('blkid', '-p', '-o', 'value', '-s', 'PART_ENTRY_UUID', esp_dev).stdout.strip()
    if not guid:
        raise InstallError('the partition has no GPT identifier')
    hd = struct.pack('<BBHIQQ16sBB', 4, 1, 42, number, start, size, uuid.UUID(guid).bytes_le, 2, 2)
    path = loader.encode('utf-16le') + b'\0\0'
    dp = hd + struct.pack('<BBH', 4, 4, 4 + len(path)) + path + struct.pack('<BBH', 0x7f, 0xff, 4)
    opt = struct.pack('<IH', 1, len(dp)) + label.encode('utf-16le') + b'\0\0' + dp
    return efi_set_entry(label, opt)


def efi_read(name):
    """The value of a UEFI variable (global namespace) without its attribute word; None when there is none."""
    try:
        with open('%s/%s-%s' % (EFIVARS, name, EFI_GLOBAL), 'rb') as f:
            return f.read()[4:]
    except OSError:
        return None


def efi_boot_order():
    raw = efi_read('BootOrder') or b''
    return list(struct.unpack('<%dH' % (len(raw) // 2), raw[:len(raw) // 2 * 2]))


def efi_set_entry(label, opt):
    """Writes the load option `opt` as the lowest free Boot#### and puts it first in BootOrder - then reads both back, because firmware may
    keep or sort things differently from what was written (it can even rewrite the entry at its next start; nothing here can see that).
    -> {entry: 'Boot0000', position: its place in the boot order as the firmware reports it (1 = first, 0 = not in it), count, order: ['0000', ...]};
    InstallError when the entry itself is not kept. A write that fails raises OSError."""
    used = set()
    for f in os.listdir(EFIVARS):
        m = re.fullmatch(r'Boot([0-9A-Fa-f]{4})-' + EFI_GLOBAL, f)
        if m:
            used.add(int(m.group(1), 16))
    num = next(i for i in range(0x10000) if i not in used)
    name = 'Boot%04X' % num
    _efi_write(name, opt)
    order = [num] + [x for x in efi_boot_order() if x != num]
    _efi_write('BootOrder', struct.pack('<%dH' % len(order), *order))
    kept = efi_read(name)
    if not kept or kept[6:6 + 2 * len(label)] != label.encode('utf-16le'):       # attributes (4) + length of the path list (2), then the label
        raise InstallError('the firmware did not keep the boot entry %s' % name)
    order = efi_boot_order()
    return {'entry': name, 'position': order.index(num) + 1 if num in order else 0, 'count': len(order), 'order': ['%04X' % x for x in order]}


def boot_log(b):
    """One line for the log: where the boot entry ended up."""
    if b['position'] == 1:
        return 'UEFI boot entry "PrivOS" written (%s), first in the boot order' % b['entry']
    if b['position'] > 1:
        return ('UEFI boot entry "PrivOS" written (%s), but the firmware keeps it at position %d of %d in the boot order (%s)'
                % (b['entry'], b['position'], b['count'], ','.join(b['order'])))
    return 'UEFI boot entry "PrivOS" written (%s), but the firmware does not list it in the boot order' % b['entry']


# ------------------------------------------------------------------------------------------------ the whole job
def apply(plan):
    job = Job(plan)
    p = job.p
    try:
        check_plan(p)
        if p['encrypt'] and p['unlock'] != 'phrase':
            job.step('stick', 0)
            job.prepare_stick()
        job.step('partition', 1)
        job.partition()
        job.step('format', 4)
        job.fmt()
        job.step('mount', 8)
        job.mount_target()
        job.step('copy', 10)
        job.copy_system(10, 88)
        job.step('configure', 89)
        job.configure()
        job.step('bootloader', 92)
        job.bootloader()
        job.step('finish', 98)
        run('sync')
        job.umount_all()
        say('done', disk=p['disk'], root=job.dev['root'], boot=job.boot)
        return 0
    except InstallError as e:
        say('error', message=str(e))
    except Exception as e:                                             # a bug must not leave the target mounted
        import traceback
        say('error', message='internal error: %r' % e, trace=traceback.format_exc()[-1500:])
    finally:
        try:
            job.chroot_umounts()
            job.umount_all()
        except Exception:
            pass
    return 1


def load_plan(arg):
    return json.load(sys.stdin if arg == '-' else open(arg))


def main(argv):
    cmd = argv[1] if len(argv) > 1 else ''
    if cmd == 'list':
        print(json.dumps({'firmware': firmware_type(), 'disks': [d | {'stick': stick_state(d)} for d in list_disks()]}, indent=1))
        return 0
    if cmd == 'text':
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))        # python -I does not do that itself
        import privos_install_text
        return privos_install_text.main(argv)
    if cmd in ('describe', 'apply') and len(argv) > 2:
        plan = load_plan(argv[2])
        if cmd == 'describe':
            try:
                print(json.dumps(describe(plan)))
                return 0
            except InstallError as e:
                print(json.dumps({'error': str(e)}))
                return 1
        return apply(plan)
    print(__doc__)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv))
