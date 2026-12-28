#!/usr/bin/env python3
"""Makes signed packages and repositories for privos-pkg, on the computer where you build software (the same code is on PrivOS itself:
`privos-pkg build`). It needs Python 3.14 (zstd) and the openssl program; nothing else.

    python3 -I tools/pkgbuild.py keygen PATH                       a new signing key: PATH (private, keep it secret) and PATH.pub (public)
    python3 -I tools/pkgbuild.py package DIR --key KEY --out OUT --name N --version V --summary TEXT [--depends D ...] [--libs auto|SO ...]
                                          [--link /usr/local/bin/x=bin/x ...] [--info FILE.json]
        DIR holds what goes into /opt/N (bin/x, share/...). With --destdir DIR is a DESTDIR tree (`make install DESTDIR=DIR` of a build
        that used --prefix=/opt/N) and the files below DIR/opt/N are packed; anything else in DIR is refused.
    python3 -I tools/pkgbuild.py recipe RECIPE --key KEY --out OUT [--sources DIR]
        RECIPE is a shell script in the style of lfs/stage3/*.sh; it runs in the PrivOS build tree (lfs/rootfs, with its compilers,
        in the same user namespace as stage3.sh) with DESTDIR set, and what it installs below $DESTDIR/opt/NAME is packed.
        The header lines name the package:

            #!/bin/bash
            # PKG: hello-2.12          the tarball in --sources (optional: cwd is the unpacked tree)
            # NAME: hello
            # VERSION: 2.12
            # SUMMARY: The GNU hello program
            # DEPENDS: other >= 1.0, more     (optional, comma separated)
            # LINKS: /usr/local/bin/hello=bin/hello   (optional, comma separated)
            ./configure --prefix=/opt/hello && make && make install DESTDIR="$DESTDIR"

    python3 -I tools/pkgbuild.py index REPODIR --key KEY [--name main] [--serial N]
        index.json and index.json.sig for the packages in REPODIR (a folder you can put on a USB stick or behind a web server)

The signing key is YOURS. Nothing here creates one for you except `keygen`, and no key is ever stored in the repository or the image."""
import argparse, os, re, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
LFS = os.path.dirname(HERE)
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(LFS, 'branding', 'pkg'))
from privos_pkg import build                       # noqa: E402
from privos_pkg.core import NAME_RE                # noqa: E402


def die(text):
    print('pkgbuild: ' + text, file=sys.stderr)
    sys.exit(1)


def info_from(args):
    import json
    info = {}
    if args.info:
        with open(args.info, encoding='utf-8') as f:
            info = json.load(f)
    for k in ('name', 'version', 'summary', 'description', 'license', 'homepage', 'arch'):
        if getattr(args, k, None):
            info[k] = getattr(args, k)
    if getattr(args, 'depends', None):
        info['depends'] = args.depends
    if getattr(args, 'libs', None):
        info['libs'] = 'auto' if args.libs == ['auto'] else args.libs
    if getattr(args, 'link', None):
        links = list(info.get('links', []))
        for spec in args.link:
            if '=' not in spec:
                die('a link looks like /usr/local/bin/hello=bin/hello')
            link, to = spec.split('=', 1)
            links.append({'link': link, 'to': to})
        info['links'] = links
    return info


def cmd_keygen(args):
    kid = build.make_key(args.path)
    print('private key: %s   (keep it secret; it is never put into a package, a repository or an image)' % args.path)
    print('public key:  %s.pub   (this is what the computers trust: privos-pkg key add %s.pub)' % (args.path, os.path.basename(args.path)))
    print('key id:      %s' % kid)


def cmd_package(args):
    info = info_from(args)
    src = args.dir
    if args.destdir:
        name = info.get('name', '')
        if not NAME_RE.match(name):
            die('--destdir needs --name')
        src = os.path.join(args.dir, 'opt', name)
        extra = [os.path.join(dp, n) for dp, ds, fs in os.walk(args.dir) for n in fs + ds
                 if not (dp + '/' + n + '/').startswith(os.path.join(args.dir, 'opt', name) + '/')
                 and not (os.path.join(args.dir, 'opt') + '/').startswith(dp + '/' + n + '/')]
        if extra:
            die('%s holds files outside opt/%s (packages only own /opt/%s): %s' % (args.dir, name, name, ', '.join(sorted(extra)[:5])))
    path = build.build_package(src, info, args.key, args.out)
    print(path)


def header(recipe):
    h = {}
    for line in open(recipe, encoding='utf-8'):
        m = re.match(r'#\s*(PKG|NAME|VERSION|SUMMARY|DEPENDS|LINKS|LIBS|LICENSE|HOMEPAGE):\s*(.*?)\s*$', line)
        if m:
            h[m.group(1)] = m.group(2)
        if line.strip() and not line.startswith('#'):
            break
    return h


