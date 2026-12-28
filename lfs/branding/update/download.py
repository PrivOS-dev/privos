"""Loads files from the web with patience: connections over Tor break, and what is there already is not loaded twice. For the two programs that fetch new
versions, both without any rights: update-fetch (PrivOS itself) and zenup-net (the browser)."""
import hashlib
import http.client
import os
import re
import ssl
import time
import urllib.error
import urllib.request

TRIES, WAIT = 8, float(os.environ.get('PRIVOS_FETCH_WAIT') or 4)          # so often without a single new byte; seconds after the first of them, then longer
STALL = 90                                                # seconds without a byte: that connection is dead


class Failed(Exception):
    """in one word: no-net, no-release (the file does not exist), busy (somebody else has asked too often), answer (that makes no sense), damaged, room"""


class OnlyHttps(urllib.request.HTTPRedirectHandler):
    """a release file is behind a redirect to another host: fine, as long as it stays encrypted"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.startswith('https://'):
            raise Failed('answer')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def opened(url, start=0, patience=STALL):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=ssl.create_default_context()), OnlyHttps())
    opener.addheaders = [('User-Agent', 'curl/8'), ('Accept', '*/*')] + ([('Range', 'bytes=%d-' % start)] if start else [])
    return opener.open(url, timeout=patience)


def small(url, most, full=()):
    """a small file, whole. full: answers that mean "too many have asked from this address", there is no use in asking again at once"""
    for n in range(4):
        try:
            with opened(url, patience=30) as r:
                data = r.read(most + 1)
            if len(data) > most:
                raise Failed('answer')
            return data
        except urllib.error.HTTPError as e:
            e.close()
            if e.code == 404:
                raise Failed('no-release')
            if e.code in full:
                raise Failed('busy')
        except (OSError, http.client.HTTPException):
            pass
        time.sleep(WAIT / 2 * n)
    raise Failed('no-net')


def room(folder, bytes_):
    v = os.statvfs(folder)
    return v.f_bavail * v.f_frsize >= bytes_


def load(url, whole, size, sha256, spare, tell, most=0):
    """The big file behind `url` becomes `whole`, and goes on where an earlier attempt stopped (whole.part). size: None when nobody has said it (then the first
    answer says it, `most` at the most). spare: so many bytes stay free on the disk. tell(have=, size=, speed=): how far it is"""
    part, tries, marks = whole + '.part', 0, []
    with open(part, 'ab') as f:
        have = f.tell()
        if size and have > size:
            have = 0
            f.truncate(0)
        if size and not room(os.path.dirname(part), size - have + spare):
            raise Failed('room')
        while size is None or have < size:
            before = have
            try:
                with opened(url, have) as r:
                    there = re.fullmatch(r'bytes (\d+)-\d+/(\d+)', r.headers.get('Content-Range') or '') if r.status == 206 else None
                    if have and not (there and int(there[1]) == have):
                        have = before = 0                  # (this server starts from the beginning again)
                        f.truncate(0)
                    if size is None:
                        size = int(there[2]) if there else int(r.headers.get('Content-Length') or 0)
                        if not 0 < size <= most:
                            raise Failed('answer')
                        if not room(os.path.dirname(part), size - have + spare):
                            raise Failed('room')
                    while have < size and (block := r.read1(1 << 18)):
                        if have + len(block) > size:
                            raise Failed('damaged')
                        f.write(block)
                        have += len(block)
                        now = time.monotonic()
                        if not marks or now - marks[-1][0] > 1:
                            marks = [m for m in marks if now - m[0] < 15] + [(now, have)]
                            tell(have=have, size=size, speed=int((have - marks[0][1]) / max(1, now - marks[0][0])))
            except urllib.error.HTTPError as e:
                e.close()
                if e.code == 404:
                    raise Failed('no-release')
                if e.code == 416:                          # (it has nothing behind what we have)
                    if size is not None or e.headers.get('Content-Range') != 'bytes */%d' % have:
                        raise Failed('damaged')
                    size = have
            except (OSError, http.client.HTTPException):
                pass
            f.flush()
            tries = 0 if have > before else tries + 1
            if size is None or have < size:
                if tries >= TRIES:
                    raise Failed('no-net')
                tell(have=have, size=size or 0, speed=0)
                time.sleep(min(60, WAIT * 2 ** max(0, tries - 1)))
        os.fsync(f.fileno())
    with open(part, 'rb') as f:
        if hashlib.file_digest(f, 'sha256').hexdigest() != sha256:
            raise Failed('damaged')
    os.replace(part, whole)
