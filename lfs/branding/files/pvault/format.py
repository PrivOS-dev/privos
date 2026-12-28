"""Byte layouts of pvault, format version 1. Pure encoding and decoding: no keys, no files. FORMAT.md is the specification;
tests/test_spec.py checks that the constants below and the ones in FORMAT.md agree. All integers are big-endian.

CONSTANTS
"""
import struct
from collections import namedtuple

from .errors import FormatError, IntegrityError

VERSION = 1

HDR_MAGIC = b"PVLT"
OBJ_MAGIC = b"PVOB"
DIR_MAGIC = b"PVDR"
ROOT_MAGIC = b"PVRT"

KEY_LEN = 32
NONCE_LEN = 12
TAG_LEN = 16
ID_LEN = 16
OBJ_SALT_LEN = 32
SLOT_SALT_LEN = 16

CHUNK_LOG2_MIN = 10
CHUNK_LOG2_MAX = 22
CHUNK_LOG2_DEFAULT = 16
CHUNK_OVERHEAD = NONCE_LEN + TAG_LEN

HDR_FIXED_LEN = 32
SLOT_LEN = 96
HDR_MAC_LEN = 32
MAX_SLOTS = 4
SLOT_PASSWORD = 1
SLOT_RECOVERY = 2
KDF_MIN_M_KIB = 8
KDF_MAX_M_KIB = 2 * 1024 * 1024
KDF_MAX_T = 64
KDF_MAX_P = 16

OBJ_HDR_LEN = 40
OBJ_FILE = 1
OBJ_DIR = 2

DIR_HDR_LEN = 20
DIR_ENTRY_FIXED = 35
DIR_FLAG_ROOT = 1
KIND_FILE = 1
KIND_DIR = 2
MAX_NAME_LEN = 255
MAX_MODE = 0o7777

ROOT_LEN = 68
ROOT_PLAIN_LEN = 32
MAX_CHUNKS = 1 << 32

_HDR_FIXED = struct.Struct(">4sHH16sBBI2s")
_SLOT = struct.Struct(">B3sIII16s12s32s16s4s")
_OBJ_HDR = struct.Struct(">4sBBBB32s")
_DIR_HDR = struct.Struct(">4sBBHQI")
_ENTRY = struct.Struct(">B16sQqH")
_ROOT_HDR = struct.Struct(">4sB3s12s")
_ROOT_PLAIN = struct.Struct(">16sQq")
assert _HDR_FIXED.size == HDR_FIXED_LEN and _SLOT.size == SLOT_LEN and _OBJ_HDR.size == OBJ_HDR_LEN
assert _DIR_HDR.size == DIR_HDR_LEN and _ENTRY.size == DIR_ENTRY_FIXED - 0 and _ROOT_PLAIN.size == ROOT_PLAIN_LEN
assert _ROOT_HDR.size + ROOT_PLAIN_LEN + TAG_LEN == ROOT_LEN

Slot = namedtuple("Slot", "type m_kib t p salt nonce wrapped tag")
Header = namedtuple("Header", "version vault_id chunk_log2 hdr_gen slots mac fixed raw")
Entry = namedtuple("Entry", "name kind id size mtime_ns mode")


# Domain-separation labels: every key and every authenticated block is bound to what it is for (see FORMAT.md section 5)
LABEL_HEADER_MAC = b"pvault/v1/header-mac"
LABEL_DATA = b"pvault/v1/data"
LABEL_ROOT_KEY = b"pvault/v1/root"
LABEL_OBJECT = b"pvault/v1/object"
LABEL_SLOT = b"pvault/v1/slot\0"
LABEL_ROOT_AAD = b"pvault/v1/root\0"
LABEL_RECOVERY_KEK = b"pvault/v1/recovery-kek"
LABEL_RECOVERY_CHECK = b"pvault/v1/recovery-check\0"

# ---- file names -------------------------------------------------------------------------------------------------------
def name_problem(name):
    """None when `name` (bytes) is a legal entry name, else a short reason."""
    if not name:
        return "empty name"
    if len(name) > MAX_NAME_LEN:
        return "name longer than %d bytes" % MAX_NAME_LEN
    if b"/" in name or b"\0" in name:
        return "name contains / or NUL"
    if name in (b".", b".."):
        return "name is . or .."
    return None


# ---- header and key slots ---------------------------------------------------------------------------------------------
def encode_fixed(vault_id, chunk_log2, nslots, hdr_gen):
    return _HDR_FIXED.pack(HDR_MAGIC, VERSION, 0, vault_id, chunk_log2, nslots, hdr_gen, b"\0\0")


def slot_public(typ, m_kib, t, p, salt):
    """The first 32 bytes of a slot: everything except the wrapped key (it is part of what the slot's tag authenticates)."""
    return struct.pack(">B3sIII16s", typ, b"\0\0\0", m_kib, t, p, salt)


