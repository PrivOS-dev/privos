"""The wire format of the Linux FUSE protocol (version 7.x): constants, record layouts, encoders and decoders. Nothing else.

Everything in here is checked against the kernel header (/usr/include/linux/fuse.h) by tests/test_fuseproto.py when that header is
installed: every opcode and flag value, and the size and the field order of every record used. The layouts below are the ones of
protocol 7.31 and later (they are what a kernel from the last years sends and expects); the server announces minor 31 at most.
"""
import struct

KERNEL_MAJOR = 7
OUR_MINOR = 31                      # the protocol level this server speaks (a newer kernel falls back to it)
ROOT_ID = 1

# ---- opcodes ---------------------------------------------------------------------------------------------------------------
FUSE_LOOKUP = 1
FUSE_FORGET = 2
FUSE_GETATTR = 3
FUSE_SETATTR = 4
FUSE_READLINK = 5
FUSE_SYMLINK = 6
FUSE_MKNOD = 8
FUSE_MKDIR = 9
FUSE_UNLINK = 10
FUSE_RMDIR = 11
FUSE_RENAME = 12
FUSE_LINK = 13
FUSE_OPEN = 14
FUSE_READ = 15
FUSE_WRITE = 16
FUSE_STATFS = 17
FUSE_RELEASE = 18
FUSE_FSYNC = 20
FUSE_SETXATTR = 21
FUSE_GETXATTR = 22
FUSE_LISTXATTR = 23
FUSE_REMOVEXATTR = 24
FUSE_FLUSH = 25
FUSE_INIT = 26
FUSE_OPENDIR = 27
FUSE_READDIR = 28
FUSE_RELEASEDIR = 29
FUSE_FSYNCDIR = 30
FUSE_GETLK = 31
FUSE_SETLK = 32
FUSE_SETLKW = 33
FUSE_ACCESS = 34
FUSE_CREATE = 35
FUSE_INTERRUPT = 36
FUSE_BMAP = 37
FUSE_DESTROY = 38
FUSE_IOCTL = 39
FUSE_POLL = 40
FUSE_NOTIFY_REPLY = 41
FUSE_BATCH_FORGET = 42
FUSE_FALLOCATE = 43
FUSE_READDIRPLUS = 44
FUSE_RENAME2 = 45
FUSE_LSEEK = 46
FUSE_COPY_FILE_RANGE = 47
FUSE_SETUPMAPPING = 48
FUSE_REMOVEMAPPING = 49
FUSE_SYNCFS = 50
FUSE_TMPFILE = 51
FUSE_STATX = 52

OPCODE_NAMES = {v: k[5:] for k, v in list(globals().items()) if k.startswith("FUSE_") and isinstance(v, int)}

# ---- flags -----------------------------------------------------------------------------------------------------------------
INIT_ASYNC_READ = 1 << 0
INIT_POSIX_LOCKS = 1 << 1
INIT_FILE_OPS = 1 << 2
INIT_ATOMIC_O_TRUNC = 1 << 3
INIT_EXPORT_SUPPORT = 1 << 4
INIT_BIG_WRITES = 1 << 5
INIT_DONT_MASK = 1 << 6
INIT_SPLICE_WRITE = 1 << 7
INIT_SPLICE_MOVE = 1 << 8
INIT_SPLICE_READ = 1 << 9
INIT_FLOCK_LOCKS = 1 << 10
INIT_HAS_IOCTL_DIR = 1 << 11
INIT_AUTO_INVAL_DATA = 1 << 12
INIT_DO_READDIRPLUS = 1 << 13
INIT_READDIRPLUS_AUTO = 1 << 14
INIT_ASYNC_DIO = 1 << 15
INIT_WRITEBACK_CACHE = 1 << 16
INIT_NO_OPEN_SUPPORT = 1 << 17
INIT_PARALLEL_DIROPS = 1 << 18
INIT_HANDLE_KILLPRIV = 1 << 19
INIT_POSIX_ACL = 1 << 20
INIT_ABORT_ERROR = 1 << 21
INIT_MAX_PAGES = 1 << 22
INIT_CACHE_SYMLINKS = 1 << 23
INIT_NO_OPENDIR_SUPPORT = 1 << 24
INIT_EXPLICIT_INVAL_DATA = 1 << 25
INIT_MAP_ALIGNMENT = 1 << 26
INIT_SUBMOUNTS = 1 << 27
INIT_HANDLE_KILLPRIV_V2 = 1 << 28
INIT_SETXATTR_EXT = 1 << 29
INIT_INIT_EXT = 1 << 30

