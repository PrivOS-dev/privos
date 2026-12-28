"""The crypto primitives of pvault. Nothing here is new: AES-256-GCM, Argon2id, HKDF-SHA-256, HMAC-SHA-256, system randomness.

Backends, in this order:
  1. OpenSSL's libcrypto through `ctypes` (PrivOS ships it; no Python package needed). Needs OpenSSL 3.2 or newer for Argon2id.
  2. The Python `cryptography` package, if there is no usable libcrypto.
The backend runs a known-answer self-test before its first use. A backend that fails it is never used. Set PVAULT_LIBCRYPTO to a
path to force a particular libcrypto, PVAULT_CRYPTO=openssl|cryptography to force a backend (tests do that to compare them).
"""
import ctypes as C
import ctypes.util
import hashlib
import hmac
import os
import threading

from .errors import CryptoUnavailable, IntegrityError, PVaultError

KEY_LEN = 32
NONCE_LEN = 12
TAG_LEN = 16
MAX_AEAD_LEN = 1 << 30            # one AEAD call never gets more than this (chunks are at most 4 MiB)

_random = os.urandom              # tests may swap this for a deterministic source (set_random_source)


def random_bytes(n):
    return _random(n)


def set_random_source(fn):
    """Tests only: replace the randomness source (None restores the system one)."""
    global _random
    _random = fn or os.urandom


def _need_bytes(*items):
    # hmac.new(key, None) silently means "empty message": a wiped or missing key must fail loudly instead
    for x in items:
        if not isinstance(x, (bytes, bytearray, memoryview)):
            raise TypeError("expected bytes, got %s" % type(x).__name__)


def hmac_sha256(key, data):
    _need_bytes(key, data)
    return hmac.new(key, data, hashlib.sha256).digest()


def hkdf_sha256(ikm, salt, info, length):
    """RFC 5869 HKDF with SHA-256 (pure Python on top of the standard library's HMAC)."""
    _need_bytes(ikm, salt, info)
    if length > 255 * 32:
        raise ValueError("HKDF output too long")
    prk = hmac.new(salt if salt else b"\0" * 32, ikm, hashlib.sha256).digest()
    okm, t, i = b"", b"", 1
    while len(okm) < length:
        t = hmac.new(prk, t + info + bytes([i]), hashlib.sha256).digest()
        okm += t
        i += 1
    return okm[:length]


def constant_time_equal(a, b):
    return hmac.compare_digest(a, b)


# ----------------------------------------------------------------------------------------------------------------------
class _OSSL_PARAM(C.Structure):
    _fields_ = [("key", C.c_char_p), ("data_type", C.c_uint), ("data", C.c_void_p),
                ("data_size", C.c_size_t), ("return_size", C.c_size_t)]


_UINT, _OCT = 2, 5                                    # OSSL_PARAM_UNSIGNED_INTEGER, OSSL_PARAM_OCTET_STRING
_UNMODIFIED = C.c_size_t(-1).value
_CTRL_SET_IVLEN, _CTRL_GET_TAG, _CTRL_SET_TAG = 0x9, 0x10, 0x11


def _addr(b):
    """Address of the data inside a bytes object (valid while the object lives; nothing is copied)."""
    return C.cast(C.c_char_p(b), C.c_void_p).value


