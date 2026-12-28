#!/usr/bin/env python3
"""Builds the website on GitHub (.github/workflows/pages.yml). Python standard library only; needs the `gh` program (every GitHub
runner has it).

    python3 -I site/ghbuild.py [--preview] OUTDIR     # OUTDIR must not exist yet; --preview as in build.py
    python3 -I site/ghbuild.py --selftest      # the same, against a stand-in for gh (part of: python3 -I site/build.py check)

Environment:
  GITHUB_REPOSITORY  OWNER/NAME (set by GitHub Actions)
  GH_TOKEN           what `gh` needs (the workflow gives it the token of the run; reading a public repository needs no rights)
  PAGES_BASE_URL     the address of the site, from actions/configure-pages (default: https://OWNER.github.io/NAME/)
  GPG_FINGERPRINT    optional: the fingerprint of the key that signs SHA256SUMS (a repository variable of the same name)

What it does: it looks for the newest published release of the repository (a pre-release counts, a draft does not); takes the files
SHA256SUMS and SHA256SUMS.asc from it and the sizes of all its files from its list of files (nothing big is downloaded); and runs
build.py with the addresses of GitHub: the download links go to the release, the source archives to the page of the release. Without
a release the site is built without download data (the page says that the first release is not out yet). The site is made from the
files of the repository and the checksums of the release; a release can change nothing else on it."""
import json
import os
import re
import subprocess
import sys
import tempfile
from urllib.parse import quote

HERE = os.path.dirname(os.path.abspath(__file__))


class GhError(Exception):
    pass


def gh(*args):
    try:
        p = subprocess.run(['gh'] + list(args), capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise GhError('gh %s: %s' % (' '.join(args[:2]), e))
    if p.returncode != 0:
        raise GhError('gh %s failed: %s' % (' '.join(args[:2]), (p.stderr or p.stdout).strip()[:300]))
    return p.stdout


def release_args(repo, tmp):
    """-> the build.py options of the newest release, or [] when there is none (or it has no SHA256SUMS)"""
    tags = json.loads(gh('release', 'list', '--repo', repo, '--exclude-drafts', '--limit', '1', '--json', 'tagName') or '[]')
    if not tags:
        print('ghbuild: the repository has no release yet; building the site without download data')
        return []
    tag = tags[0]['tagName']
    folder = os.path.join(tmp, 'release')
    os.makedirs(folder)
    try:
        gh('release', 'download', tag, '--repo', repo, '--pattern', 'SHA256SUMS*', '--dir', folder)
    except GhError as e:
        print('::warning::the release %s has no SHA256SUMS (%s); building the site without download data' % (tag, e))
        return []
    if not os.path.isfile(os.path.join(folder, 'SHA256SUMS')):
        print('::warning::the release %s has no SHA256SUMS; building the site without download data' % tag)
        return []
    info = json.loads(gh('release', 'view', tag, '--repo', repo, '--json', 'assets'))
    sizes = {a['name']: a['size'] for a in info.get('assets', []) if isinstance(a.get('name'), str) and isinstance(a.get('size'), int)}
    sizes_file = os.path.join(tmp, 'sizes.json')
    with open(sizes_file, 'w') as f:
        json.dump(sizes, f)
    t = quote(tag, safe='')
    print('ghbuild: the release is %s (%d files)' % (tag, len(sizes)))
    return ['--release', folder, '--sizes', sizes_file,
            '--base-url', 'https://github.com/%s/releases/download/%s' % (repo, t),
            '--sources-url', 'https://github.com/%s/releases/tag/%s' % (repo, t)]


def build(out, preview=False):
    repo = os.environ.get('GITHUB_REPOSITORY', '')
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repo):
        raise GhError('GITHUB_REPOSITORY is "%s", not OWNER/NAME' % repo)
    owner, name = repo.split('/')
    site_url = os.environ.get('PAGES_BASE_URL', '').strip() or 'https://%s.github.io/%s/' % (owner.lower(), name)
    if not site_url.startswith('https://'):
        raise GhError('PAGES_BASE_URL is "%s", not an https address' % site_url)
    cmd = [sys.executable, '-I', '-B', os.path.join(HERE, 'build.py'), '--out', out, '--site-url', site_url,
           '--repo-url', 'https://github.com/' + repo]
    if preview:
        cmd.append('--preview')
    fpr = os.environ.get('GPG_FINGERPRINT', '').strip()
    if fpr:
        cmd += ['--gpg-fingerprint', fpr]
    with tempfile.TemporaryDirectory(prefix='privos-ghbuild-') as tmp:
        cmd += release_args(repo, tmp)
        return subprocess.run(cmd).returncode