FATTR_MODE = 1 << 0
FATTR_UID = 1 << 1
FATTR_GID = 1 << 2
FATTR_SIZE = 1 << 3
FATTR_ATIME = 1 << 4
FATTR_MTIME = 1 << 5
FATTR_FH = 1 << 6
FATTR_ATIME_NOW = 1 << 7
FATTR_MTIME_NOW = 1 << 8
FATTR_LOCKOWNER = 1 << 9
FATTR_CTIME = 1 << 10
FATTR_KILL_SUIDGID = 1 << 11

FOPEN_DIRECT_IO = 1 << 0
FOPEN_KEEP_CACHE = 1 << 1
FOPEN_NONSEEKABLE = 1 << 2
FOPEN_CACHE_DIR = 1 << 3
FOPEN_STREAM = 1 << 4
FOPEN_NOFLUSH = 1 << 5

RELEASE_FLUSH = 1 << 0
GETATTR_FH = 1 << 0
WRITE_CACHE = 1 << 0
WRITE_LOCKOWNER = 1 << 1
WRITE_KILL_SUIDGID = 1 << 2
READ_LOCKOWNER = 1 << 1
FSYNC_FDATASYNC = 1 << 0
OPEN_KILL_SUIDGID = 1 << 0

RENAME_NOREPLACE = 1
RENAME_EXCHANGE = 2
RENAME_WHITEOUT = 4

# ---- records ---------------------------------------------------------------------------------------------------------------
# (the field names are the kernel's; the format strings are little-endian without padding, which is what the kernel uses on x86 and ARM)
IN_HEADER = struct.Struct("<IIQQIIIHH")                  # len opcode unique nodeid uid gid pid total_extlen padding
OUT_HEADER = struct.Struct("<IiQ")                       # len error unique
ATTR = struct.Struct("<QQQQQQIIIIIIIIII")                # ino size blocks atime mtime ctime atimensec mtimensec ctimensec mode nlink uid gid rdev blksize flags
ENTRY_OUT = struct.Struct("<QQQQII")                     # nodeid generation entry_valid attr_valid entry_valid_nsec attr_valid_nsec (+ ATTR)
ATTR_OUT = struct.Struct("<QII")                         # attr_valid attr_valid_nsec dummy (+ ATTR)
OPEN_OUT = struct.Struct("<QIi")                         # fh open_flags backing_id
KSTATFS = struct.Struct("<QQQQQIIII6I")                  # blocks bfree bavail files ffree bsize namelen frsize padding spare[6]
WRITE_OUT = struct.Struct("<II")                         # size padding
INIT_IN = struct.Struct("<IIII")                         # major minor max_readahead flags (flags2 and 11 spare words follow in new kernels)
INIT_OUT = struct.Struct("<IIIIHHIIHHIIH11H")            # major minor max_readahead flags max_background congestion_threshold max_write time_gran
#                                                          max_pages map_alignment flags2 max_stack_depth request_timeout unused[11]
SETATTR_IN = struct.Struct("<IIQQQQQQIIIIIIII")          # valid padding fh size lock_owner atime mtime ctime atimensec mtimensec ctimensec mode unused4 uid gid unused5
GETATTR_IN = struct.Struct("<IIQ")                       # getattr_flags dummy fh
MKNOD_IN = struct.Struct("<IIII")                        # mode rdev umask padding
MKDIR_IN = struct.Struct("<II")                          # mode umask
RENAME_IN = struct.Struct("<Q")                          # newdir
RENAME2_IN = struct.Struct("<QII")                       # newdir flags padding
LINK_IN = struct.Struct("<Q")                            # oldnodeid
OPEN_IN = struct.Struct("<II")                           # flags open_flags
CREATE_IN = struct.Struct("<IIII")                       # flags mode umask open_flags
RELEASE_IN = struct.Struct("<QIIQ")                      # fh flags release_flags lock_owner
FLUSH_IN = struct.Struct("<QIIQ")                        # fh unused padding lock_owner
READ_IN = struct.Struct("<QQIIQII")                      # fh offset size read_flags lock_owner flags padding
WRITE_IN = struct.Struct("<QQIIQII")                     # fh offset size write_flags lock_owner flags padding
FSYNC_IN = struct.Struct("<QII")                         # fh fsync_flags padding
FORGET_IN = struct.Struct("<Q")                          # nlookup
BATCH_FORGET_IN = struct.Struct("<II")                   # count dummy
FORGET_ONE = struct.Struct("<QQ")                        # nodeid nlookup
ACCESS_IN = struct.Struct("<II")                         # mask padding
LSEEK_IN = struct.Struct("<QQII")                        # fh offset whence padding
LSEEK_OUT = struct.Struct("<Q")                          # offset
INTERRUPT_IN = struct.Struct("<Q")                       # unique
DIRENT = struct.Struct("<QQII")                          # ino off namelen type (the name follows, padded to 8 bytes)