class _OpenSSL:
    name = "openssl"

    def __init__(self, path):
        L = self.L = C.CDLL(path)
        vp, cp, ci = C.c_void_p, C.c_char_p, C.c_int
        pi = C.POINTER(ci)

        def sig(fname, res, *args):
            f = getattr(L, fname)
            f.restype = res
            f.argtypes = list(args)
            return f
        self.path = path
        self.version = sig("OpenSSL_version", cp, ci)(0).decode()
        self._err_get = sig("ERR_get_error", C.c_ulong)
        self._err_str = sig("ERR_error_string_n", None, C.c_ulong, C.c_char_p, C.c_size_t)
        self._kdf_fetch = sig("EVP_KDF_fetch", vp, vp, cp, cp)
        self._kdf_new = sig("EVP_KDF_CTX_new", vp, vp)
        self._kdf_free = sig("EVP_KDF_CTX_free", None, vp)
        self._kdf_free_alg = sig("EVP_KDF_free", None, vp)
        self._kdf_derive = sig("EVP_KDF_derive", ci, vp, vp, C.c_size_t, vp)
        try:
            self._set_max_threads = sig("OSSL_set_max_threads", ci, vp, C.c_uint64)
        except AttributeError:
            self._set_max_threads = None
        fetch = sig("EVP_CIPHER_fetch", vp, vp, cp, cp)
        self._c_new = sig("EVP_CIPHER_CTX_new", vp)
        self._c_free = sig("EVP_CIPHER_CTX_free", None, vp)
        self._c_ctrl = sig("EVP_CIPHER_CTX_ctrl", ci, vp, ci, ci, vp)
        self._e_init = sig("EVP_EncryptInit_ex2", ci, vp, vp, vp, vp, vp)
        self._e_upd = sig("EVP_EncryptUpdate", ci, vp, vp, pi, vp, ci)
        self._e_fin = sig("EVP_EncryptFinal_ex", ci, vp, vp, pi)
        self._d_init = sig("EVP_DecryptInit_ex2", ci, vp, vp, vp, vp, vp)
        self._d_upd = sig("EVP_DecryptUpdate", ci, vp, vp, pi, vp, ci)
        self._d_fin = sig("EVP_DecryptFinal_ex", ci, vp, vp, pi)
        self._gcm = fetch(None, b"AES-256-GCM", None)
        if not self._gcm:
            raise CryptoUnavailable("AES-256-GCM is not available in %s" % path)
        kdf = self._kdf_fetch(None, b"ARGON2ID", None)
        if not kdf:
            self._err()
            raise CryptoUnavailable("Argon2id is not available in %s (%s; needs OpenSSL 3.2 or newer)" % (path, self.version))
        self._kdf_free_alg(kdf)
        self._cpus = max(1, os.cpu_count() or 1)

    def _err(self):
        out = []
        while True:
            e = self._err_get()
            if not e:
                break
            b = C.create_string_buffer(256)
            self._err_str(e, b, 256)
            out.append(b.value.decode(errors="replace"))
        return "; ".join(out)

    def argon2id(self, password, salt, t, m_kib, p, length, secret=b"", ad=b""):
        kdf = self._kdf_fetch(None, b"ARGON2ID", None)
        if not kdf:
            raise CryptoUnavailable("Argon2id is not available: " + self._err())
        ctx = self._kdf_new(kdf)
        try:
            keep, arr = [], []

            def octets(name, data):
                buf = C.create_string_buffer(max(len(data), 1))
                C.memmove(buf, data, len(data))
                keep.append(buf)
                arr.append(_OSSL_PARAM(name, _OCT, C.cast(buf, C.c_void_p), len(data), _UNMODIFIED))

            def uint(name, v):
                x = C.c_uint32(v)
                keep.append(x)
                arr.append(_OSSL_PARAM(name, _UINT, C.cast(C.byref(x), C.c_void_p), 4, _UNMODIFIED))
            octets(b"pass", password)
            octets(b"salt", salt)
            if secret:
                octets(b"secret", secret)
            if ad:
                octets(b"ad", ad)
            threads = min(p, self._cpus)
            uint(b"iter", t)
            uint(b"memcost", m_kib)
            uint(b"lanes", p)
            uint(b"threads", threads)
            arr.append(_OSSL_PARAM(None, 0, None, 0, 0))
            params = (_OSSL_PARAM * len(arr))(*arr)
            out = C.create_string_buffer(length)
            if threads > 1 and self._set_max_threads:
                self._set_max_threads(None, threads)
            if self._kdf_derive(ctx, out, length, params) != 1:
                raise PVaultError("Argon2id failed (not enough memory for the chosen cost?): " + self._err())
            return C.string_at(out, length)
        finally:
            self._kdf_free(ctx)
            self._kdf_free_alg(kdf)

    def seal(self, key, nonce, pt, aad):
        n = len(pt)
        ctx = self._c_new()
        if not ctx:
            raise CryptoUnavailable("cannot allocate a cipher context")
        try:
            out = C.create_string_buffer(n + TAG_LEN)
            outl = C.c_int(0)
            if (self._e_init(ctx, self._gcm, None, None, None) != 1
                    or self._c_ctrl(ctx, _CTRL_SET_IVLEN, NONCE_LEN, None) != 1
                    or self._e_init(ctx, None, _addr(key), _addr(nonce), None) != 1):
                raise CryptoUnavailable("AES-GCM setup failed: " + self._err())
            if aad and self._e_upd(ctx, None, C.byref(outl), _addr(aad), len(aad)) != 1:
                raise CryptoUnavailable("AES-GCM failed: " + self._err())
            if n and self._e_upd(ctx, out, C.byref(outl), _addr(pt), n) != 1:
                raise CryptoUnavailable("AES-GCM failed: " + self._err())
            if (self._e_fin(ctx, C.byref(out, n), C.byref(outl)) != 1
                    or self._c_ctrl(ctx, _CTRL_GET_TAG, TAG_LEN, C.byref(out, n)) != 1):
                raise CryptoUnavailable("AES-GCM failed: " + self._err())
            return C.string_at(out, n + TAG_LEN)
        finally:
            self._c_free(ctx)

    def open(self, key, nonce, sealed, aad):
        n = len(sealed) - TAG_LEN
        ctx = self._c_new()
        if not ctx:
            raise CryptoUnavailable("cannot allocate a cipher context")
        try:
            out = C.create_string_buffer(n + TAG_LEN)
            outl = C.c_int(0)
            if (self._d_init(ctx, self._gcm, None, None, None) != 1
                    or self._c_ctrl(ctx, _CTRL_SET_IVLEN, NONCE_LEN, None) != 1
                    or self._d_init(ctx, None, _addr(key), _addr(nonce), None) != 1):
                raise CryptoUnavailable("AES-GCM setup failed: " + self._err())
            if aad and self._d_upd(ctx, None, C.byref(outl), _addr(aad), len(aad)) != 1:
                raise CryptoUnavailable("AES-GCM failed: " + self._err())
            if n and self._d_upd(ctx, out, C.byref(outl), _addr(sealed), n) != 1:
                raise CryptoUnavailable("AES-GCM failed: " + self._err())
            if self._c_ctrl(ctx, _CTRL_SET_TAG, TAG_LEN, _addr(sealed) + n) != 1:
                raise CryptoUnavailable("AES-GCM failed: " + self._err())
            if self._d_fin(ctx, C.byref(out, n), C.byref(outl)) != 1:
                self._err()                                   # empty the error queue
                C.memset(out, 0, n + TAG_LEN)
                raise IntegrityError("authentication failed")
            return C.string_at(out, n)
        finally:
            self._c_free(ctx)


