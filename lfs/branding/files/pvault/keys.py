"""Key handling of pvault: password and recovery key slots, the key hierarchy, key-derivation costs."""
import base64
import binascii
import hashlib
import hmac
import os
import unicodedata
from collections import namedtuple

from . import crypto
from . import format as fmt
from .errors import IntegrityError, VaultClosedError

KdfParams = namedtuple("KdfParams", "m_kib t p")
DEFAULT_KDF = KdfParams(262144, 3, 4)          # 256 MiB, 3 passes, 4 lanes (RFC 9106 asks for at least 64 MiB and 3 passes)
MIN_KDF = KdfParams(65536, 2, 1)               # what create() accepts unless the caller says `weak=True` (tests do)


def mem_total_kib():
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemTotal:"):
                    return int(line.split()[1])
    except (OSError, ValueError):
        pass
    return 2 * 1024 * 1024


def suggest_kdf():
    """The default cost, lowered on small machines (an eighth of the RAM at most, never below 64 MiB)."""
    m = DEFAULT_KDF.m_kib
    cap = mem_total_kib() // 8
    while m > cap and m > MIN_KDF.m_kib:
        m //= 2
    return KdfParams(m, DEFAULT_KDF.t, DEFAULT_KDF.p)


def check_kdf(kdf, weak=False):
    """Raise ValueError for costs the format cannot store, or (unless weak) that are too cheap to be a good idea."""
    m, t, p = kdf
    if not (fmt.KDF_MIN_M_KIB <= m <= fmt.KDF_MAX_M_KIB and 1 <= t <= fmt.KDF_MAX_T and 1 <= p <= fmt.KDF_MAX_P and m >= 8 * p):
        raise ValueError("key-derivation cost outside what the format allows")
    if not weak and (m < MIN_KDF.m_kib or t < MIN_KDF.t):
        raise ValueError("key-derivation cost is too low (at least %d MiB and %d passes)" % (MIN_KDF.m_kib // 1024, MIN_KDF.t))


def normalize_password(password):
    """NFKC-normalized UTF-8, so the same password typed on another keyboard or input method still works."""
    if isinstance(password, bytes):
        password = password.decode("utf-8")
    if not password:
        raise ValueError("the password is empty")
    return unicodedata.normalize("NFKC", password).encode("utf-8")


class KeyRing:
    """Everything derived from the master key. `wipe()` drops the references (Python cannot promise to scrub memory)."""

    def __init__(self, master_key, vault_id):
        self.vault_id = vault_id
        self.master_key = master_key
        self.k_hdr = crypto.hkdf_sha256(master_key, vault_id, fmt.LABEL_HEADER_MAC, 32)
        self.k_data = crypto.hkdf_sha256(master_key, vault_id, fmt.LABEL_DATA, 32)
        self.k_root = crypto.hkdf_sha256(master_key, vault_id, fmt.LABEL_ROOT_KEY, 32)

    def _need_keys(self):
        if self.k_data is None:
            raise VaultClosedError("the keys were wiped: the vault is locked")

    def object_key(self, obj_id, salt):
        """The key of one object: bound to this vault, to the object's random salt and to its id."""
        self._need_keys()
        return crypto.hkdf_sha256(self.k_data, salt, fmt.LABEL_OBJECT + obj_id, 32)

    def header_mac(self, body):
        self._need_keys()
        return crypto.hmac_sha256(self.k_hdr, body)

    def wipe(self):
        self.master_key = self.k_hdr = self.k_data = self.k_root = None


# ---- slots ------------------------------------------------------------------------------------------------------------
def _wrap(kek, master_key, vault_id, chunk_log2, typ, m, t, p, salt):
    nonce = crypto.random_bytes(fmt.NONCE_LEN)
    pub = fmt.slot_public(typ, m, t, p, salt)
    sealed = crypto.aead_seal(kek, nonce, master_key, fmt.slot_aad(vault_id, chunk_log2, pub))
    return fmt.Slot(typ, m, t, p, salt, nonce, sealed[:fmt.KEY_LEN], sealed[fmt.KEY_LEN:])


def password_kek(password, slot):
    return crypto.argon2id(normalize_password(password), slot.salt, slot.t, slot.m_kib, slot.p, 32)


def recovery_kek(recovery_key, salt):
    return crypto.hkdf_sha256(recovery_key, salt, fmt.LABEL_RECOVERY_KEK, 32)


def make_password_slot(master_key, password, kdf, vault_id, chunk_log2):
    salt = crypto.random_bytes(fmt.SLOT_SALT_LEN)
    kek = crypto.argon2id(normalize_password(password), salt, kdf.t, kdf.m_kib, kdf.p, 32)
    return _wrap(kek, master_key, vault_id, chunk_log2, fmt.SLOT_PASSWORD, kdf.m_kib, kdf.t, kdf.p, salt)


def make_recovery_slot(master_key, recovery_key, vault_id, chunk_log2):
    salt = crypto.random_bytes(fmt.SLOT_SALT_LEN)
    return _wrap(recovery_kek(recovery_key, salt), master_key, vault_id, chunk_log2, fmt.SLOT_RECOVERY, 0, 0, 0, salt)


def unwrap(slot, kek, vault_id, chunk_log2):
    """The master key, or None when this KEK does not open the slot."""
    pub = fmt.slot_public(slot.type, slot.m_kib, slot.t, slot.p, slot.salt)
    try:
        return crypto.aead_open(kek, slot.nonce, slot.wrapped + slot.tag, fmt.slot_aad(vault_id, chunk_log2, pub))
    except IntegrityError:
        return None


# ---- the recovery key: 256 random bits, written as base32 groups with a checksum so a typo is noticed ----------------
def new_recovery_key():
    return crypto.random_bytes(32)


def _check(key):
    return hashlib.sha256(fmt.LABEL_RECOVERY_CHECK + key).digest()[:4]


def format_recovery_key(key):
    s = base64.b32encode(key + _check(key)).decode().rstrip("=")
    return "-".join(s[i:i + 4] for i in range(0, len(s), 4))


def parse_recovery_key(text):
    """The 32-byte key, or ValueError when the text is not a recovery key written by format_recovery_key (typo, wrong length)."""
    s = "".join(text.split()).replace("-", "").upper()
    try:
        raw = base64.b32decode(s + "=" * (-len(s) % 8))
    except (binascii.Error, ValueError):
        raise ValueError("this is not a recovery key") from None
    if len(raw) != 36 or not hmac.compare_digest(raw[32:], _check(raw[:32])):
        raise ValueError("this is not a valid recovery key (a typo, or the wrong length)")
    return raw[:32]
