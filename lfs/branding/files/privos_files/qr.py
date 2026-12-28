"""QR codes: making one (ISO/IEC 18004, for any bytes), and what a code that was read is about.

    python3 -m privos_files.qr TEXT        prints the squares (for the tests)
"""
from __future__ import annotations

import re

from .areas import FilesError
from .keep import read_codes

# for the versions 1 to 40, level M: how many bytes of error correction a block has, and how many blocks there are; then the same for level L
EC_M = (10, 16, 26, 18, 24, 16, 18, 22, 22, 26, 30, 22, 22, 24, 24, 28, 28, 26, 26, 26, 26, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28)
BLOCKS_M = (1, 1, 1, 2, 2, 4, 4, 4, 5, 5, 5, 8, 9, 9, 10, 10, 11, 13, 14, 16, 17, 17, 18, 20, 21, 23, 25, 26, 28, 29, 31, 33, 35, 37, 38, 40, 43, 45, 47, 49)
EC_L = (7, 10, 15, 20, 26, 18, 20, 24, 30, 18, 20, 24, 26, 30, 22, 24, 28, 30, 28, 28, 28, 28, 30, 30, 26, 28, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30)
BLOCKS_L = (1, 1, 1, 1, 1, 2, 2, 2, 2, 4, 4, 4, 4, 4, 6, 6, 6, 6, 7, 8, 8, 9, 9, 10, 12, 12, 12, 13, 14, 15, 16, 17, 18, 19, 19, 20, 21, 22, 24, 25)

EXP, LOG = [0] * 512, [0] * 256
_x = 1
for _i in range(255):
    EXP[_i], LOG[_x] = _x, _i
    _x = _x << 1 ^ (0x11D if _x & 0x80 else 0)
for _i in range(255, 512):
    EXP[_i] = EXP[_i - 255]


def _correction(data: list[int], n: int) -> list[int]:
    gen = [1]
    for i in range(n):
        gen = [a ^ b for a, b in zip(gen + [0], [0] + [EXP[LOG[g] + i] if g else 0 for g in gen])]
    rest = [0] * n
    for d in data:
        f = d ^ rest[0]
        rest = [a ^ (EXP[LOG[g] + LOG[f]] if f and g else 0) for a, g in zip(rest[1:] + [0], gen[1:])]
    return rest


def _room(v: int) -> int:
    """how many squares of a version carry data"""
    n = (16 * v + 128) * v + 64
    if v >= 2:
        k = v // 7 + 2
        n -= (25 * k - 10) * k - 55 + (36 if v >= 7 else 0)
    return n


def _places(v: int) -> list[int]:
    if v == 1:
        return []
    k = v // 7 + 2
    step = 26 if v == 32 else (v * 4 + k * 2 + 1) // (2 * k - 2) * 2
    return [6] + [v * 4 + 10 - i * step for i in range(k - 2, -1, -1)]