def cmd_recipe(args):
    h = header(args.recipe)
    for k in ('NAME', 'VERSION', 'SUMMARY'):
        if not h.get(k):
            die('the recipe has no "# %s:" line' % k)
    rootfs = os.environ.get('PKGBUILD_ROOTFS') or os.path.join(LFS, 'rootfs')       # (another tree, e.g. a copy of the stage tree, for tests)
    if not os.path.isdir(os.path.join(rootfs, 'usr', 'bin')):
        die('the PrivOS build tree %s is missing (recipes are built with its compilers)' % rootfs)
    work = tempfile.mkdtemp(prefix='pkgbuild-', dir=os.path.join(rootfs, 'tmp'))
    inside = '/tmp/' + os.path.basename(work)
    try:
        os.makedirs(work + '/dest')
        shutil.copy(args.recipe, work + '/recipe.sh')
        if h.get('PKG'):
            if not args.sources:
                die('the recipe names a tarball (# PKG:), give the folder with --sources')
            hits = sorted(f for f in os.listdir(args.sources) if re.match('^' + re.escape(h['PKG']) + r'\.tar\.[a-z0-9]+$', f, re.I))
            if not hits:
                die('no tarball for "%s" in %s' % (h['PKG'], args.sources))
            shutil.copy(os.path.join(args.sources, hits[0]), work + '/' + hits[0])
        script = ('set -e\ncd %s\nexport DESTDIR=%s/dest\n' % (inside, inside) +
                  ('tb=$(ls %s*.tar.* | head -1); tar --no-same-owner -xf "$tb"; cd "$(tar -tf "$tb" | head -1 | cut -d/ -f1)"\n' % h['PKG']
                   if h.get('PKG') else '') +
                  'bash -eo pipefail %s/recipe.sh\n' % inside)
        open(work + '/run.sh', 'w').write(script)
        cmd = ['unshare', '--map-root-user', '--map-auto', '--mount', '--pid', '--uts', '--fork', '--kill-child', '--mount-proc=' + rootfs + '/proc', 'bash', '-c', '''
            set -e
            python3 -I -c "import socket; socket.sethostname('privos')"   # own UTS namespace: a package must not carry the name of the build PC
            mount --rbind /dev "$0/dev"; mount --rbind /sys "$0/sys"; mount -t tmpfs tmpfs "$0/run"
            exec chroot "$0" /usr/bin/env -i HOME=/root TERM=xterm PATH=/usr/bin:/usr/sbin MAKEFLAGS="-j$(nproc)" LC_ALL=POSIX \\
                /usr/bin/bash "$1"''', rootfs, inside + '/run.sh']
        r = subprocess.run(cmd, stdin=subprocess.DEVNULL)
        if r.returncode != 0:
            die('the recipe failed (status %d)' % r.returncode)
        info = {'name': h['NAME'], 'version': h['VERSION'], 'summary': h['SUMMARY']}
        for k, key in (('LICENSE', 'license'), ('HOMEPAGE', 'homepage')):
            if h.get(k):
                info[key] = h[k]
        if h.get('DEPENDS'):
            info['depends'] = [x.strip() for x in h['DEPENDS'].split(',') if x.strip()]
        if h.get('LIBS'):
            info['libs'] = 'auto' if h['LIBS'] == 'auto' else [x.strip() for x in h['LIBS'].split(',') if x.strip()]
        if h.get('LINKS'):
            info['links'] = [dict(zip(('link', 'to'), x.strip().split('=', 1))) for x in h['LINKS'].split(',') if x.strip()]
        top = work + '/dest'
        src = os.path.join(top, 'opt', h['NAME'])
        if not os.path.isdir(src):
            die('the recipe installed nothing below $DESTDIR/opt/%s (use --prefix=/opt/%s)' % (h['NAME'], h['NAME']))
        extra = [n for n in os.listdir(top) if n != 'opt'] + [n for n in os.listdir(top + '/opt') if n != h['NAME']]
        if extra:
            die('the recipe installed files outside /opt/%s: %s' % (h['NAME'], ', '.join(sorted(extra))))
        print(build.build_package(src, info, args.key, args.out))
    finally:
        shutil.rmtree(work, ignore_errors=True)


def cmd_index(args):
    serial, n = build.build_index(args.repodir, args.key, args.name, args.serial)
    print('index.json and index.json.sig written: list %d, %d packages' % (serial, n))


def main():
    p = argparse.ArgumentParser(prog='pkgbuild.py', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('keygen')
    s.add_argument('path')
    s = sub.add_parser('package')
    s.add_argument('dir')
    s.add_argument('--destdir', action='store_true')
    for name in ('name', 'version', 'summary', 'description', 'license', 'homepage', 'arch', 'info'):
        s.add_argument('--' + name)
    s.add_argument('--depends', nargs='*')
    s.add_argument('--libs', nargs='*')
    s.add_argument('--link', action='append')
    s.add_argument('--key', required=True)
    s.add_argument('--out', default='.')
    s = sub.add_parser('recipe')
    s.add_argument('recipe')
    s.add_argument('--key', required=True)
    s.add_argument('--out', default='.')
    s.add_argument('--sources')
    s = sub.add_parser('index')
    s.add_argument('repodir')
    s.add_argument('--key', required=True)
    s.add_argument('--name', default='main')
    s.add_argument('--serial', type=int)
    args = p.parse_args()
    try:
        {'keygen': cmd_keygen, 'package': cmd_package, 'recipe': cmd_recipe, 'index': cmd_index}[args.cmd](args)
    except build.BuildError as e:
        die(str(e))


if __name__ == '__main__':
    main()
