"""The app catalog of a remote.

After `flatpak update --appstream` Flatpak keeps the repository's AppStream data in
<installation>/appstream/<remote>/<arch>/active/: appstream.xml.gz (the components) and icons/<w>x<h>/<name>.
This module reads it with the standard library only and keeps a small search index; it never uses the network.
"""
import gzip
import json
import os
import platform
import re
import time
import xml.etree.ElementTree as ET

from . import core

XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"
KINDS = ("desktop-application", "console-application")
ID_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,200}$")
CACHE_VERSION = 3


def arch():
    return {"x86_64": "x86_64", "aarch64": "aarch64", "i686": "i386"}.get(platform.machine(), platform.machine())


def catalog_dir(remote, install=None):
    return os.path.join(install or core.installation_dir(), "appstream", remote, arch(), "active")


def _lang_ok(tag_lang, lang):
    return tag_lang is not None and tag_lang.split("_")[0] == lang.split("_")[0]


def _pick(el, tag, lang):
    """Text of the child `tag` in `lang` when the catalog has it (de_DE and de count the same), else the plain one."""
    plain = ""
    for c in el.findall(tag):
        text = " ".join("".join(c.itertext()).split())
        if not text:
            continue
        l = c.get(XML_LANG)
        if l is None:
            plain = plain or text
        elif _lang_ok(l, lang):
            return text
    return plain


def _groups(children, lang):
    """AppStream writes a translation as a sibling with xml:lang after the plain element: pick one text per group."""
    groups = []
    for c in children:
        if c.get(XML_LANG) is None or not groups:
            groups.append({"plain": c, "tr": None})
        elif _lang_ok(c.get(XML_LANG), lang) and groups[-1]["tr"] is None:
            groups[-1]["tr"] = c
    return [g["tr"] if g["tr"] is not None else g["plain"] for g in groups]


def flatten(desc, lang, limit=1600):
    """The <description> as plain text: paragraphs separated by a blank line, list items with a bullet."""
    if desc is None:
        return ""
    paras = []
    for c in _groups([c for c in desc if c.tag in ("p", "ul", "ol")], lang):
        if c.tag == "p":
            paras.append(" ".join("".join(c.itertext()).split()))
        else:
            items = ["• " + " ".join("".join(li.itertext()).split()) for li in _groups(list(c.findall("li")), lang)]
            paras.append("\n".join(items))
    text = "\n\n".join(p for p in paras if p)
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


def _component(el, lang, icons):
    kind = el.get("type", "")
    if kind not in KINDS:
        return None
    cid = (el.findtext("id") or "").strip()
    if cid.endswith(".desktop"):
        cid = cid[:-8]
    if not ID_RE.match(cid):
        return None
    ref, runtime = "", ""
    for b in el.findall("bundle"):
        if b.get("type") == "flatpak" and (b.text or "").strip().startswith("app/"):
            ref, runtime = b.text.strip(), b.get("runtime") or ""
    if not ref:
        ref = "app/%s/%s/stable" % (cid, arch())
    name = _pick(el, "name", lang) or cid
    dev = _pick(el, "developer_name", lang)
    if not dev and el.find("developer") is not None:
        dev = _pick(el.find("developer"), "name", lang)
    keywords = []
    for k in el.findall("keywords/keyword"):
        l = k.get(XML_LANG)
        if k.text and (l is None or _lang_ok(l, lang)):
            keywords.append(k.text.strip())
    home = ""
    for u in el.findall("url"):
        if u.get("type") == "homepage" and u.text:
            home = u.text.strip()
            break
    releases = []
    for r in el.findall("releases/release"):
        try:
            ts = int(r.get("timestamp") or 0)
        except ValueError:
            ts = 0
        if not ts and r.get("date"):
            try:
                ts = int(time.mktime(time.strptime(r.get("date")[:10], "%Y-%m-%d")))
            except ValueError:
                ts = 0
        releases.append((ts, r.get("version") or ""))
    releases.sort(reverse=True)
    custom = {v.get("key"): (v.text or "").strip() for v in el.findall("custom/value") if v.get("key")}
    icon = {}
    for ic in el.findall("icon"):
        if ic.get("type") == "cached" and ic.text:
            size = "%sx%s" % (ic.get("width") or "64", ic.get("height") or ic.get("width") or "64")
            path = os.path.join(icons, size, ic.text.strip())
            if os.path.isfile(path):
                icon[size] = path
    verified = custom.get("flathub::verification::verified")
    return {
        "id": cid, "ref": ref, "runtime": runtime, "kind": kind, "name": name, "summary": _pick(el, "summary", lang),
        "description": flatten(el.find("description"), lang), "developer": dev, "homepage": home,
        "license": (el.findtext("project_license") or "").strip(),
        "categories": [c.text.strip() for c in el.findall("categories/category") if c.text],
        "keywords": keywords, "version": releases[0][1] if releases else "", "date": releases[0][0] if releases else 0,
        "verified": None if verified is None else verified == "true",
        "verified_by": custom.get("flathub::verification::website") or custom.get("flathub::verification::login_name") or "",
        "icon": icon.get("64x64") or next(iter(icon.values()), ""), "icon_big": icon.get("128x128") or icon.get("64x64") or "",
    }


