"""Objects: one encrypted, authenticated file in d/ per file and per folder of the vault, written once and never modified.

An object is a 40-byte header (magic, version, type, chunk size, 32 random salt bytes) followed by chunks. A chunk is a random
12-byte nonce, up to 2^chunk_log2 bytes of AES-256-GCM ciphertext and a 16-byte tag. Its authenticated data are the object header,
the chunk number and a flag "this is the last chunk", so chunks cannot be reordered, dropped from the end, or moved to another
object. The object key is derived from the master key, the object's salt and the object's id, so an object only decrypts under
the id it was written for.
"""
import io
import os
import threading
from collections import OrderedDict

from . import crypto
from . import format as fmt
from .errors import FormatError, IntegrityError


class ObjectWriter:
    """Writes one object as a stream. Nothing is visible until finish() has flushed the file and renamed it into d/."""

    def __init__(self, fs, keys, chunk_log2, otype, obj_id=None):
        self.fs = fs
        self.cs = 1 << chunk_log2
        self.obj_id = obj_id or crypto.random_bytes(fmt.ID_LEN)
        salt = crypto.random_bytes(fmt.OBJ_SALT_LEN)
        self.header = fmt.encode_obj_header(otype, chunk_log2, salt)
        self.key = keys.object_key(self.obj_id, salt)
        self.size = 0
        self.index = 0
        self.buf = bytearray()
        self.done = False
        self.tmp = fs.create_tmp()
        try:
            self.tmp.write(self.header)
        except BaseException:
            self.tmp.abort()
            raise

    def _emit(self, chunk, final):
        if self.index >= fmt.MAX_CHUNKS:
            raise IntegrityError("object too large")
        nonce = crypto.random_bytes(fmt.NONCE_LEN)
        sealed = crypto.aead_seal(self.key, nonce, chunk, fmt.chunk_aad(self.header, self.index, final))
        self.tmp.write(nonce + sealed)
        self.index += 1

    def write(self, data):
        if self.done:
            raise ValueError("the object is already finished")
        self.size += len(data)
        self.buf += data
        n = len(self.buf)
        if n > self.cs:                                   # keep the last (possibly full) chunk back: it may turn out to be the final one
            mv, pos = memoryview(self.buf), 0
            try:
                while n - pos > self.cs:
                    self._emit(bytes(mv[pos:pos + self.cs]), False)
                    pos += self.cs
            finally:
                mv.release()
            del self.buf[:pos]

    def finish(self):
        """Seal the last chunk, flush, rename into place. Returns (object id, plaintext size)."""
        if self.done:
            raise ValueError("the object is already finished")
        try:
            self._emit(bytes(self.buf), True)
            self.fs.publish(self.tmp, fmt.object_rel(self.obj_id))
        except BaseException:
            self.abort()
            raise
        self.done = True
        self.buf = bytearray()
        return self.obj_id, self.size

    def abort(self):
        if not self.done:
            self.done = True
            self.tmp.abort()
        self.buf = bytearray()

    def __enter__(self):
        return self

    def __exit__(self, et, ev, tb):
        if et is not None:
            self.abort()
        return False