def _penalty(m: list[list[int]]) -> int:
    n, p = len(m), 0
    for rows in (m, [list(c) for c in zip(*m)]):
        for r in rows:
            s = "".join(map(str, r))
            p += sum(len(x) - 2 for x in re.findall(r"0{5,}|1{5,}", s))
            p += 40 * sum(s.startswith("10111010000", i) or s.startswith("00001011101", i) for i in range(n - 10))
    p += 3 * sum(m[y][x] == m[y][x + 1] == m[y + 1][x] == m[y + 1][x + 1] for y in range(n - 1) for x in range(n - 1))
    dark = sum(map(sum, m)) * 100 / (n * n)
    return p + 10 * int(abs(dark - 50) // 5)


MASKS = (lambda x, y: (x + y) % 2, lambda x, y: y % 2, lambda x, y: x % 3, lambda x, y: (x + y) % 3, lambda x, y: (x // 3 + y // 2) % 2,
         lambda x, y: x * y % 2 + x * y % 3, lambda x, y: (x * y % 2 + x * y % 3) % 2, lambda x, y: ((x + y) % 2 + x * y % 3) % 2)


def encode(data: bytes, strong: bool = True) -> list[str]:
    """the squares, row by row ("1" is dark), without the light border it needs. strong: 15 % of it may be unreadable, else 7 %"""
    if isinstance(data, str):
        data = data.encode("utf-8")
    ec, blocks, level = (EC_M, BLOCKS_M, 0) if strong else (EC_L, BLOCKS_L, 1)
    for v in range(1, 41):
        total = _room(v) // 8
        n = total - ec[v - 1] * blocks[v - 1]                       # bytes of data
        head = 4 + (8 if v < 10 else 16)
        if head + 8 * len(data) <= 8 * n:
            break
    else:
        raise FilesError("toolarge", "this is too much for a QR code")
    bits = "0100" + format(len(data), "0%db" % (head - 4)) + "".join(format(b, "08b") for b in data)
    bits += "0" * min(4, 8 * n - len(bits))
    bits += "0" * (-len(bits) % 8)
    words = [int(bits[i:i + 8], 2) for i in range(0, len(bits), 8)]
    words += [(0xEC, 0x11)[i % 2] for i in range(n - len(words))]
    k, short = blocks[v - 1], total // blocks[v - 1] - ec[v - 1]
    parts, at = [], 0
    for i in range(k):
        size = short + (i >= k - total % k)                         # (the last blocks are one byte longer)
        parts.append(words[at:at + size])
        at += size
    fixes = [_correction(p, ec[v - 1]) for p in parts]
    stream = [p[i] for i in range(short + 1) for p in parts if i < len(p)] + [f[i] for i in range(ec[v - 1]) for f in fixes]

    size = v * 4 + 17
    m, fixed = [[0] * size for _ in range(size)], [[False] * size for _ in range(size)]

    def put(x, y, dark):
        if 0 <= x < size and 0 <= y < size:
            m[y][x], fixed[y][x] = int(dark), True
    for i in range(size):                                           # the lines that show where the squares are
        put(6, i, i % 2 == 0)
        put(i, 6, i % 2 == 0)
    for cx, cy in ((3, 3), (size - 4, 3), (3, size - 4)):           # the three large corners
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                put(cx + dx, cy + dy, max(abs(dx), abs(dy)) not in (2, 4))
    spots = _places(v)
    for i, cx in enumerate(spots):
        for j, cy in enumerate(spots):
            if (i, j) in ((0, 0), (0, len(spots) - 1), (len(spots) - 1, 0)):
                continue
            for dy in range(-2, 3):
                for dx in range(-2, 3):
                    put(cx + dx, cy + dy, max(abs(dx), abs(dy)) != 1)
    if v >= 7:
        r = v
        for _ in range(12):
            r = r << 1 ^ (r >> 11) * 0x1F25
        for i in range(18):
            bit = (v << 12 | r) >> i & 1
            put(size - 11 + i % 3, i // 3, bit)
            put(i // 3, size - 11 + i % 3, bit)

    def mark(mask):                                                 # level and mask, twice
        r = level << 3 | mask
        code = r
        for _ in range(10):
            code = code << 1 ^ (code >> 9) * 0x537
        code = (r << 10 | code) ^ 0x5412
        bit = lambda i: code >> i & 1
        for i in range(6):
            put(8, i, bit(i))
        put(8, 7, bit(6))
        put(8, 8, bit(7))
        put(7, 8, bit(8))
        for i in range(9, 15):
            put(14 - i, 8, bit(i))
        for i in range(8):
            put(size - 1 - i, 8, bit(i))
        for i in range(8, 15):
            put(8, size - 15 + i, bit(i))
        put(8, size - 8, 1)
    mark(0)
    todo = iter([b >> (7 - i) & 1 for b in stream for i in range(8)])
    right = size - 1
    while right > 0:
        if right == 6:
            right = 5
        for step in range(size):
            y = size - 1 - step if (right + 1) & 2 == 0 else step
            for x in (right, right - 1):
                if not fixed[y][x]:
                    m[y][x] = next(todo, 0)
        right -= 2
    best = None
    plain = [list(r) for r in m]
    for i, rule in enumerate(MASKS):
        m = [[b ^ (not fixed[y][x] and rule(x, y) == 0) for x, b in enumerate(r)] for y, r in enumerate(plain)]
        mark(i)
        p = _penalty(m)
        if best is None or p < best[0]:
            best = (p, ["".join(map(str, map(int, r))) for r in m])
    return best[1]


def _wifi(text: str) -> dict | None:
    """WIFI:T:WPA;S:name;P:password;H:true;;   (; , : " and \\ have a backslash before them)"""
    f = {}
    for part in re.findall(r"((?:\\.|[^;\\])*);", text[5:] + ";"):
        k, sep, v = part.partition(":")
        if sep and k.upper() not in f:
            v = re.sub(r"\\(.)", r"\1", v)
            f[k.upper()] = v[1:-1] if len(v) > 1 and v[0] == v[-1] == '"' and "\\" not in part else v
    if not f.get("S"):
        return None
    return {"kind": "wifi", "name": f["S"], "password": f.get("P", "") if f.get("T", "").lower() != "nopass" else "", "hidden": f.get("H", "").lower() == "true"}


def about(text: str) -> tuple[dict, list | None]:
    """(what the window may know about a code that was read, the 2FA codes in it): the key of a 2FA code is not in the first"""
    t = text.strip()
    if t.lower().startswith(("otpauth://", "otpauth-migration://")):
        try:
            codes = read_codes(t)
        except FilesError as e:
            return {"kind": "bad", "why": e.code}, None
        return {"kind": "code", "issuer": codes[0]["issuer"], "name": codes[0]["name"], "count": len(codes)}, codes
    if t[:5].upper() == "WIFI:":
        w = _wifi(t)
        if w:
            return w, None
    if re.fullmatch(r"https?://\S+", t, re.I):
        return {"kind": "link", "text": t}, None
    return {"kind": "text", "text": text[:20000]}, None


if __name__ == "__main__":
    import sys
    print("\n".join(encode(sys.argv[1])))
