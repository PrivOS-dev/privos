"""What the vault keeps besides files: logins (a name and a password), the keys of 2FA codes, and notes.

Logins and codes are two small JSON files in the hidden folder /.privos of the vault. Each is written as a whole, together with a copy of what was
there before (*.old), in one step; a file that cannot be read is never written over. Notes are ordinary Markdown files in the folder /Notes: every
other program can read them, too. Only this process sees a password or the key of a code, unless the window asks for one to show or copy it.
"""
from __future__ import annotations

import base64
import binascii
import csv
import hashlib
import hmac
import io
import json
import posixpath
import re
import secrets
import struct
import threading
import time
import uuid
from urllib.parse import parse_qs, quote, unquote, urlsplit

from .areas import FilesError, check_name

ROOT = "/.privos"
NOTES = "/Notes"
MAX_ITEMS = 20000
MAX_LIST = 32 << 20
MAX_NOTE = 2 << 20
MAX_NOTES = 5000
MAX_CSV = 32 << 20
OLD = 10                                       # so many earlier passwords are kept
ALGOS = {"SHA1": hashlib.sha1, "SHA256": hashlib.sha256, "SHA512": hashlib.sha512}
FIELDS = {"title": 200, "user": 500, "password": 2000, "url": 2000, "note": 20000}
SIMILAR = set("Il1|O0")
ODD = re.compile("[\\x00-\\x08\\x0b-\\x1f\\x7f-\\x9f\\ud800-\\udfff]")


def clean(value, limit: int, lines: bool = False) -> str:
    """a text from the window. In a field no control characters: they could not be typed into a window. From a text of several lines they are left out"""
    if value is None:
        return ""
    if not isinstance(value, str) or len(value) > limit:
        raise FilesError("invalid", "this text is too long")
    if lines:
        return ODD.sub("", value.replace("\r\n", "\n").replace("\r", "\n"))
    if ODD.search(value) or "\n" in value or "\t" in value:
        raise FilesError("invalid", "this text has characters that cannot be used here")
    return value


# --------------------------------------------------------------------------------------------------------------- 2FA codes (RFC 4226 and 6238)
def clean_key(text) -> str:
    s = re.sub(r"[\s\-]", "", text if isinstance(text, str) else "").upper().rstrip("=")
    if not re.fullmatch(r"[A-Z2-7]+", s):
        raise FilesError("codekey", "that is no key for 2FA codes (only the letters a to z and the digits 2 to 7)")
    if len(s) < 16 or len(s) > 1024 or len(s) % 8 in (1, 3, 6):
        raise FilesError("codeshort", "that key is not complete")
    return s


def number(value, fallback: int, allowed) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return fallback
    if n not in allowed:
        raise FilesError("codekind", "this kind of 2FA code is not supported")
    return n