class _Cryptography:
    name = "cryptography"

    def __init__(self):
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from cryptography.hazmat.primitives.kdf.argon2 import Argon2id
        from cryptography.exceptions import InvalidTag
        self._AESGCM, self._Argon2id, self._InvalidTag = AESGCM, Argon2id, InvalidTag
        self.version = "python-cryptography"

    def argon2id(self, password, salt, t, m_kib, p, length, secret=b"", ad=b""):
        return self._Argon2id(salt=salt, length=length, iterations=t, lanes=p, memory_cost=m_kib,
                              ad=ad or None, secret=secret or None).derive(password)

    def seal(self, key, nonce, pt, aad):
        return self._AESGCM(key).encrypt(nonce, pt, aad or None)

    def open(self, key, nonce, sealed, aad):
        try:
            return self._AESGCM(key).decrypt(nonce, sealed, aad or None)
        except self._InvalidTag:
            raise IntegrityError("authentication failed") from None


# ---- known answers, checked before a backend is used ------------------------------------------------------------------
def _selftest(b):
    k = bytes.fromhex("feffe9928665731c6d6a8f9467308308feffe9928665731c6d6a8f9467308308")
    iv = bytes.fromhex("cafebabefacedbaddecaf888")
    pt = bytes.fromhex("d9313225f88406e5a55909c5aff5269a86a7a9531534f7da2e4c303d8a318a721c3c0c95956809532fcf0e2449a6b525b16aedf5aa0de657ba637b39")
    aad = bytes.fromhex("feedfacedeadbeeffeedfacedeadbeefabaddad2")
    want = bytes.fromhex("522dc1f099567d07f47f37a32a84427d643a8cdcbfe5c0c97598a2bd2555d1aa8cb08e48590dbb3da7b08b1056828838c5f61e6393ba7a0abcc9f662"
                         "76fc6ece0f4e1768cddf8853bb2d551b")                      # NIST/McGrew-Viega test case 16
    ok = b.seal(k, iv, pt, aad) == want and b.open(k, iv, want, aad) == pt
    ok = ok and b.seal(bytes(32), bytes(12), b"", b"").hex() == "530f8afbc74536b9a963b4f1c4cb738b"          # test case 13
    ok = ok and b.seal(bytes(32), bytes(12), bytes(16), b"").hex() == "cea7403d4d606b6e074ec5d3baf39d18d0d1c8a799996bf0265b98b5d48ab919"   # case 14
    try:
        b.open(k, iv, want[:-1] + bytes([want[-1] ^ 1]), aad)
        ok = False
    except IntegrityError:
        pass
    tag = b.argon2id(b"\x01" * 32, b"\x02" * 16, 3, 32, 4, 32, secret=b"\x03" * 8, ad=b"\x04" * 12)     # RFC 9106, 5.3
    ok = ok and tag.hex() == "0d640df58d78766c08c037a34a8b53c9d01ef0452d75b65eb52520e96b01e659"
    okm = hkdf_sha256(bytes([0x0b] * 22), bytes(range(13)), bytes.fromhex("f0f1f2f3f4f5f6f7f8f9"), 42)       # RFC 5869, A.1
    ok = ok and okm.hex() == "3cb25f25faacd57a90434f64d0362f2a2d2d0a90cf1a5a4c5db02d56ecc4c5bf34007208d5b887185865"
    if not ok:
        raise CryptoUnavailable("the self-test of the %s backend failed: it is not used" % b.name)


