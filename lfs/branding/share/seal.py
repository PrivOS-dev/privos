"""ChaCha20-Poly1305 (RFC 8439) with OpenSSL's libcrypto, the counterpart of phone.js. (AES would be faster here, but it would have to be written in JavaScript
for the phone, and there it is slow and hard to get right.)"""
import ctypes as C

TAG = 16


class Broken(Exception):
    """not sealed with this key, or changed on the way"""


def _load():
    for name in ("libcrypto.so.4", "libcrypto.so.3"):              # (PrivOS has the first one)
        try:
            lib = C.CDLL(name)
            break
        except OSError:
            continue
    else:
        raise RuntimeError("no libcrypto")
    p, i, n = C.c_void_p, C.c_int, C.POINTER(C.c_int)
    for name, back, args in (("EVP_CIPHER_CTX_new", p, []), ("EVP_CIPHER_CTX_free", None, [p]), ("EVP_CIPHER_CTX_ctrl", i, [p, i, i, p]), ("EVP_chacha20_poly1305", p, []),
                             ("EVP_CipherInit_ex", i, [p, p, p, C.c_char_p, C.c_char_p, i]), ("EVP_CipherUpdate", i, [p, p, n, C.c_char_p, i]), ("EVP_CipherFinal_ex", i, [p, p, n])):
        f = getattr(lib, name)
        f.restype, f.argtypes = back, args
    return lib


_lib = _load()
_GET_TAG, _SET_TAG = 0x10, 0x11


def _run(key, nonce, data, tag):
    """tag: the mark to check, or None to seal -> (the other text, the mark)"""
    if len(key) != 32 or len(nonce) != 12:
        raise ValueError
    ctx = _lib.EVP_CIPHER_CTX_new()
    if not ctx:
        raise MemoryError
    try:
        out, n, mark = C.create_string_buffer(len(data) + TAG), C.c_int(0), C.create_string_buffer(tag or b"", TAG)
        ok = _lib.EVP_CipherInit_ex(ctx, _lib.EVP_chacha20_poly1305(), None, key, nonce, tag is None) == 1
        if ok and data:
            ok = _lib.EVP_CipherUpdate(ctx, out, C.byref(n), data, len(data)) == 1 and n.value == len(data)
        if ok and tag is not None:
            ok = _lib.EVP_CIPHER_CTX_ctrl(ctx, _SET_TAG, TAG, mark) == 1
        if not ok:
            raise RuntimeError("libcrypto")
        if _lib.EVP_CipherFinal_ex(ctx, C.byref(out, len(data)), C.byref(n)) != 1:
            raise Broken
        if tag is None and _lib.EVP_CIPHER_CTX_ctrl(ctx, _GET_TAG, TAG, mark) != 1:
            raise RuntimeError("libcrypto")
        return C.string_at(out, len(data)), C.string_at(mark, TAG)
    finally:
        _lib.EVP_CIPHER_CTX_free(ctx)


def seal(key, nonce, data):
    return b"".join(_run(key, nonce, bytes(data), None))


def unseal(key, nonce, sealed):
    if len(sealed) < TAG:
        raise Broken
    return _run(key, nonce, bytes(sealed[:-TAG]), bytes(sealed[-TAG:]))[0]


# the example of RFC 8439, 2.8.2 (without its extra data, which is not used here), and a mark that is wrong: checked at every start
def _check():
    k, n = bytes(range(0x80, 0xA0)), bytes.fromhex("070000004041424344454647")
    text = b"Ladies and Gentlemen of the class of '99: If I could offer you only one tip for the future, sunscreen would be it."
    s = seal(k, n, text)
    if s[:16].hex() != "d31a8d34648e60db7b86afbc53ef7ec2" or unseal(k, n, s) != text:
        raise RuntimeError("libcrypto does not do what it should")
    try:
        unseal(k, n, s[:-1] + bytes([s[-1] ^ 1]))
    except Broken:
        return
    raise RuntimeError("libcrypto does not check")


_check()
