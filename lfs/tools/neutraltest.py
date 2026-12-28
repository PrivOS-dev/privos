#!/usr/bin/env python3
"""Host test of stage2/neutral.py, the last step of `./stage2.sh config`: the name and the kernel release of the build PC leave the tree.

    python3 -I tools/neutraltest.py

Builds a small fake root with INVENTED names (the real host name is never used, written or printed here): perl's three Config files, a
binary with the name as a C string of its own and inside a longer string, an HTML manual, a hard link, a symlink, a read-only file, files
in folders that are skipped. Then: the run rewrites what it should and nothing else, a binary keeps its size, a second run changes
nothing (bytes, modification times), --check changes nothing and says so by its exit status, the output never contains a name it found,
a name found only in perl's own record is cleaned too, and a short host name is replaced only where it is a string of its own in a binary."""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
NEUTRAL = os.path.join(os.path.dirname(HERE), 'stage2', 'neutral.py')
H, K = 'testbox42', '9.9.9-fakedistro1-1'            # invented
HB, KB = H.encode(), K.encode()
fails = []
total = 0


def check(name, cond, detail=''):
    global total
    total += 1
    if not cond:
        fails.append(name)
    print('%s  %s%s' % ('ok  ' if cond else 'FAIL', name, '' if cond else '   ' + str(detail)[:200]), flush=True)


def put(root, rel, data, mode=0o644):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, 'wb') as f:
        f.write(data)
    os.chmod(p, mode)
    return p


PERL_HEAVY = ("## Target system     : linux %s %s #1 smp preempt_dynamic thu, 12 nov 2026 20:11:37 +0000 x86_64 gnulinux\n"
              "archname='x86_64-linux-thread-multi'\ncf_email='root@%s.nonet'\nmyhostname='%s'\n"
              "myuname='linux %s %s #1 smp preempt_dynamic thu, 12 nov 2026 20:11:37 +0000 x86_64 gnulinux '\n"
              "osvers='%s'\nperladmin='root@%s.nonet'\nuname='$myuname'\n") % (H, K, H, H, H, K, K, H)
PERL_HEAVY_NEUTRAL = ("## Target system     : linux privos\narchname='x86_64-linux-thread-multi'\ncf_email='root@privos.nonet'\nmyhostname='privos'\n"
                      "myuname='linux privos'\nosvers='0'\nperladmin='root@privos.nonet'\nuname='$myuname'\n")
PERL_PM = "our %%Config = (\n    archname => 'x86_64-linux',\n    osvers => '%s',\n    osname => 'linux',\n);\n" % K
CONFIG_H = ("/*\n * Target system     : linux %s %s #1 smp thu, 12 nov 2026 gnulinux\n */\n#define OSNAME \"linux\"\n"
            "#define OSVERS \"%s\"\t\t/**/\n") % (H, K, K)
VIM = (b'\x7fELF' + b'\0' * 12 + b'compiled_user\0root\0' + HB + b'\0' + b'built-on-' + HB + b' ok\0' + b'rel ' + KB + b'\0' + b'x' * 40 + b'\0')
HTML = ('<html><head><link rev="made" href="mailto:root@%s.nonet" />\n</head><body>%s and %sx stay, but %s goes</body></html>\n'
        % (H, 'a' + H + 'b', H, H.capitalize())).encode()


def make_tree(root, host_env=True):
    perl = 'usr/lib/perl5/5.44/core_perl/'
    p_heavy = put(root, perl + 'Config_heavy.pl', PERL_HEAVY.encode(), 0o444)
    os.utime(p_heavy, (1000000000, 1000000000))
    put(root, perl + 'Config.pm', PERL_PM.encode(), 0o444)
    put(root, perl + 'CORE/config.h', CONFIG_H.encode(), 0o444)
    vim = put(root, 'usr/bin/vim', VIM, 0o755)
    os.link(vim, os.path.join(root, 'usr/bin/vi-link'))
    os.symlink('vim', os.path.join(root, 'usr/bin/vi'))
    put(root, 'usr/share/doc/x/a.html', HTML)
    put(root, 'etc/hosts', ('127.0.0.1 localhost %s\n' % H).encode())
    put(root, 'usr/share/clean.txt', b'nothing to see here\n')
    for skipped in ('tmp/x.txt', 'sources/y.tar', 'proc/z', '.state/s', 'recipes/r.sh'):
        put(root, skipped, ('keep %s\n' % H).encode())


