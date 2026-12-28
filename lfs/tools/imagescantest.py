#!/usr/bin/env python3
"""Self-test of `release.py image`, the scan of a disk image for private words: it plants invented words in small files and images and
must find them, must NOT find what it is not meant to, and must never print a word.

    python3 -I tools/imagescantest.py

1. the scanner itself: a stream cut into pieces of any size gives exactly the hits of a stream in one piece (and of an independent
   regular expression), at the very start and the very end, across the cuts; case does not matter; a short word has to stand between
   bytes that are no letters or digits (the account name must not be found in "sNAME"), a long one does not; the account name among
   no name-like neighbour ("fa-NAME.", an icon font; a NUL-delimited string) is a weak hit that is listed but not counted; "/NAME/", "NAME@host", "USER=NAME", "Author: NAME" count.
2. a raw file with words planted at known offsets (chunk edges included).
3. a small GPT disk image with an ext4 root (made like mkimage.sh does): a plain file is found by the raw scan, and the file it sits in
   is named; the same word inside .gz .xz .zst .bz2 .whl, an initramfs and a kernel-like image is invisible to the raw scan and found
   by the unpacking pass; a clean compressed file is not a hit; --no-deep says what it skipped.
4. the command line: exit status 1 with hits (words from private.txt of a throw-away HOME, the real account name only where it stands
   alone), 0 without; the output never contains a planted word.
5. "known upstream words" (KNOWN_UPSTREAM, the account name as a CSS class and an emoji keyword in the browser's omni.ja): excused only in
   that one file AND with exactly those bytes around the word, listed with their number, never silently; the same word elsewhere in
   that file, with other bytes around it, with the right bytes in another file or in a file of the same name elsewhere, still counts."""
import gzip
import bz2
import getpass
import importlib.util
import lzma
import os
import random
import re
import subprocess
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location('rel', os.path.join(HERE, 'release.py'))
rel = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rel)

WORD = 'zq-selftest-word-9'            # invented
SHORT = 'qpx7'                         # invented, shorter than 8: needs word boundaries
fails, total = [], 0


def check(name, cond, detail=''):
    global total
    total += 1
    if not cond:
        fails.append(name)
    print('%s  %s%s' % ('ok  ' if cond else 'FAIL', name, '' if cond else '   ' + str(detail)[:300]), flush=True)


def zst(data):
    try:
        from compression import zstd
        return zstd.compress(data)
    except ImportError:
        return subprocess.run(['zstd', '-q', '-c'], input=data, capture_output=True, check=True).stdout


def expected(data, word):
    """independent: every offset of the word with the boundary rule, by regular expression"""
    w = re.escape(word.lower().encode())
    rx = rb'(?=%s)' % w if len(word) >= rel.SHORT_WORD else rb'(?<![A-Za-z0-9])(?=%s(?![A-Za-z0-9]))' % w
    return [m.start() for m in re.finditer(rx, data, re.I)]


def scan_in_pieces(data, words, sizes):
    sc = rel.Scanner(words)
    sc.KEEP = 10 ** 9
    i, k = 0, 0
    while i < len(data):
        n = sizes[k % len(sizes)]
        sc.feed(data[i:i + n])
        i, k = i + n, k + 1
    sc.feed(b'', final=True)
    return sc


def offsets(sc, label):
    return [o for o, _ in sc.first.get(label, [])]


