#!/bin/bash
source /recipes/stage3/lib-B.sh
# Noto Color Emoji (SIL OFL 1.1, release v2.051, the bitmap flavour: FreeType draws it through libpng) and Noto Sans CJK Regular (SIL OFL 1.1,
# release Sans2.004, one .ttc with the Japanese, Korean, Simplified and Traditional Chinese faces). The files come from stage3/fetch-G.sh.
install -d -m755 /usr/share/fonts/noto
install -m644 /sources/NotoColorEmoji-v2.051.ttf /usr/share/fonts/noto/NotoColorEmoji.ttf
install -m644 /sources/NotoSansCJK-Regular-Sans2.004.ttc /usr/share/fonts/noto/NotoSansCJK-Regular.ttc
fc-cache -f /usr/share/fonts
fc-list | grep -i noto | cut -d: -f1-2
echo "--- bitmap font rules of fontconfig (an emoji font is a bitmap font):"; ls /etc/fonts/conf.d | grep -i bitmap
# The OFL wants the copyright notice and the licence to go with the fonts: the notice lists what the fonts say about themselves (the strings in
# their own "name" tables), and the licence text is the copy that the systemd sources bring (it is the same standard text).
install -d -m755 /usr/share/licenses/noto-fonts
python3 -I - /usr/share/fonts/noto/NotoColorEmoji.ttf /usr/share/fonts/noto/NotoSansCJK-Regular.ttc > /usr/share/licenses/noto-fonts/NOTICE <<'PY'
import struct, sys

def names(data, base):
    nt = struct.unpack('>H', data[base + 4:base + 6])[0]
    out = {}
    for i in range(nt):
        tag, _, off, ln = struct.unpack('>4sIII', data[base + 12 + 16 * i:base + 28 + 16 * i])
        if tag != b'name':
            continue
        fmt, cnt, so = struct.unpack('>HHH', data[off:off + 6])
        for r in range(cnt):
            p, e, l, nid, ln2, o = struct.unpack('>6H', data[off + 6 + 12 * r:off + 18 + 12 * r])
            raw = data[off + so + o:off + so + o + ln2]
            s = raw.decode('utf-16-be', 'replace') if p in (0, 3) else raw.decode('mac-roman', 'replace') if p == 1 else ''
            if s and (nid not in out or (p == 3 and l == 0x409)):
                out[nid] = s
    return out

print("Noto Color Emoji and Noto Sans CJK (in /usr/share/fonts/noto/)\n")
print("Both fonts are free software under the SIL Open Font License, Version 1.1 (the text is in OFL-1.1.txt next to this file).")
print("What the fonts say about themselves (copied from their own name tables):\n")
for path in sys.argv[1:]:
    data = open(path, 'rb').read()
    offs = struct.unpack('>%dI' % struct.unpack('>I', data[8:12])[0], data[12:12 + 4 * struct.unpack('>I', data[8:12])[0]]) if data[:4] == b'ttcf' else (0,)
    seen = set()
    for o in offs:
        nm = names(data, o)
        key = (nm.get(0), nm.get(14))
        if key in seen:
            continue
        seen.add(key)
        print("%s\n  copyright: %s\n  licence:   %s\n" % (path.rsplit('/', 1)[-1], nm.get(0, '?'), nm.get(14, '?')))
PY
cp "$(find /usr/share/doc -name OFL-1.1.txt | head -n 1)" /usr/share/licenses/noto-fonts/OFL-1.1.txt
chmod 644 /usr/share/licenses/noto-fonts/*
head -n 12 /usr/share/licenses/noto-fonts/NOTICE; wc -l /usr/share/licenses/noto-fonts/OFL-1.1.txt