def run(root, env_names, *flags):
    env = {'PATH': os.environ.get('PATH', '/usr/bin')}
    if env_names:
        env.update(BUILD_PC_NAME=env_names[0], BUILD_PC_KERNEL=env_names[1])
    r = subprocess.run([sys.executable, '-I', NEUTRAL, root] + list(flags), env=env, capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def snapshot(root):
    out = {}
    for d, _, files in os.walk(root):
        for f in files:
            p = os.path.join(d, f)
            if not os.path.islink(p):
                st = os.stat(p)
                out[os.path.relpath(p, root)] = (open(p, 'rb').read(), st.st_mtime_ns, st.st_mode & 0o7777, st.st_ino)
    return out


def rd(root, rel):
    return open(os.path.join(root, rel), 'rb').read()


def main():
    with tempfile.TemporaryDirectory(prefix='neutraltest-') as tmp:
        # ---- 1. the names come from the runner (environment) ----
        r1 = os.path.join(tmp, 'one')
        make_tree(r1)
        before = snapshot(r1)
        rc, out = run(r1, (H, K), '--check')
        check('--check: exit status 1 on a tree that has the names', rc == 1, out)
        check('--check: nothing was changed', snapshot(r1) == before)
        check('--check: the output has no name in it', H not in out and K not in out and H.capitalize() not in out, out)
        rc, out = run(r1, (H, K))
        check('run: exit status 0', rc == 0, out)
        check('run: the output never contains a name it found', H not in out and K not in out, out)
        perl = 'usr/lib/perl5/5.44/core_perl/'
        check('perl Config_heavy.pl: uname, osvers, host, e-mail rewritten', rd(r1, perl + 'Config_heavy.pl') == PERL_HEAVY_NEUTRAL.encode(), rd(r1, perl + 'Config_heavy.pl'))
        check('perl Config.pm: osvers', rd(r1, perl + 'Config.pm') == PERL_PM.replace(K, '0').encode(), rd(r1, perl + 'Config.pm'))
        check('perl config.h: Target system and OSVERS', rd(r1, perl + 'CORE/config.h') == CONFIG_H.replace(H + ' ' + K + ' #1 smp thu, 12 nov 2026 gnulinux', 'privos').replace('"' + K + '"', '"0"').encode(),
              rd(r1, perl + 'CORE/config.h'))
        st = os.stat(os.path.join(r1, perl + 'Config_heavy.pl'))
        check('a read-only file stays read-only and keeps its modification time', st.st_mode & 0o777 == 0o444 and st.st_mtime_ns == 1000000000 * 10 ** 9, oct(st.st_mode))
        exp = VIM.replace(b'root\0' + HB + b'\0', b'root\0privos' + b'\0' * (len(HB) - 6) + b'\0')
        exp = exp.replace(b'built-on-' + HB + b' ok', b'built-on-' + (b'privos-' * 4)[:len(HB)] + b' ok')
        exp = exp.replace(b'rel ' + KB + b'\0', b'rel ' + (b'privos-' * 6)[:len(KB)] + b'\0')
        vim = rd(r1, 'usr/bin/vim')
        check('binary: same length, a C string of its own becomes "privos" + NULs, a name inside a string a visible filler', vim == exp and len(vim) == len(VIM), vim)
        check('binary: the hard link has it too (one inode)', rd(r1, 'usr/bin/vi-link') == exp)
        check('symlink is still a symlink', os.path.islink(os.path.join(r1, 'usr/bin/vi')))
        html = rd(r1, 'usr/share/doc/x/a.html').decode()
        check('HTML manual: mailto and whole words rewritten (any case)', 'mailto:root@privos.nonet' in html and 'privos goes' in html and 'a%sb' % H in html and '%sx stay' % H in html, html)
        check('/etc/hosts: the name is replaced', rd(r1, 'etc/hosts') == b'127.0.0.1 localhost privos\n')
        check('files in skipped folders are left alone', all(rd(r1, s) == ('keep %s\n' % H).encode() for s in ('tmp/x.txt', 'sources/y.tar', 'proc/z', '.state/s', 'recipes/r.sh')))
        check('a clean file is left alone', rd(r1, 'usr/share/clean.txt') == b'nothing to see here\n')
        # ---- 2. a second run changes nothing ----
        after = snapshot(r1)
        rc, out = run(r1, (H, K))
        check('second run: exit status 0, "nothing to do"', rc == 0 and 'nothing to do' in out, out)
        check('second run: bytes, modification times, modes and inodes are identical', snapshot(r1) == after)
        rc, out = run(r1, (H, K), '--check')
        check('--check on the clean tree: exit status 0', rc == 0, out)
        # ---- 3. no environment: the names are learned from perl's own record ----
        r2 = os.path.join(tmp, 'two')
        make_tree(r2)
        rc, out = run(r2, None)
        check('no BUILD_PC_NAME/KERNEL: perl\'s record gives the names, the binary is cleaned too', rc == 0 and rd(r2, 'usr/bin/vim') == exp
              and rd(r2, 'usr/lib/perl5/5.44/core_perl/Config_heavy.pl') == PERL_HEAVY_NEUTRAL.encode(), out)
        # ---- 4. a short host name ----
        r3 = os.path.join(tmp, 'three')
        put(r3, 'usr/share/note.txt', b'a word abcd in text stays\n')
        put(r3, 'usr/bin/prog', b'\x7fELF\0abcd\0 abcd text\0')
        rc, out = run(r3, ('abcd', K))
        check('short host name: text untouched, a C string of its own replaced, an embedded one untouched',
              rc == 0 and rd(r3, 'usr/share/note.txt') == b'a word abcd in text stays\n' and rd(r3, 'usr/bin/prog') == b'\x7fELF\0priv\0 abcd text\0', rd(r3, 'usr/bin/prog'))
        check('short host name: the output says so', 'shorter than' in out, out)
        # ---- 5. a perl file with a uname line is cleaned even when no name is known ----
        r4 = os.path.join(tmp, 'four')
        put(r4, 'usr/lib/perl5/5.44/core_perl/Config.pm', b"    osvers => 'something',\n")
        rc, out = run(r4, None)
        check('perl osvers is rewritten even without a name to look for', rc == 0 and rd(r4, 'usr/lib/perl5/5.44/core_perl/Config.pm') == b"    osvers => '0',\n", out)
    print('\n%d of %d checks passed' % (total - len(fails), total))
    print('neutral test: %d problem%s' % (len(fails), '' if len(fails) == 1 else 's'))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
