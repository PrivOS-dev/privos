#!/usr/bin/env python3
"""Zieht die Build-Kommandos aus dem LFS-Buch (NOCHUNKS-HTML) in recipes/<kap>-<nr>-<name>.sh"""
import re, html, sys, pathlib
src = pathlib.Path(sys.argv[1]).read_text(encoding='utf-8')
out = pathlib.Path(sys.argv[2]); out.mkdir(exist_ok=True)
tok = re.compile(r'<h([12])\s+class="(?:title|sect\d?)"[^>]*>(.*?)</h\1>|<pre class="(userinput|root)[^"]*">(.*?)</pre>', re.S)
cur = None; recipes = {}; order = []
for m in tok.finditer(src):
    if m.group(1):
        t = html.unescape(re.sub(r'<[^>]+>', '', m.group(2))); t = ' '.join(t.split())
        mm = re.match(r'^(\d+)\.(\d+)\.\s+(.*)$', t)
        cur = (int(mm.group(1)), int(mm.group(2)), mm.group(3)) if mm else None
        continue
    if cur and cur[0] in range(4, 12):
        code = html.unescape(re.sub(r'<[^>]+>', '', m.group(4))).rstrip('\n')
        if cur not in recipes: recipes[cur] = []; order.append(cur)
        recipes[cur].append((m.group(3), code))
SKIP = re.compile(r'((^|\s)(make|ninja)(\s+-\S+)*\s+(check|test|tests)\b)|tester|^su\s|^exit\s*$|ulimit|^passwd root|^chroot|^mount |^groupadd lfs|^useradd -s|exec /usr/bin/bash --login|^make -j32|^export MAKEFLAGS|^source ~/|^cat >>? ~/\.bash|bash.bashrc|^umount|^logout|^grep .\^FAIL:|test_harness|check_local|tests/run\.sh|test_summary|^groupdel dummy|^vim -c|^ABI=32|grep -c \^PASS|^grep "Timed out"|rm -f /usr/sbin/nscd|^systemctl disable|DESTDIR=\$PWD/dest|^DIR=\$\(dirname', re.M)
def pkg_of(name):
    m = re.match(r'^Libstdc\+\+ from (GCC-[\d.]+)', name) or re.match(r'^(Linux-[\d.]+) API', name) or re.match(r'^\S+ from ([A-Za-z0-9+._-]+-[0-9][^ ]*)', name) or re.match(r'^([A-Za-z0-9+._-]+?-[0-9][^ ]*)', name)
    pk = m.group(1) if m else ''
    for a, b in (('Sqlite-', 'sqlite-autoconf-'), ('Flit-Core-', 'flit_core-'), ('D-Bus-', 'dbus-')):
        if pk.startswith(a): pk = b + pk[len(a):]
    return pk
for (c, n, name) in order:
    slug = re.sub(r'[^A-Za-z0-9.+-]+', '_', name).strip('_')
    f = out / f"{c:02d}-{n:02d}-{slug}.sh"
    blocks = [v.replace('<xxx>', 'UTC').replace('<paper_size>', 'A4').replace('install-info $f dir 2>/dev/null','install-info $f dir 2>/dev/null || true').replace('  rm -v dir','  rm -fv dir') for k, v in recipes[(c, n, name)] if (not SKIP.search(v) or (name.startswith('Ncurses') and 'DESTDIR=$PWD/dest' in v and 'tester' not in v)) and v.strip() != 'tzselect']
    f.write_text("#!/bin/bash\n# " + name + "\n# PKG: " + pkg_of(name) + "\n" + "\n\n".join(blocks) + "\n")
print(len(order), "Rezepte")