def part1():
    rnd = random.Random(20261226)
    buf = bytearray(rnd.randbytes(300000))
    plant = [(0, WORD), (1000, WORD.upper()), (65530, WORD), (70000, 'x' + WORD + 'y'), (150000, 'a' + SHORT + 'b'), (150100, '-' + SHORT + '-'),
             (150200, ' ' + SHORT.upper() + ' '), (150300, '\0' + SHORT + '\0'), (299950, WORD), (300000 - len(SHORT) - 1, ' ' + SHORT)]
    for off, text in plant:
        buf[off:off + len(text)] = text.encode()
    data = bytes(buf)
    words = [('long', WORD), ('short', SHORT)]
    want = {'long': expected(data, WORD), 'short': expected(data, SHORT)}
    check('the independent expectation sees what was planted (long x5, short x4)', len(want['long']) == 5 and len(want['short']) == 4, want)
    for sizes in ([len(data)], [65536], [1], [7, 13, 5], [65535, 1, 65537], [3, 100000], [1000, 2, 99999]):
        sc = scan_in_pieces(data, words, sizes)
        check('pieces %s: the same hits as one piece and the regular expression' % sizes[:3],
              offsets(sc, 'long') == want['long'] and offsets(sc, 'short') == want['short'], (offsets(sc, 'long')[:6], want['long'][:6]))
    sc = scan_in_pieces(data, words, [4096])
    check('glued short word ("aqpx7b") is no hit, a long word glued ("xzq...y") is', 150000 + 1 not in offsets(sc, 'short') and 70001 in offsets(sc, 'long'))
    ctx = ' '.join(c for _, c in sc.first['long'] + sc.first['short'])
    check('the context of a hit has the word masked', WORD not in ctx.lower() and SHORT not in ctx.lower() and '<W>' in ctx, ctx[:120])
    # a word that the window of the context cuts in two stays hidden
    sc2 = rel.Scanner([('long', WORD), ('short', SHORT)])
    sc2.feed(('0123456789abcdef' + WORD + 'tail zq-selftest').encode(), final=True)
    check('the piece of a word at the edge of the context is masked too', 'zq-selftest' not in sc2.first['long'][0][1], sc2.first['long'][0][1])


def part1b():
    label = 'the account name'                    # (the label is what makes a word "weakable"; the word itself is invented)
    cases = [('fa-%s.fa' % SHORT, 'weak'), ('x.%s.y' % SHORT, 'weak'), ('take %s now' % SHORT, 'weak'), ('(%s)' % SHORT, 'weak'),
             ('/home/%s/' % SHORT, 'strong'), ('%s@box' % SHORT, 'strong'), ('USER=%s\n' % SHORT, 'strong'), ('\0%s\0' % SHORT, 'weak'),
             ('"%s"' % SHORT, 'strong'), ('Author: %s' % SHORT, 'strong'), ('x%sx' % SHORT, 'none'), ('%ss' % SHORT, 'none')]
    data = b'\n'.join(b'#' * 40 + c.encode() + b'#' * 40 for c, _ in cases)
    for sizes in ([len(data)], [1], [5, 11, 3]):
        sc = scan_in_pieces(data, [(label, SHORT)], sizes)
        check('the account name, pieces %s: %d strong and %d weak hits' % (sizes[:2], sum(k == 'strong' for _, k in cases), sum(k == 'weak' for _, k in cases)),
              sc.count.get(label, 0) == sum(k == 'strong' for _, k in cases) and sc.weak.get(label, 0) == sum(k == 'weak' for _, k in cases), (sc.count, sc.weak))
    sc = scan_in_pieces(data, [('another word', SHORT)], [len(data)])
    check('any other label: every bounded hit counts, none is weak', sc.weak == {} and sc.count.get('another word') == 10, (sc.count, sc.weak))


def part2(tmp):
    rnd = random.Random(7)
    p = os.path.join(tmp, 'raw.bin')
    size = 6 << 20
    buf = bytearray(rnd.randbytes(size))
    at = {0: WORD, (1 << 20) - 5: WORD, 3_000_000: WORD.upper(), size - len(WORD): WORD, 2_000_000: 'k' + WORD}
    for off, text in at.items():
        buf[off:off + len(text)] = text.encode()
    open(p, 'wb').write(buf)
    sc, digest = rel.raw_scan(p, [('long', WORD)], chunk=1 << 20)
    check('raw file, 1 MiB pieces: five hits at the planted offsets (start, across a piece edge, upper case, end, glued)',
          offsets(sc, 'long') == sorted([0, (1 << 20) - 5, 3_000_000, size - len(WORD), 2_000_001]), offsets(sc, 'long'))
    import hashlib
    check('raw scan: the sha256 is the file\'s', digest == hashlib.sha256(bytes(buf)).hexdigest())