def parse(path, lang="en"):
    """All installable apps of one appstream.xml.gz, as a list of dicts (see _component)."""
    icons = os.path.join(os.path.dirname(path), "icons")
    apps = []
    try:
        with gzip.open(path, "rb") as fh:
            for _ev, el in ET.iterparse(fh, events=("end",)):
                if el.tag != "component":
                    continue
                try:
                    a = _component(el, lang, icons)
                except (AttributeError, ValueError):
                    a = None
                el.clear()
                if a:
                    apps.append(a)
    except (OSError, EOFError, ET.ParseError, gzip.BadGzipFile) as e:
        raise core.Error("the app catalog cannot be read: %s" % e) from None
    return apps


def _cache_path(remote, lang):
    base = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
    return os.path.join(base, "privos-apps", "catalog-%s-%s.json" % (remote, lang.split("_")[0]))


def load(remote, lang="en", install=None):
    """The apps of a remote's catalog (cached as JSON next to the user's other caches, keyed by the catalog file's time and size).
    [] when there is no catalog yet: `flatpak update --appstream --user REMOTE` fetches it."""
    path = os.path.join(catalog_dir(remote, install), "appstream.xml.gz")
    try:
        st = os.stat(path)
    except OSError:
        return []
    key = [CACHE_VERSION, st.st_mtime_ns, st.st_size, os.path.realpath(path)]
    cache = _cache_path(remote, lang)
    try:
        with open(cache, encoding="utf-8") as fh:
            data = json.load(fh)
        if data.get("key") == key:
            return data["apps"]
    except (OSError, ValueError, KeyError):
        pass
    apps = parse(path, lang)
    for a in apps:
        a["remote"] = remote
    try:
        os.makedirs(os.path.dirname(cache), mode=0o700, exist_ok=True)
        tmp = cache + ".%d.tmp" % os.getpid()
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"key": key, "apps": apps}, fh)
        os.replace(tmp, cache)
    except OSError:
        pass
    return apps


LIGHT = ("id", "ref", "name", "summary", "developer", "icon", "categories", "verified", "remote", "version")


def light(a):
    return {k: a.get(k) for k in LIGHT}


def search(apps, query="", category=None, limit=80):
    """Apps matching every word of `query` (name, id, keywords, summary, developer), best first; with no query: by name."""
    words = query.casefold().split()
    hits = []
    for a in apps:
        if category and category not in a["categories"]:
            continue
        name = a["name"].casefold()
        score = 1
        for w in words:
            if w == name:
                score += 100
            elif name.startswith(w):
                score += 60
            elif w in name:
                score += 40
            elif w in a["id"].casefold():
                score += 25
            elif any(w in k.casefold() for k in a["keywords"]):
                score += 20
            elif w in a["summary"].casefold():
                score += 10
            elif w in a["developer"].casefold():
                score += 5
            else:
                score = 0
                break
        if score:
            hits.append((-score, name, a))
    hits.sort(key=lambda h: (h[0], h[1]))
    return [light(h[2]) for h in hits[:limit]]


def categories(apps):
    """[(freedesktop category, number of apps)], biggest first (the window translates the names)."""
    count = {}
    for a in apps:
        for c in set(a["categories"]):
            count[c] = count.get(c, 0) + 1
    return sorted(count.items(), key=lambda kv: (-kv[1], kv[0]))


def find(apps, app_id):
    for a in apps:
        if a["id"] == app_id:
            return a
    return None
