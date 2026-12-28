#!/usr/bin/python3 -I
"""zenup-net: what zenup must not do as root. It runs as the user "privos-zen", who may write into /var/lib/privos-zen/in and nothing else (stage2/97-zenup.sh).

    zenup-net look      what is the newest release of Zen Browser? GitHub says it, with the checksum of the file (Zen signs nothing) -> in/release
    zenup-net get       loads it; goes on where an earlier attempt stopped -> in/zen.tar.xz
    zenup-net unpack    (without a network) -> in/tree"""
import contextlib
import json
import os
import re
import shutil
import sys
import tarfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, HERE + '/../update']                                # (the second one: from the source tree)
from download import Failed, load, opened, small

IN = os.environ.get('PRIVOS_ZEN_IN') or '/var/lib/privos-zen/in'          # (other places: for the tests)
RUN = os.environ.get('PRIVOS_ZEN_RUN') or '/run/privos-zenup'
PAGE = os.environ.get('PRIVOS_ZEN_PAGE') or 'https://github.com/zen-browser/desktop'
API = os.environ.get('PRIVOS_ZEN_API') or 'https://api.github.com/repos/zen-browser/desktop'
FILE = 'zen.linux-x86_64.tar.xz'
TAG = re.compile(r'[0-9][0-9A-Za-z.+-]{0,31}')
MOST, FILES, UNPACKED, SPARE = 400 << 20, 5000, 1500 << 20, 300 << 20


def tell(**what):
    with contextlib.suppress(OSError):
        with open(RUN + '/state.new', 'w') as f:
            json.dump(what, f)
        os.replace(RUN + '/state.new', RUN + '/state')


def asked():
    """what GitHub's interface for programs says. It answers 60 questions an hour for each address, and a Tor exit has many people behind it"""
    o = json.loads(small(API + '/releases/latest', 4 << 20, full=(403, 429)))
    if o['draft'] or o['prerelease']:
        raise ValueError
    a = next(a for a in o['assets'] if a['name'] == FILE)
    return o['tag_name'], (a.get('digest') or '').removeprefix('sha256:'), a['size']


def read_page():
    """the same from the page that people look at"""
    with opened(PAGE + '/releases/latest', patience=30) as r:
        tag = r.geturl().rsplit('/', 1)[-1]
    text = small('%s/releases/expanded_assets/%s' % (PAGE, tag), 4 << 20).decode('utf-8', 'replace')
    at = text.index('/releases/download/%s/%s"' % (tag, FILE))
    return tag, re.compile(r'sha256:([0-9a-f]{64})').search(text, at, at + 6000)[1], None


def look():
    error = 'no-net'
    for way in (asked, read_page):
        try:
            tag, sha256, size = way()
        except Failed as e:
            error = 'answer' if str(e) == 'no-release' else str(e)
            continue
        except OSError:                                                   # (an answer that says no, a connection that breaks)
            continue
        except (ValueError, KeyError, TypeError, StopIteration, AttributeError):
            error = 'answer'
            continue
        if isinstance(tag, str) and TAG.fullmatch(tag) and isinstance(sha256, str) and re.fullmatch(r'[0-9a-f]{64}', sha256) and (size is None or type(size) is int and 1 << 20 < size <= MOST):
            with open(IN + '/release.new', 'w') as f:
                json.dump({'tag': tag, 'sha256': sha256, 'size': size}, f)
            os.replace(IN + '/release.new', IN + '/release')
            return
        error = 'answer'
    raise Failed(error)


def get():
    with open(IN + '/release') as f:
        o = json.load(f)
    mine = 'zen-' + o['sha256'][:16]
    for e in os.scandir(IN):                                              # what is left of another version only takes room
        if e.name not in ('release', mine, mine + '.part'):
            shutil.rmtree(e.path) if e.is_dir(follow_symlinks=False) else os.unlink(e.path)
    if not os.path.exists(IN + '/' + mine):
        try:
            load('%s/releases/download/%s/%s' % (PAGE, o['tag'], FILE), IN + '/' + mine, o['size'], o['sha256'], SPARE, tell, most=MOST)
        except Failed as e:
            if str(e) == 'damaged':
                os.unlink(IN + '/' + mine + '.part')
            raise
    os.rename(IN + '/' + mine, IN + '/zen.tar.xz')


def unpack():
    """one folder "zen" with files and folders in it, and nothing else"""
    out, sum_, n = IN + '/tree', 0, 0
    shutil.rmtree(out, ignore_errors=True)
    os.mkdir(out)
    try:
        with tarfile.open(IN + '/zen.tar.xz', 'r|xz') as t:
            for m in t:
                name = os.path.normpath(m.name)
                n, sum_ = n + 1, sum_ + m.size
                if not (name == 'zen' or name.startswith('zen/')) or not (m.isreg() or m.isdir()) or n > FILES or sum_ > UNPACKED:
                    raise Failed('answer')
                m.mode = 0o755 if m.isdir() or m.mode & 0o111 else 0o644
                t.extract(m, out, set_attrs=False, filter='data')
                os.chmod(os.path.join(out, name), m.mode)
    except (tarfile.TarError, OSError, EOFError) as e:
        raise Failed('room' if isinstance(e, OSError) and e.errno == 28 else 'answer')
    os.unlink(IN + '/zen.tar.xz')


def main():
    what = sys.argv[1]
    tell(job=what)
    try:
        {'look': look, 'get': get, 'unpack': unpack}[what]()
        tell()
    except Failed as e:
        tell(error=str(e))
        sys.exit('zenup-net: %s: %s' % (what, e))


if __name__ == '__main__':
    main()