_lock = threading.Lock()
_backend_obj = None


def _candidates():
    forced = os.environ.get("PVAULT_LIBCRYPTO")
    if forced:
        yield forced
        return
    for name in ("libcrypto.so.4", "libcrypto.so.3", "libcrypto.so"):
        yield name
    found = ctypes.util.find_library("crypto")
    if found:
        yield found


def _load():
    want = os.environ.get("PVAULT_CRYPTO", "")
    problems = []
    if want in ("", "openssl"):
        for path in _candidates():
            try:
                b = _OpenSSL(path)
                _selftest(b)
                return b
            except (OSError, AttributeError, CryptoUnavailable) as e:
                problems.append("%s: %s" % (path, e))
    if want in ("", "cryptography"):
        try:
            b = _Cryptography()
            _selftest(b)
            return b
        except (ImportError, CryptoUnavailable) as e:
            problems.append("cryptography: %s" % e)
    raise CryptoUnavailable("no usable crypto library (" + "; ".join(problems) + ")")


def backend():
    global _backend_obj
    if _backend_obj is None:
        with _lock:
            if _backend_obj is None:
                _backend_obj = _load()
    return _backend_obj


def use_backend(name):
    """Tests: switch the backend ('openssl' or 'cryptography'); returns the previous object so it can be restored."""
    global _backend_obj
    prev = _backend_obj
    old = os.environ.get("PVAULT_CRYPTO")
    os.environ["PVAULT_CRYPTO"] = name
    try:
        with _lock:
            _backend_obj = _load()
    finally:
        if old is None:
            os.environ.pop("PVAULT_CRYPTO", None)
        else:
            os.environ["PVAULT_CRYPTO"] = old
    return prev


def restore_backend(prev):
    global _backend_obj
    _backend_obj = prev


def backend_name():
    b = backend()
    return "%s (%s)" % (b.name, b.version)


def argon2id(password, salt, t, m_kib, p, length=32):
    """Argon2id (RFC 9106) with the given cost: t passes, m_kib KiB of memory, p lanes. No secret, no associated data."""
    if not (1 <= p <= 255 and t >= 1 and m_kib >= 8 * p and len(salt) >= 8 and 4 <= length <= 1024):
        raise ValueError("bad Argon2id parameters")
    return backend().argon2id(bytes(password), bytes(salt), t, m_kib, p, length)


def aead_seal(key, nonce, plaintext, aad=b""):
    """AES-256-GCM. Returns ciphertext followed by the 16-byte tag."""
    if len(key) != KEY_LEN or len(nonce) != NONCE_LEN or len(plaintext) >= MAX_AEAD_LEN:
        raise ValueError("bad AEAD input sizes")
    return backend().seal(bytes(key), bytes(nonce), bytes(plaintext), bytes(aad))


def aead_open(key, nonce, sealed, aad=b""):
    """Verify and decrypt. Raises IntegrityError when the tag does not match; never returns unauthenticated data."""
    if len(key) != KEY_LEN or len(nonce) != NONCE_LEN or len(sealed) >= MAX_AEAD_LEN:
        raise ValueError("bad AEAD input sizes")
    if len(sealed) < TAG_LEN:
        raise IntegrityError("authentication failed (too short)")
    return backend().open(bytes(key), bytes(nonce), bytes(sealed), bytes(aad))