class ObjectReader(io.RawIOBase):
    """Random-access reader for one object. Every chunk is authenticated before a single byte of it is returned."""

    CACHE_CHUNKS = 4

    def __init__(self, fs, keys, obj_id, chunk_log2, expect_type):
        super().__init__()
        self._fd = None
        self.obj_id = obj_id
        self._fd = fs.open_fd(fmt.object_rel(obj_id))
        try:
            host_size = os.fstat(self._fd).st_size
            hdr = os.pread(self._fd, fmt.OBJ_HDR_LEN, 0)
            if len(hdr) != fmt.OBJ_HDR_LEN:
                raise IntegrityError("object is truncated")
            otype, cl, salt = fmt.parse_obj_header(hdr)
            if otype != expect_type:
                raise IntegrityError("object has the wrong type")
            if cl != chunk_log2:
                raise IntegrityError("object uses another chunk size than the vault")
            self.size, self.n_chunks = fmt.chunk_layout(host_size, cl)
            self._host_size = host_size
            self._cs = 1 << cl
            self._header = hdr
            self._key = keys.object_key(obj_id, salt)
        except BaseException:
            os.close(self._fd)
            self._fd = None
            raise
        self._pos = 0
        self._cache = OrderedDict()
        self._lock = threading.Lock()
        if self.size == 0:
            try:
                self._chunk(0)           # an empty object has nothing else to read, so authenticate its one (empty) chunk right away
            except BaseException:
                self.close()
                raise

    # ---- chunks ----
    def _chunk(self, i):
        with self._lock:
            c = self._cache.get(i)
            if c is not None:
                self._cache.move_to_end(i)
                return c
        if self._fd is None:
            raise ValueError("read from a closed object")
        enc = self._cs + fmt.CHUNK_OVERHEAD
        off = fmt.OBJ_HDR_LEN + i * enc
        final = i == self.n_chunks - 1
        want = (self._host_size - off) if final else enc
        raw = os.pread(self._fd, want, off)
        if len(raw) != want:
            raise IntegrityError("object changed or is truncated")
        pt = crypto.aead_open(self._key, raw[:fmt.NONCE_LEN], raw[fmt.NONCE_LEN:], fmt.chunk_aad(self._header, i, final))
        with self._lock:
            self._cache[i] = pt
            while len(self._cache) > self.CACHE_CHUNKS:
                self._cache.popitem(last=False)
        return pt

    def read_at(self, offset, n):
        """Up to n bytes starting at offset (fewer at the end of the object)."""
        if offset < 0 or n < 0:
            raise ValueError("negative offset or length")
        end = min(self.size, offset + n)
        if offset >= end:
            return b""
        first, last = offset // self._cs, (end - 1) // self._cs
        parts = []
        for i in range(first, last + 1):
            c = self._chunk(i)
            lo = offset - i * self._cs if i == first else 0
            hi = end - i * self._cs if i == last else len(c)
            parts.append(c[lo:hi])
        return parts[0] if len(parts) == 1 else b"".join(parts)

    def iter_chunks(self):
        """Every chunk in order, authenticated. Reading the whole object this way proves it is intact."""
        for i in range(self.n_chunks):
            c = self._chunk(i)
            with self._lock:
                self._cache.pop(i, None)
            yield c

    def verify(self):
        total = sum(len(c) for c in self.iter_chunks())
        if total != self.size:
            raise IntegrityError("object has an unexpected size")
        return total

    # ---- file-like interface ----
    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self._pos

    def seek(self, offset, whence=io.SEEK_SET):
        base = {io.SEEK_SET: 0, io.SEEK_CUR: self._pos, io.SEEK_END: self.size}[whence]
        if base + offset < 0:
            raise ValueError("negative seek position")
        self._pos = base + offset
        return self._pos

    def read(self, n=-1):
        if n is None or n < 0:
            n = max(0, self.size - self._pos)
        data = self.read_at(self._pos, n)
        self._pos += len(data)
        return data

    def readinto(self, b):
        data = self.read(len(b))
        b[:len(data)] = data
        return len(data)

    def close(self):
        if self._fd is not None:
            fd, self._fd = self._fd, None
            os.close(fd)
        self._key = None
        self._cache = OrderedDict()
        super().close()


# ---- the root pointer -------------------------------------------------------------------------------------------------
def prepare_root(fs, keys, root_id, generation, commit_ns):
    """Write the new root pointer to a temporary file (flushed, not yet renamed). Returns the TmpFile."""
    nonce = crypto.random_bytes(fmt.NONCE_LEN)
    sealed = crypto.aead_seal(keys.k_root, nonce, fmt.encode_root_plain(root_id, generation, commit_ns), fmt.root_aad(keys.vault_id))
    t = fs.create_tmp()
    try:
        t.write(fmt.encode_root(nonce, sealed))
        t.fsync()
    except BaseException:
        t.abort()
        raise
    return t


def read_root(fs, keys):
    """-> (root object id, generation, commit time in ns). Raises FormatError / IntegrityError."""
    try:
        raw = fs.read(fmt.ROOT_FILE, 4096)
    except FileNotFoundError:
        raise FormatError("the root pointer file is missing") from None
    nonce, sealed = fmt.parse_root(raw)
    return fmt.decode_root_plain(crypto.aead_open(keys.k_root, nonce, sealed, fmt.root_aad(keys.vault_id)))