assert (IN_HEADER.size, OUT_HEADER.size, ATTR.size, ENTRY_OUT.size, ATTR_OUT.size, KSTATFS.size, INIT_OUT.size, SETATTR_IN.size) == \
    (40, 16, 88, 40, 16, 80, 64, 88)

DT_DIR = 4
DT_REG = 8
S_IFMT = 0o170000
S_IFDIR = 0o040000
S_IFREG = 0o100000


class Request:
    """One request from the kernel: the header fields and the body that follows them (a memoryview into the receive buffer)."""
    __slots__ = ("length", "opcode", "unique", "nodeid", "uid", "gid", "pid", "body")

    def __init__(self, length, opcode, unique, nodeid, uid, gid, pid, body):
        self.length, self.opcode, self.unique, self.nodeid, self.uid, self.gid, self.pid, self.body = \
            length, opcode, unique, nodeid, uid, gid, pid, body

    def __repr__(self):
        return "<Request %s unique=%d node=%d len=%d>" % (OPCODE_NAMES.get(self.opcode, self.opcode), self.unique, self.nodeid, self.length)


class ProtocolError(Exception):
    """The kernel sent something that is not a valid request (too short, wrong length, name without end)."""


def parse_request(buf, n):
    """Decode the request in buf[:n]. `buf` is a bytes-like object; the body of the result is a memoryview of it."""
    if n < IN_HEADER.size:
        raise ProtocolError("short request (%d bytes)" % n)
    length, opcode, unique, nodeid, uid, gid, pid, _ext, _pad = IN_HEADER.unpack_from(buf, 0)
    if length != n:
        raise ProtocolError("request says %d bytes, %d were read" % (length, n))
    return Request(length, opcode, unique, nodeid, uid, gid, pid, memoryview(buf)[IN_HEADER.size:n])


def cstring(body, offset=0):
    """The NUL-terminated name at body[offset:]: (name as bytes, offset after the NUL)."""
    chunk = bytes(body[offset:offset + 1100])              # a name is at most 1024 bytes in the kernel's eyes, 255 in ours
    end = chunk.find(b"\0")
    if end < 0:
        raise ProtocolError("name without a terminating NUL")
    return chunk[:end], offset + end + 1


def split_ns(ns):
    """Nanoseconds since the epoch -> (seconds, nanoseconds) the way the kernel wants them (never negative)."""
    if ns < 0:
        return 0, 0
    return ns // 1_000_000_000, ns % 1_000_000_000


def pack_attr(ino, size, mode, nlink, uid, gid, atime_ns, mtime_ns, ctime_ns, blksize=4096, rdev=0):
    blocks = (size + 511) // 512
    a, an = split_ns(atime_ns)
    m, mn = split_ns(mtime_ns)
    c, cn = split_ns(ctime_ns)
    return ATTR.pack(ino, size, blocks, a, m, c, an, mn, cn, mode, nlink, uid, gid, rdev, blksize, 0)


def pack_timeout(seconds):
    whole = int(seconds)
    return whole, int((seconds - whole) * 1_000_000_000)


def pack_entry_out(nodeid, generation, attr, entry_ttl, attr_ttl):
    es, en = pack_timeout(entry_ttl)
    as_, an = pack_timeout(attr_ttl)
    return ENTRY_OUT.pack(nodeid, generation, es, as_, en, an) + attr


def pack_attr_out(attr, attr_ttl):
    s, n = pack_timeout(attr_ttl)
    return ATTR_OUT.pack(s, n, 0) + attr


def dirent_size(namelen):
    return (DIRENT.size + namelen + 7) & ~7


def pack_dirent(ino, off, dtype, name):
    raw = DIRENT.pack(ino, off, len(name), dtype) + name
    return raw + b"\0" * (dirent_size(len(name)) - len(raw))


def pack_statfs(blocks, bfree, bavail, files, ffree, bsize, namelen, frsize):
    return KSTATFS.pack(blocks, bfree, bavail, files, ffree, bsize, namelen, frsize, 0, 0, 0, 0, 0, 0, 0)


def pack_init_out(minor, max_readahead, flags, max_background, congestion_threshold, max_write, time_gran, max_pages):
    return INIT_OUT.pack(KERNEL_MAJOR, minor, max_readahead, flags & 0xFFFFFFFF, max_background, congestion_threshold, max_write,
                         time_gran, max_pages, 0, 0, 0, 0, *([0] * 11))


def parse_init_in(body):
    """(major, minor, max_readahead, flags) of the kernel's INIT request; shorter bodies of very old kernels are refused."""
    if len(body) < INIT_IN.size:
        raise ProtocolError("INIT request too short")
    return INIT_IN.unpack_from(body, 0)