def make_code(item: dict, now: float) -> tuple[str, float]:
    """(the code, seconds until the next one)"""
    period, digits = item["period"], item["digits"]
    key = base64.b32decode(item["secret"] + "=" * (-len(item["secret"]) % 8))
    mac = hmac.new(key, struct.pack(">Q", int(now // period)), ALGOS[item["algo"]]).digest()
    at = mac[-1] & 15
    return str((struct.unpack(">I", mac[at:at + 4])[0] & 0x7FFFFFFF) % 10 ** digits).zfill(digits), period - now % period


def one_code(issuer, name, secret, digits=6, period=30, algo="SHA1") -> dict:
    algo = str(algo or "SHA1").upper().replace("-", "").removeprefix("HMAC")
    if algo not in ALGOS:
        raise FilesError("codekind", "this kind of 2FA code is not supported")
    return {"issuer": clean((issuer or "").strip(), 200), "name": clean((name or "").strip(), 300), "secret": clean_key(secret),
            "digits": number(digits, 6, range(6, 9)), "period": number(period, 30, range(10, 301)), "algo": algo}


def read_codes(text: str) -> list[dict]:
    """what is behind a QR code (or a link) for 2FA: one code, or the many of an export of Google Authenticator"""
    text = text.strip()
    if text.lower().startswith("otpauth-migration://"):
        return _read_export(text)
    try:
        u = urlsplit(text)
        q = {k.lower(): v[0] for k, v in parse_qs(u.query).items()}
    except ValueError:
        u, q = None, {}
    if u is None or u.scheme != "otpauth":
        raise FilesError("nocode", "this is no QR code for 2FA")
    if u.netloc.lower() != "totp":
        raise FilesError("codekind", "this kind of 2FA code is not supported")          # (hotp: counts instead of looking at the clock)
    label, issuer = unquote(u.path.lstrip("/")), q.get("issuer", "")            # "GitHub:violet", or only the name
    if issuer and label.startswith(issuer + ":"):
        name = label[len(issuer) + 1:]
    else:
        head, sep, rest = label.partition(":")
        issuer, name = (issuer or head, rest) if sep else (issuer, label)
    return [one_code(issuer, name, q.get("secret", ""), q.get("digits", 6), q.get("period", 30), q.get("algorithm", "SHA1"))]


def _wire(b: bytes):
    """the fields of a protobuf message: (number, value)"""
    def varint(i):
        n = shift = 0
        while True:
            c = b[i]
            i, n, shift = i + 1, n | (c & 0x7F) << shift, shift + 7
            if not c & 0x80:
                return n, i
    i = 0
    while i < len(b):
        key, i = varint(i)
        if key & 7 == 0:
            v, i = varint(i)
        elif key & 7 == 2:
            n, i = varint(i)
            v, i = b[i:i + n], i + n
            if len(v) != n:
                raise IndexError
        else:
            raise ValueError
        yield key >> 3, v


def _read_export(text: str) -> list[dict]:
    out = []
    try:
        data = re.search(r"[?&]data=([^&]*)", text).group(1)
        raw = base64.b64decode(unquote(data).replace(" ", "+").replace("-", "+").replace("_", "/") + "==")
        for n, v in _wire(raw):
            if n != 1:
                continue
            f = dict(_wire(v))
            if f.get(6, 2) != 2:                       # counting codes are not supported
                continue
            issuer, name = f.get(3, b"").decode("utf-8", "replace"), f.get(2, b"").decode("utf-8", "replace")
            head, sep, rest = name.partition(":")
            if sep and issuer in ("", head):
                issuer, name = head, rest
            out.append(one_code(issuer, name, base64.b32encode(f.get(1, b"")).decode(), 8 if f.get(5) == 2 else 6, 30, {2: "SHA256", 3: "SHA512"}.get(f.get(4), "SHA1")))
    except (AttributeError, IndexError, ValueError, TypeError, binascii.Error):
        raise FilesError("nocode", "this export cannot be read") from None
    if not out:
        raise FilesError("codekind", "this kind of 2FA code is not supported")
    return out


def uri_of(c: dict) -> str:
    label = quote(c["issuer"] + ":" if c["issuer"] else "", safe=":") + quote(c["name"] or "account", safe="@")
    return "otpauth://totp/%s?secret=%s%s&algorithm=%s&digits=%d&period=%d" % (label, c["secret"], "&issuer=" + quote(c["issuer"], safe="") if c["issuer"] else "", c["algo"], c["digits"], c["period"])


# --------------------------------------------------------------------------------------------------------------- passwords
def make_password(length: int, symbols: bool = True, similar: bool = False) -> str:
    """by chance, from the generator of the system; one of every kind is always there"""
    kinds = ["abcdefghijklmnopqrstuvwxyz", "ABCDEFGHIJKLMNOPQRSTUVWXYZ", "0123456789"] + (["!#$%&*+-=?@_"] if symbols else [])
    if not similar:
        kinds = ["".join(c for c in k if c not in SIMILAR) for k in kinds]
    everything = "".join(kinds)
    while True:
        p = "".join(secrets.choice(everything) for _ in range(length))
        if all(any(c in k for c in p) for k in kinds):
            return p


def host_of(url: str) -> str:
    """the name of the website behind an address: www.example.org/login -> example.org"""
    try:
        h = (urlsplit(url if "//" in url else "//" + url).hostname or "").removeprefix("www.")
    except ValueError:
        return ""
    return h


COLUMNS = {"title": ("title", "name", "account", "item name", "titel"), "url": ("url", "login_uri", "uri", "website", "web site", "login url", "webseite", "website address"),
           "user": ("username", "login_username", "user", "user name", "login", "login name", "email", "e-mail", "benutzername"),
           "password": ("password", "login_password", "pass", "passwort", "kennwort"), "note": ("note", "notes", "extra", "comments", "notizen"),
           "totp": ("totp", "login_totp", "otpauth", "otp", "otp auth", "2fa", "one-time password")}


def read_csv(raw: bytes) -> list[dict]:
    """the list of passwords that a browser or another password manager writes: rows with title, url, user, password, note and totp"""
    text = raw.decode("utf-8-sig", "replace") if raw[:2] not in (b"\xff\xfe", b"\xfe\xff") else raw.decode("utf-16", "replace")
    head = text.split("\n", 1)[0]
    try:
        rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=max(",;\t", key=head.count)))
    except csv.Error:
        rows = []
    names = [c.strip().lower() for c in rows[0]] if rows else []
    at = {k: next((names.index(w) for w in words if w in names), None) for k, words in COLUMNS.items()}
    if at["password"] is None or (at["user"] is None and at["title"] is None and at["url"] is None):
        raise FilesError("nocsv", "this is no list of passwords")
    return [{k: r[i].strip(" ") if i is not None and i < len(r) else "" for k, i in at.items()} for r in rows[1:] if any(r)]


# --------------------------------------------------------------------------------------------------------------- in the vault
class Keep:
    def __init__(self, vault):
        self.v = vault
        self.lock = threading.RLock()
        self.cache: dict = {}

    def _items(self, kind: str) -> list[dict]:
        with self.lock:
            path = posixpath.join(ROOT, kind + ".json")
            mark = self.v.stat(path).id if self.v.exists(path) else None              # (another one: somebody changed the file, or a change was taken back)
            if self.cache.get(kind, (0, None))[0] != mark:
                items = []
                if mark is not None:
                    try:
                        d = json.loads(self.v.read_file(path, MAX_LIST).decode("utf-8"))
                        items = d["items"]
                        if d["version"] != 1 or not isinstance(items, list) or not all(isinstance(i, dict) and isinstance(i.get("id"), str) for i in items):
                            raise ValueError
                    except (ValueError, KeyError, TypeError):
                        raise FilesError("listbad", "the list in the vault cannot be read; nothing is changed in it") from None
                self.cache[kind] = (mark, items)
            return self.cache[kind][1]

    def _write(self, kind: str, items: list[dict]) -> None:
        """the whole list in one step, with what was there before next to it"""
        if len(items) > MAX_ITEMS:
            raise FilesError("toolarge", "there are too many")
        path = posixpath.join(ROOT, kind + ".json")
        data = json.dumps({"version": 1, "items": items}, ensure_ascii=False, indent=1).encode("utf-8")
        with self.v.transaction():
            self.v.mkdir(ROOT, exist_ok=True, mode=0o700)
            if self.v.exists(path):
                self.v.write_file(path + ".old", self.v.read_file(path, MAX_LIST), mode=0o600)
            self.v.write_file(path, data, mode=0o600)

    def _find(self, kind: str, key) -> dict:
        i = next((i for i in self._items(kind) if i["id"] == key), None)
        if i is None:
            raise FilesError("notfound", "it is not there any more")
        return i

    # ---- logins
    def _code_of(self, login: dict) -> dict | None:
        """the 2FA code that belongs to a login: the one that was chosen, else the only one of that name"""
        codes = self._items("codes")
        if login.get("code") == "-":
            return None
        chosen = next((c for c in codes if c["id"] == login.get("code")), None)
        if chosen or login.get("code"):
            return chosen
        names = ({login["title"].casefold()} | set(host_of(login["url"]).casefold().split(".")[:-1])) - {""}
        same = [c for c in codes if (c["issuer"] or c["name"]).casefold() in names]
        exact = [c for c in same if c["name"].casefold() == login["user"].casefold()]
        return exact[0] if len(exact) == 1 else same[0] if len(same) == 1 else None

    def logins(self) -> list[dict]:
        with self.lock:
            items = self._items("logins")
            count: dict = {}
            for i in items:
                count[i["password"]] = count.get(i["password"], 0) + 1
            return [{"id": i["id"], "title": i["title"], "user": i["user"], "url": i["url"], "changed": i["changed"], "has": i["password"] != "", "note": i["note"] != "",
                     "code": self._code_of(i) is not None, "same": i["password"] != "" and count[i["password"]] > 1, "short": 0 < len(i["password"]) < 10} for i in items]

    def login(self, key) -> dict:
        with self.lock:
            i = self._find("logins", key)
            c = self._code_of(i)
            return {**i, "code": i.get("code", ""), "code_id": c["id"] if c else "", "old": list(i.get("old", []))}

    def save_login(self, new) -> dict:
        if not isinstance(new, dict):
            raise FilesError("invalid", "nothing to save")
        d = {k: clean(new.get(k), n, lines=k == "note") for k, n in FIELDS.items()}
        d["title"], d["url"] = d["title"].strip(), d["url"].strip()
        d["title"] = d["title"] or host_of(d["url"]) or d["user"].strip()
        if not d["title"]:
            raise FilesError("notitle", "it needs a name")
        d["code"] = clean(new.get("code"), 64)
        now = int(time.time())
        with self.lock:
            items = list(self._items("logins"))
            at = next((n for n, i in enumerate(items) if i["id"] == new.get("id")), None) if new.get("id") else None
            if new.get("id") and at is None:
                raise FilesError("notfound", "it is not there any more")
            was = items[at] if at is not None else {"id": uuid.uuid4().hex, "made": now, "changed": now, "old": []}
            if at is not None and was["password"] != d["password"]:
                if was["password"]:
                    d["old"] = ([{"password": was["password"], "until": now}] + was.get("old", []))[:OLD]
                d["changed"] = now
            item = {**was, **d}
            if at is None:
                items.append(item)
            else:
                items[at] = item
            self._write("logins", items)
            return {"id": item["id"]}

    def delete(self, kind: str, key) -> None:
        with self.lock:
            self._find(kind, key)
            self._write(kind, [i for i in self._items(kind) if i["id"] != key])

    def import_logins(self, raw: bytes) -> dict:
        rows, now = read_csv(raw), int(time.time())
        with self.lock:
            items, codes = list(self._items("logins")), list(self._items("codes"))
            seen = {(i["title"], i["user"], i["password"]) for i in items}
            added = known = bad = 0
            for r in rows:
                try:
                    d = {k: clean(r[k], n, lines=k == "note") for k, n in FIELDS.items()}
                except FilesError:
                    bad += 1
                    continue
                d["title"] = d["title"].strip() or host_of(d["url"]) or d["user"]
                if not d["title"] or not (d["password"] or d["user"]):
                    bad += 1
                    continue
                if (d["title"], d["user"], d["password"]) in seen:
                    known += 1
                    continue
                seen.add((d["title"], d["user"], d["password"]))
                item = {"id": uuid.uuid4().hex, "made": now, "changed": now, "old": [], "code": "", **d}
                if r["totp"]:
                    try:
                        t = r["totp"]
                        c = read_codes(t)[0] if "://" in t else one_code(d["title"], d["user"], t)
                        c["issuer"] = c["issuer"] or d["title"]
                        same = next((x for x in codes if x["secret"] == c["secret"]), None)
                        if same is None:
                            same = {"id": uuid.uuid4().hex, "made": now, **c}
                            codes.append(same)
                        item["code"] = same["id"]
                    except FilesError:
                        pass                                       # the login is worth keeping without it
                items.append(item)
                added += 1
            if added:
                with self.v.transaction():
                    if len(codes) != len(self._items("codes")):
                        self._write("codes", codes)
                    self._write("logins", items)
            return {"added": added, "known": known, "bad": bad}

    # ---- 2FA codes
    def codes(self, only=None) -> list[dict]:
        with self.lock:
            now, out = time.time(), []
            for c in self._items("codes"):
                if only is None or c["id"] in only:
                    code, left = make_code(c, now)
                    out.append({"id": c["id"], "issuer": c["issuer"], "name": c["name"], "code": code, "left": round(left, 2), "period": c["period"]})
            return out

    def add_codes(self, new: list[dict]) -> dict:
        with self.lock:
            items, ids, known = list(self._items("codes")), [], 0
            for c in new:
                same = next((i for i in items if i["secret"] == c["secret"]), None)
                if same is not None:
                    known += 1
                else:
                    same = {"id": uuid.uuid4().hex, "made": int(time.time()), **c}
                    items.append(same)
                ids.append(same["id"])
            if known < len(new):
                self._write("codes", items)
            return {"codes": self.codes(set(ids)), "known": known}

    def rename_code(self, key, issuer, name) -> None:
        issuer, name = clean(issuer, 200).strip(), clean(name, 300).strip()
        if not issuer and not name:
            raise FilesError("notitle", "it needs a name")
        with self.lock:
            self._find("codes", key)
            self._write("codes", [{**i, "issuer": issuer, "name": name} if i["id"] == key else i for i in self._items("codes")])

    def code_now(self, key) -> str:
        return make_code(self._find("codes", key), time.time())[0]

    def code_uri(self, key) -> str:
        return uri_of(self._find("codes", key))

    # ---- what is typed into a window
    def keys_for(self, key, what: str, enter: bool) -> str:
        with self.lock:
            i = self._find("logins", key)
            if what == "code":
                c = self._code_of(i)
                if c is None:
                    raise FilesError("notfound", "there is no 2FA code for it")
                code, left = make_code(c, time.time())
                if left < 2:                                       # it would be too old when the website looks at it
                    time.sleep(left + 0.05)
                    code = make_code(c, time.time())[0]
                text = code
            else:
                text = {"both": i["user"] + "\t" + i["password"] if i["user"] else i["password"], "user": i["user"], "password": i["password"]}.get(what)
            if not text:
                raise FilesError("notfound", "there is nothing to type")
            return text + ("\n" if enter else "")

    # ---- notes
    def _note(self, path) -> str:
        p = posixpath.normpath(path) if isinstance(path, str) and path.startswith(NOTES + "/") and "\0" not in path else ""
        if not p.startswith(NOTES + "/") or not p.lower().endswith(".md"):
            raise FilesError("invalid", "this is no note")
        return p

    def _paths(self) -> list:
        """(path, size, time) of every note"""
        out, todo = [], [NOTES] if self.v.isdir(NOTES) else []
        while todo and len(out) < MAX_NOTES:
            d = todo.pop()
            for e in self.v.scandir(d):
                p = posixpath.join(d, e.name)
                if e.stat.is_dir and not e.name.startswith("."):
                    todo.append(p)
                elif not e.stat.is_dir and e.name.lower().endswith(".md") and not e.name.startswith("."):
                    out.append((p, e.stat.size, e.stat.mtime_ns / 1e9))
        return out

    def _text(self, path: str) -> str:
        return self.v.read_file(path, MAX_NOTE).decode("utf-8", "replace").replace("\r\n", "\n")

    def notes(self, query: str = "") -> list[dict]:
        q, out = query.casefold().strip(), []
        for p, size, mtime in self._paths():
            name = posixpath.relpath(p, NOTES)[:-3]
            lines = [l.strip() for l in self._text(p).split("\n")] if size <= MAX_NOTE else []
            text = [l for l in lines if l and l != "---"]
            if q:
                hit = next((l for l in text if q in l.casefold()), None)
                if hit is None and q not in name.casefold():
                    continue
                if hit is not None:
                    at = max(0, hit.casefold().find(q) - 40)
                    text = [("… " if at else "") + hit[at:]]
            out.append({"path": p, "name": posixpath.basename(name), "folder": posixpath.dirname(name), "time": mtime, "head": re.sub(r"^#+\s*", "", text[0])[:160] if text else ""})
        return sorted(out, key=lambda n: -n["time"])

    def note(self, path) -> dict:
        p = self._note(path)
        return {"path": p, "text": self._text(p)}

    def save_note(self, path, text) -> None:
        p = self._note(path)
        data = clean(text, MAX_NOTE, lines=True).encode("utf-8")
        if len(data) > MAX_NOTE:
            raise FilesError("toolarge", "this note is too long")
        with self.v.transaction():
            self.v.mkdir(posixpath.dirname(p), parents=True, exist_ok=True)
            self.v.write_file(p, data, mode=0o600)

    def _free(self, name, but="") -> str:
        """a name the user typed ("Plan" or "Work/Plan") -> the path of a note that is not there yet (`but`: the one that gets this name)"""
        parts = [check_name(x.strip()) for x in clean(name, 400).replace("\\", "/").split("/") if x.strip()]
        if not parts or any(x.startswith(".") for x in parts) or re.search(r"[\[\]|#^]", parts[-1]):
            raise FilesError("notename", "a note cannot have this name")
        stem = posixpath.join(NOTES, *parts)
        stem = stem[:-3] if stem.lower().endswith(".md") else stem
        there = {p.casefold() for p, _, _ in self._paths() if p != but}
        n, path = 1, stem + ".md"
        while path.casefold() in there or self.v.exists(path):
            n += 1
            path = "%s (%d).md" % (stem, n)
        return path

    def new_note(self, name) -> dict:
        with self.lock:
            p = self._free(name)
            self.save_note(p, "")
            return {"path": p}

    def rename_note(self, path, name) -> dict:
        """... and the links to it in the other notes"""
        with self.lock:
            p = self._note(path)
            if not self.v.isfile(p):
                raise FilesError("notfound", "it is not there any more")
            if posixpath.relpath(p, NOTES)[:-3] == clean(name, 400).strip().strip("/"):
                return {"path": p, "links": 0}
            new = self._free(name, p)
            was, now = posixpath.basename(p)[:-3], posixpath.basename(new)[:-3]
            link, links = re.compile(r"\[\[" + re.escape(was) + r"(?=[\]|#^])", re.I), 0
            with self.v.transaction():
                self.v.mkdir(posixpath.dirname(new), parents=True, exist_ok=True)
                self.v.rename(p, new)
                if was != now:
                    for q, size, _ in self._paths():
                        text = self._text(q) if size <= MAX_NOTE else ""
                        text, n = link.subn(lambda m: "[[" + now, text)
                        if n:
                            links += n
                            self.v.write_file(q, text.encode("utf-8"), mode=0o600)
            return {"path": new, "links": links}

    def delete_note(self, path) -> None:
        with self.lock:
            self.v.unlink(self._note(path))