def make_image(path, tree, mb=48):
    with open(path, 'wb') as f:
        f.truncate(mb << 20)
    script = ('label: gpt\nunit: sectors\nfirst-lba: 2048\n\nstart=2048, size=2048, type=21686148-6449-6E6F-744E-656564454649, name="BIOS boot"\n'
              'start=4096, type=0FC63DAF-8483-4772-8E79-3D69D8477DE4, name="PrivOS"\n')
    subprocess.run(['sfdisk', '-q', path], input=script, text=True, check=True)
    sectors = (mb << 11) - 4096 - 2048                      # (the backup GPT takes the last 33 sectors: stay clear of them)
    subprocess.run(['mke2fs', '-q', '-t', 'ext4', '-d', tree, '-E', 'offset=%d' % (4096 * 512), path, '%dk' % (sectors // 2)], check=True)


def put(root, name, data):
    p = os.path.join(root, name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, 'wb').write(data if isinstance(data, bytes) else data.encode())


def run_cli(image, home, *flags):
    env = {'PATH': os.environ.get('PATH', '/usr/bin'), 'HOME': home}
    r = subprocess.run([sys.executable, '-I', os.path.join(HERE, 'release.py'), 'image', image] + list(flags), env=env, capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def part3(tmp):
    for tool in ('sfdisk', 'mke2fs', 'debugfs'):
        if subprocess.run(['which', tool], capture_output=True).returncode:
            print('skipped (no %s): the image tests' % tool)
            return
    tree = os.path.join(tmp, 'tree')
    rnd = random.Random(11)
    vocab = [''.join(rnd.choice('abcdefghijklmnopqrstuvwxyz') for _ in range(rnd.randint(3, 9))) for _ in range(400)]

    def make_text(n, plants):                        # words that compress with Huffman codes: not stored as they are, whatever the compressor
        ws = [rnd.choice(vocab) for _ in range(n)]
        for k in rnd.sample(range(n), plants):
            ws[k] = WORD
        return ' '.join(ws) + '\n'
    text = make_text(8000, 3)
    pad = random.Random(3).randbytes(3000)
    put(tree, 'usr/bin/plain', b'#!/bin/sh\n' + pad + (' ' + WORD + ' ').encode() + pad)
    put(tree, 'usr/share/bounded.txt', 'a ' + SHORT.upper() + ' b\n')
    put(tree, 'usr/share/glued.txt', 'a' + SHORT + 'b and ' + SHORT + 'x\n')
    put(tree, 'usr/share/a.gz', gzip.compress(text.encode()))
    put(tree, 'usr/share/b.xz', lzma.compress(text.encode()))
    put(tree, 'usr/share/c.zst', zst(text.encode()))
    put(tree, 'usr/share/d.bz2', bz2.compress(text.encode()))
    put(tree, 'usr/share/clean.gz', gzip.compress(make_text(2000, 0).encode()))
    whl = os.path.join(tree, 'usr/lib/e.whl')
    os.makedirs(os.path.dirname(whl))
    with zipfile.ZipFile(whl, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('pkg/m.py', text)
        z.writestr('pkg/clean.py', make_text(500, 0))
    put(tree, 'boot/initramfs-test.img', zst(b'070701' + b'0' * 100 + text.encode()))
    kernel = make_text(220000, 1).encode()
    assert len(kernel) > 1 << 20
    put(tree, 'boot/vmlinuz-test', b'MZ' + b'\0' * 510 + zst(kernel) + b'\0' * 16)
    img = os.path.join(tmp, 'mini.img')
    make_image(img, tree)
    lines = []
    n = rel.scan_image(img, [('the word', WORD), ('the short word', SHORT)], True, chunk=1 << 20, out=lines.append)
    text_out = '\n'.join(lines)
    raw_part = text_out.split('compressed content')[0]
    deep_part = text_out.split('compressed content')[1] if 'compressed content' in text_out else ''
    check('mini image: the raw scan finds the plain file (1 hit) and the bounded short word (1), not the glued ones',
          re.search(r'the word\s+1 hit\b', raw_part) is not None and re.search(r'the short word\s+1 hit\b', raw_part) is not None, raw_part[-600:])
    check('mini image: the raw scan names the file the hit is in', 'file /usr/bin/plain' in raw_part and 'file /usr/share/bounded.txt' in raw_part, raw_part[-600:])
    seen = [f for f in ('/usr/share/a.gz', '/usr/share/b.xz', '/usr/share/c.zst', '/usr/share/d.bz2', '/usr/lib/e.whl [pkg/m.py]', '/boot/initramfs-test.img', '/boot/vmlinuz-test') if f in deep_part]
    check('mini image: compressed copies are found only by the unpacking pass (gz xz zst bz2 whl initramfs kernel)', len(seen) == 7, seen)
    check('mini image: the clean compressed files are no hits', '/usr/share/clean.gz' not in deep_part and 'clean.py' not in deep_part, deep_part[-500:])
    check('mini image: 2 raw hits + 6 files x 3 + the kernel x 1 = 21 findings', n == 21, n)
    check('mini image: the unpacking pass lists what it looked into and what it did not',
          'kernel image payload (zstd)' in deep_part and 'initramfs (zstd)' in deep_part and 'not looked into' in deep_part, deep_part[:500])
    check('mini image: nothing printed contains a planted word', WORD not in text_out.lower() and ('a ' + SHORT) not in text_out.lower(), text_out[:300])
    check('mini image: no scratch folder is left next to the image', not [f for f in os.listdir(tmp) if f.startswith('.imgscan-')])
    lines2 = []
    n2 = rel.scan_image(img, [('the word', WORD)], False, chunk=1 << 20, out=lines2.append)
    check('--no-deep: only the raw hit (1) and a line that says the compressed part was not looked into', n2 == 1 and any('NOT looked into' in l for l in lines2), lines2[-3:])
    # ---- the command line, with the words of a throw-away HOME ----
    home = os.path.join(tmp, 'home')
    os.makedirs(home + '/.config/privos-release')
    open(home + '/.config/privos-release/private.txt', 'w').write('# invented\n%s\n' % WORD)
    rc, out = run_cli(img, home)
    check('command line: exit status 1 when a private word is in the image (raw and compressed)', rc == 1 and 'image scan: ' in out and 'finding' in out, out[-400:])
    check('command line: the private word is not in the output', WORD not in out.lower(), out[:400])
    acct = getpass.getuser()
    check('command line: the account name is not in the output', acct not in out.replace(tmp, ''), out[:300])
    clean = os.path.join(tmp, 'tree2')
    put(clean, 'usr/share/note.txt', 'x' + acct + 'x and %ss and un%s, in the font: fa-%s.fa-next\n' % (acct, acct, acct))
    put(clean, 'usr/share/z.gz', gzip.compress(('the cat spent %s days, and a glyph .%s. too' % ('x' + acct + 'y', acct)).encode()))
    img2 = os.path.join(tmp, 'clean.img')
    make_image(img2, clean, 24)
    rc, out = run_cli(img2, home)
    check('command line: the account name inside other words ("sNAME") is no hit, with no name-like neighbours (fa-NAME.) only a weak one: exit status 0',
          rc == 0 and 'image scan: 0 findings' in out and 'weak' in out, out[-500:])
    check('command line: ... and still not printed', acct not in out.replace(tmp, ''), out[:300])
    put(clean, 'usr/share/home.txt', 'ssh %s@box\n' % acct)
    img3 = os.path.join(tmp, 'home.img')
    make_image(img3, clean, 24)
    rc, out = run_cli(img3, home)
    check('command line: the account name as an identity (NAME@host) is a finding: exit status 1', rc == 1 and 'image scan: 1 finding' in out, out[-500:])
    check('command line: ... and still not printed', acct not in out.replace(tmp, ''), out[:300])
    rc, out = run_cli(os.path.join(tmp, 'missing.img'), home)
    check('command line: a missing image is exit status 2', rc == 2, out)


UP_FILE = 'usr/lib/zen/browser/omni.ja'


def up_texts(word):
    """the two places of the browser's data (as KNOWN_UPSTREAM knows them) and some that look alike but are not them"""
    w = word.encode()
    return {
        'css': b'    }, createElement("div", {\n      className: "filter-' + w + b'"\n    }, items.map(({\n',
        'keywords': b'      "medicated",\n      "medicine",\n      "' + w + b'",\n      "sick",\n      "vitamin",\n    ],\n',
        'elsewhere': b'  var a = "' + w + b'";\n',                                  # same file, other surroundings
        'left': b'      class: "filter-' + w + b'"\n    }, x\n',                    # the bytes before it differ
        'right': b'      className: "filter-' + w + b'" + more\n',                   # the bytes after it differ
        'weak': b'  so the .' + w + b'. and fa-' + w + b'. are weak\n',
    }


def part4(tmp):
    for tool in ('sfdisk', 'mke2fs', 'debugfs'):
        if subprocess.run(['which', tool], capture_output=True).returncode:
            print('skipped (no %s): the known-upstream tests' % tool)
            return
    word = 'quokka'                                            # invented stand-in for an account name that is an ordinary word
    texts = up_texts(word)
    pad = random.Random(5).randbytes(5000)

    def image(name, files, mb=24):
        tree = os.path.join(tmp, 'tree-' + name)
        for rel_name, parts in files.items():
            put(tree, rel_name, pad + pad.join(texts[k] for k in parts) + pad)
        img = os.path.join(tmp, name + '.img')
        make_image(img, tree, mb)
        return img

    def scan(img):
        lines = []
        n = rel.scan_image(img, [('the account name', word)], True, chunk=1 << 20, out=lines.append)
        return n, '\n'.join(lines)
    n, out = scan(image('up-ok', {UP_FILE: ['css', 'keywords', 'weak']}))
    check('known upstream: both entries in the one file with their exact bytes: not counted (0 findings)', n == 0, out[-600:])
    check('known upstream: ... but listed with their number and the file, never silently',
          re.search(r'known upstream words .*: 2\n', out) is not None and '/usr/lib/zen/browser/omni.ja: 1 x a CSS class name' in out
          and '/usr/lib/zen/browser/omni.ja: 1 x a list of emoji keywords' in out and 'known upstream words (listed above, not counted): 2' in out, out[-900:])
    check('known upstream: ... and the weak hits there are still just listed', 'weak: the account name' in out, out[:600])
    check('known upstream: ... and the word is never printed', word not in out.lower(), out[:300])
    n, out = scan(image('up-mixed', {UP_FILE: ['css', 'elsewhere', 'keywords']}))
    check('known upstream: the same word elsewhere IN THAT FILE is still found (1 finding, the 2 known ones listed)',
          n == 1 and re.search(r'the account name\s+1 hit\b', out) is not None and 'known upstream words (listed above, not counted): 2' in out, out[-800:])
    check('known upstream: ... and the finding is named as that file', 'file /usr/lib/zen/browser/omni.ja' in out, out[:600])
    cases = [('another place of that file: other bytes before the word', {UP_FILE: ['left']}),
             ('another place of that file: other bytes after the word', {UP_FILE: ['right']}),
             ('the right bytes in another file of that folder', {'usr/lib/zen/browser/other.js': ['css']}),
             ('the right bytes in the second entry\'s place, in another file', {'usr/share/words.js': ['keywords']}),
             ('the right bytes in a file of the same name in another folder', {'usr/share/omni.ja': ['css']}),
             ('the right bytes in a file of the same folder with another name', {'usr/lib/zen/browser/omni.jar': ['keywords']})]
    for k, (what, files) in enumerate(cases):
        n, out = scan(image('up-case%d' % k, files))
        check('known upstream: %s: a finding (1), nothing excused' % what, n == 1 and 'known upstream words' not in out, out[-500:])
    # ---- the command line, with the real account name ----
    acct = getpass.getuser()
    home = os.path.join(tmp, 'home4')
    os.makedirs(home + '/.config/privos-release')
    open(home + '/.config/privos-release/private.txt', 'w').write('# invented\n')
    real = up_texts(acct)
    tree = os.path.join(tmp, 'tree-cli')
    put(tree, UP_FILE, pad + pad.join([real['css'], real['keywords']]) + pad)
    img = os.path.join(tmp, 'up-cli.img')
    make_image(img, tree, 24)
    rc, out = run_cli(img, home)
    check('known upstream, command line: the real account name in the two known places: exit status 0, the number listed, the name not printed',
          rc == 0 and 'known upstream words (listed above, not counted): 2' in out and 'image scan: 0 findings' in out and acct not in out.replace(tmp, ''), out[-500:])
    put(tree, UP_FILE, pad + pad.join([real['css'], real['elsewhere'], real['keywords']]) + pad)
    img = os.path.join(tmp, 'up-cli2.img')
    make_image(img, tree, 24)
    rc, out = run_cli(img, home)
    check('known upstream, command line: the same name in a third place of that file: exit status 1',
          rc == 1 and 'image scan: 1 finding' in out and 'known upstream words (listed above, not counted): 2' in out and acct not in out.replace(tmp, ''), out[-500:])


def main():
    part1()
    part1b()
    with tempfile.TemporaryDirectory(prefix='imagescantest-') as tmp:
        part2(tmp)
        part3(tmp)
        part4(tmp)
    print('\n%d of %d checks passed' % (total - len(fails), total))
    print('image scan self-test: %d problem%s' % (len(fails), '' if len(fails) == 1 else 's'))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