def encode_slot(s):
    return _SLOT.pack(s.type, b"\0\0\0", s.m_kib, s.t, s.p, s.salt, s.nonce, s.wrapped, s.tag, b"\0\0\0\0")


def slot_aad(vault_id, chunk_log2, pub):
    """What a key slot's own AES-GCM tag authenticates: the vault it belongs to and the slot's public fields (type, costs, salt).

    Not the slot's position and not the header counter, so slots can be added, removed or re-ordered without re-wrapping the others;
    the header MAC (checked after unlocking) covers the whole header, order included.
    """
    return LABEL_SLOT + vault_id + bytes([chunk_log2]) + pub


def parse_header(raw):
    """Structural checks only (the MAC is checked after unlocking). Raises FormatError."""
    raw = bytes(raw)
    if len(raw) < HDR_FIXED_LEN + SLOT_LEN + HDR_MAC_LEN:
        raise FormatError("header too short")
    magic, version, flags, vault_id, chunk_log2, nslots, hdr_gen, rsv = _HDR_FIXED.unpack_from(raw, 0)
    if magic != HDR_MAGIC:
        raise FormatError("not a pvault header")
    if version != VERSION:
        raise FormatError("unsupported pvault version %d (this code reads version %d)" % (version, VERSION))
    if flags != 0 or rsv != b"\0\0":
        raise FormatError("unknown header flags")
    if not CHUNK_LOG2_MIN <= chunk_log2 <= CHUNK_LOG2_MAX:
        raise FormatError("chunk size out of range")
    if not 1 <= nslots <= MAX_SLOTS:
        raise FormatError("bad number of key slots")
    if len(raw) != HDR_FIXED_LEN + nslots * SLOT_LEN + HDR_MAC_LEN:
        raise FormatError("header length does not match the number of slots")
    slots = []
    for i in range(nslots):
        off = HDR_FIXED_LEN + i * SLOT_LEN
        typ, r1, m, t, p, salt, nonce, wrapped, tag, r2 = _SLOT.unpack_from(raw, off)
        if r1 != b"\0\0\0" or r2 != b"\0\0\0\0":
            raise FormatError("reserved slot bytes are not zero")
        if typ == SLOT_PASSWORD:
            if not (KDF_MIN_M_KIB <= m <= KDF_MAX_M_KIB and 1 <= t <= KDF_MAX_T and 1 <= p <= KDF_MAX_P and m >= 8 * p):
                raise FormatError("password slot asks for key-derivation costs outside the allowed range")
        elif typ == SLOT_RECOVERY:
            if (m, t, p) != (0, 0, 0):
                raise FormatError("recovery slot has key-derivation fields")
        else:
            raise FormatError("unknown key slot type %d" % typ)
        slots.append(Slot(typ, m, t, p, salt, nonce, wrapped, tag))
    return Header(version, vault_id, chunk_log2, hdr_gen, slots, raw[-HDR_MAC_LEN:], raw[:HDR_FIXED_LEN], raw)


def header_body(raw):
    """The part of the header the MAC covers."""
    return raw[:-HDR_MAC_LEN]


# ---- objects ----------------------------------------------------------------------------------------------------------
def encode_obj_header(otype, chunk_log2, salt):
    return _OBJ_HDR.pack(OBJ_MAGIC, VERSION, otype, chunk_log2, 0, salt)


def parse_obj_header(raw):
    """-> (type, chunk_log2, salt). Raises FormatError."""
    if len(raw) != OBJ_HDR_LEN:
        raise FormatError("object header has the wrong length")
    magic, version, otype, chunk_log2, rsv, salt = _OBJ_HDR.unpack(raw)
    if magic != OBJ_MAGIC:
        raise FormatError("not a pvault object")
    if version != VERSION:
        raise FormatError("unsupported object version %d" % version)
    if otype not in (OBJ_FILE, OBJ_DIR) or rsv != 0:
        raise FormatError("unknown object type")
    if not CHUNK_LOG2_MIN <= chunk_log2 <= CHUNK_LOG2_MAX:
        raise FormatError("chunk size out of range")
    return otype, chunk_log2, salt


def chunk_aad(obj_header, index, final):
    return obj_header + struct.pack(">QB", index, 1 if final else 0)


def chunk_layout(host_size, chunk_log2):
    """From the size of an object file: (plaintext size, number of chunks). The last chunk is the final one.

    Raises IntegrityError for a size no valid writer can produce (truncated, or an empty last chunk after other chunks).
    """
    cs = 1 << chunk_log2
    body = host_size - OBJ_HDR_LEN
    if body < CHUNK_OVERHEAD:
        raise IntegrityError("object is truncated")
    n_full, rem = divmod(body, cs + CHUNK_OVERHEAD)
    if rem == 0:
        return n_full * cs, n_full
    if rem < CHUNK_OVERHEAD or (rem == CHUNK_OVERHEAD and n_full > 0):
        raise IntegrityError("object has a size no valid writer produces (truncated or extended)")
    return n_full * cs + rem - CHUNK_OVERHEAD, n_full + 1