# ---------------------------------------------------------------- the test, with a stand-in for gh
STUB = '''#!%(python)s
import json, os, sys
a = sys.argv[1:]
mode = os.environ.get('STUB_RELEASE', 'one')
SUMS = %(sums)r
if a[:2] == ['release', 'list']:
    print(json.dumps([] if mode == 'none' else [{'tagName': 'v9.9.9'}]))
elif a[:2] == ['release', 'download']:
    if mode == 'nosums':
        sys.stderr.write('no assets match the file pattern\\n'); sys.exit(1)
    d = a[a.index('--dir') + 1]
    open(os.path.join(d, 'SHA256SUMS'), 'w').write(SUMS)
    open(os.path.join(d, 'SHA256SUMS.asc'), 'w').write('signature\\n')
elif a[:2] == ['release', 'view']:
    names = {'privos-9.9.9-x86_64.img.zst': 783000000, 'privos-9.9.9-build-tree.tar.zst': 7600000, 'a.tar.xz': 5000000, 'b.tar.gz': 3000000}
    print(json.dumps({'assets': [{'name': n, 'size': s, 'url': 'https://x/' + n} for n, s in names.items()]}))
else:
    sys.stderr.write('stand-in for gh: unknown call %%r\\n' %% (a,)); sys.exit(2)
'''


def selftest():
    import hashlib
    import shutil
    problems = []
    tmp = tempfile.mkdtemp(prefix='privos-ghbuild-test-')
    try:
        v = '9.9.9'
        h = lambda s: hashlib.sha256(s.encode()).hexdigest()
        sums = '%s  privos-%s-x86_64.img\n%s  privos-%s-x86_64.img.zst\n%s  privos-%s-build-tree.tar.zst\n%s  sources/a.tar.xz\n%s  sources/b.tar.gz\n' % (
            h('raw'), v, h('img'), v, h('tree'), v, h('a'), h('b'))
        binp = os.path.join(tmp, 'bin')
        os.makedirs(binp)
        with open(os.path.join(binp, 'gh'), 'w') as f:
            f.write(STUB % {'python': sys.executable, 'sums': sums})
        os.chmod(os.path.join(binp, 'gh'), 0o755)
        base_env = dict(os.environ, PATH=binp + os.pathsep + os.environ.get('PATH', ''), GITHUB_REPOSITORY='example/privos',
                        PAGES_BASE_URL='https://example.github.io/privos', GPG_FINGERPRINT='0123 4567 89AB CDEF')
        for mode, label in (('one', 'a release'), ('none', 'no release'), ('nosums', 'a release without SHA256SUMS')):
            out = os.path.join(tmp, 'out-' + mode)
            p = subprocess.run([sys.executable, '-I', '-B', os.path.abspath(__file__), '--preview', out], env=dict(base_env, STUB_RELEASE=mode),
                               capture_output=True, text=True)
            if p.returncode != 0:
                problems.append('%s: ghbuild failed: %s' % (label, (p.stderr or p.stdout).strip()[-300:]))
                continue
            page = open(os.path.join(out, 'index.html'), encoding='utf-8').read()
            want = ['rel="canonical" href="https://example.github.io/privos/"', 'href="https://github.com/example/privos"',
                    'https://github.com/example/privos/issues']
            if mode == 'one':
                want += ['https://github.com/example/privos/releases/download/v9.9.9/privos-9.9.9-x86_64.img.zst', '783 MB',
                         'href="https://github.com/example/privos/releases/tag/v9.9.9"', h('img'), '0123 4567 89AB CDEF',
                         'SHA256SUMS.asc']
            else:
                want += ['first release']
            for w in want:
                if w not in page:
                    problems.append('%s: the page does not have %s' % (label, w))
            if mode != 'one' and 'releases/download' in page:
                problems.append('%s: the page has download links' % label)
        for bad, why in (({'GITHUB_REPOSITORY': 'no-slash'}, 'a bad repository name'), ({'PAGES_BASE_URL': 'http://x.example/'}, 'an address without https')):
            p = subprocess.run([sys.executable, '-I', '-B', os.path.abspath(__file__), '--preview', os.path.join(tmp, 'out-bad')], env=dict(base_env, **bad),
                               capture_output=True, text=True)
            if p.returncode == 0:
                problems.append('%s was accepted' % why)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    for p in problems:
        print('  ' + p)
    print('ghbuild test: %d problem%s' % (len(problems), '' if len(problems) == 1 else 's'))
    return 1 if problems else 0


def main(argv):
    if argv == ['--selftest']:
        return selftest()
    preview = '--preview' in argv
    rest = [a for a in argv if a != '--preview']
    if len(rest) != 1 or rest[0].startswith('-'):
        print(__doc__)
        return 2
    try:
        return build(rest[0], preview)
    except (GhError, json.JSONDecodeError, KeyError) as e:
        print('::error::ghbuild: %s' % e)
        return 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
