#!/usr/bin/python3 -I
"""update-fetch: the only part of privos-update that speaks to the network. It runs as the user "privos-update", who may write into the
folder where the download arrives and nothing else (stage2/97-update.sh). What it brings is worth nothing until privos-update, as root,
has checked the signature and the checksum.

    update-fetch check     UPDATE and UPDATE.sig of the newest release
    update-fetch get       the file that the offer names; it goes on where an earlier attempt stopped"""
import contextlib
import importlib.machinery
import importlib.util
import json
import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from download import Failed, load, small

RUN = os.environ.get('PRIVOS_FETCH_RUN') or '/run/privos-update'          # (other places: for the tests)
TOOL = os.environ.get('PRIVOS_FETCH_TOOL') or '/usr/sbin/privos-update'


def tool():
    """privos-update has the names, the places and the description of a release"""
    spec = importlib.util.spec_from_loader('tool', importlib.machinery.SourceFileLoader('tool', TOOL))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def tell(**what):
    with contextlib.suppress(OSError):
        with open(RUN + '/state.new', 'w') as f:
            json.dump(what, f)
        os.replace(RUN + '/state.new', RUN + '/state')


def check(t):
    base = t.source() + '/latest/download/'
    for name, most in (('UPDATE', 65536), ('UPDATE.sig', 64)):
        data = small(base + name, most)
        with open('%s/in/%s.new' % (t.STATE, name), 'wb') as f:
            f.write(data)
    for name in ('UPDATE', 'UPDATE.sig'):
        os.replace('%s/in/%s.new' % (t.STATE, name), '%s/in/%s' % (t.STATE, name))


def get(t):
    o = t.offered()
    if not o:
        raise Failed('answer')
    whole = '%s/in/%s' % (t.STATE, o['file'])
    for e in os.scandir(t.STATE + '/in'):                  # what is left of another version only takes room
        if e.path not in (whole, whole + '.part') and e.name not in ('UPDATE', 'UPDATE.sig'):
            os.unlink(e.path)
    load('%s/download/%s/%s' % (t.source(), o['tag'], o['file']), whole, o['size'], o['sha256'], t.SPARE, lambda have, size, speed: tell(job='get', have=have, speed=speed))


def main():
    what, t = sys.argv[1], tool()
    tell(job=what)
    try:
        if not t.source():
            raise Failed('answer')
        {'check': check, 'get': get}[what](t)
        tell()
    except Failed as e:
        if str(e) == 'damaged':
            for n in os.listdir(t.STATE + '/in'):
                if n.endswith('.part'):
                    os.unlink('%s/in/%s' % (t.STATE, n))
        tell(error=str(e), failed=what)
        sys.exit('update-fetch: ' + str(e))


if __name__ == '__main__':
    main()