# ---- directory bodies -------------------------------------------------------------------------------------------------
def encode_dir(entries, generation, is_root):
    entries = sorted(entries, key=lambda e: e.name)
    out = [_DIR_HDR.pack(DIR_MAGIC, VERSION, DIR_FLAG_ROOT if is_root else 0, 0, generation, len(entries))]
    prev = None
    for e in entries:
        why = name_problem(e.name)
        if why or e.name == prev:
            raise FormatError("cannot encode directory: %s" % (why or "duplicate name"))
        if e.kind not in (KIND_FILE, KIND_DIR) or len(e.id) != ID_LEN or not 0 <= e.mode <= MAX_MODE or e.size < 0:
            raise FormatError("cannot encode directory entry %r" % (e.name,))
        if e.kind == KIND_DIR and e.size != 0:
            raise FormatError("directory entries have size 0")
        out.append(struct.pack(">H", len(e.name)) + e.name + _ENTRY.pack(e.kind, e.id, e.size, e.mtime_ns, e.mode))
        prev = e.name
    return b"".join(out)


def decode_dir(body):
    """-> (generation, is_root, [Entry]). Strict: sorted, unique, valid names, nothing left over. Raises FormatError."""
    if len(body) < DIR_HDR_LEN:
        raise FormatError("directory body too short")
    magic, version, flags, rsv, generation, count = _DIR_HDR.unpack_from(body, 0)
    if magic != DIR_MAGIC or version != VERSION or rsv != 0 or flags & ~DIR_FLAG_ROOT:
        raise FormatError("not a valid directory body")
    pos, prev, entries = DIR_HDR_LEN, None, []
    if count * (2 + DIR_ENTRY_FIXED + 1) > len(body):
        raise FormatError("directory claims more entries than it has room for")
    for _ in range(count):
        if pos + 2 > len(body):
            raise FormatError("directory body is truncated")
        (n,) = struct.unpack_from(">H", body, pos)
        pos += 2
        if pos + n + DIR_ENTRY_FIXED > len(body):
            raise FormatError("directory body is truncated")
        name = bytes(body[pos:pos + n])
        pos += n
        kind, cid, size, mtime, mode = _ENTRY.unpack_from(body, pos)
        pos += DIR_ENTRY_FIXED
        why = name_problem(name)
        if why:
            raise FormatError("directory has a bad name: " + why)
        if prev is not None and name <= prev:
            raise FormatError("directory entries are not sorted and unique")
        if kind not in (KIND_FILE, KIND_DIR) or mode > MAX_MODE or (kind == KIND_DIR and size != 0):
            raise FormatError("directory entry has bad fields")
        entries.append(Entry(name, kind, cid, size, mtime, mode))
        prev = name
    if pos != len(body):
        raise FormatError("directory body has trailing bytes")
    return generation, bool(flags & DIR_FLAG_ROOT), entries


# ---- the root pointer file --------------------------------------------------------------------------------------------
def root_aad(vault_id):
    return LABEL_ROOT_AAD + vault_id


def encode_root(nonce, sealed):
    """`sealed` = AES-GCM output (32 bytes of payload + tag)."""
    return _ROOT_HDR.pack(ROOT_MAGIC, VERSION, b"\0\0\0", nonce) + sealed


def parse_root(raw):
    """-> (nonce, sealed). Raises FormatError."""
    if len(raw) != ROOT_LEN:
        raise FormatError("root pointer has the wrong length")
    magic, version, rsv, nonce = _ROOT_HDR.unpack_from(raw, 0)
    if magic != ROOT_MAGIC or version != VERSION or rsv != b"\0\0\0":
        raise FormatError("not a valid root pointer")
    return nonce, raw[_ROOT_HDR.size:]


def encode_root_plain(root_id, generation, commit_time_ns):
    return _ROOT_PLAIN.pack(root_id, generation, commit_time_ns)


def decode_root_plain(plain):
    return _ROOT_PLAIN.unpack(plain)


# ---- names of things on disk ------------------------------------------------------------------------------------------
HEADER_FILE = "pvault.hdr"
HEADER_BACKUP = "pvault.hdr.bak"
ROOT_FILE = "root"
LOCK_FILE = "lock"
OBJECT_DIR = "d"
TMP_DIR = "tmp"
OPEN_MARKER = "tmp/OPEN"


def object_rel(obj_id):
    h = obj_id.hex()
    return "%s/%s/%s" % (OBJECT_DIR, h[:2], h[2:])
