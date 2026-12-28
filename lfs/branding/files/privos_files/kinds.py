"""Which files an app wants to see, when it asks for one (the filters of the file chooser portal): [[0, "*.png"], [1, "image/*"]]. The kind of a file is told by
its name here, from the list of the system (shared-mime-info): to look into every file of a folder would take too long, and a file is better shown than not.
"""
from __future__ import annotations

import fnmatch
import os

MIME = "/usr/share/mime"


def _lines(name):
    try:
        with open(os.path.join(MIME, name), encoding="utf-8", errors="replace") as f:
            return [l.rstrip("\n") for l in f if l.strip() and not l.startswith("#")]
    except OSError:
        return []


def patterns_of(kinds) -> list:
    """names of kinds ("image/png", "image/*") -> the patterns of names that belong to them and to what is a sort of them (source code is text)"""
    rows = [l.split(":", 3) for l in _lines("globs2")]                       # weight:kind:pattern[:flags]
    rows = [r for r in rows if len(r) > 2]
    known = {r[1] for r in rows}
    also = dict([l.split(" ", 1) for l in _lines("aliases") if " " in l], **{"image/jpg": "image/jpeg"})       # an old (or wrong) name -> the name
    want = set()
    for k in kinds:
        k = also.get(k, k).lower()
        want |= {n for n in known if fnmatch.fnmatchcase(n, k)} | {k}
        if k == "text/plain":
            want |= {n for n in known if n.startswith("text/")}
    sorts = [l.split(" ", 1) for l in _lines("subclasses") if " " in l]       # a kind, what it is a sort of
    more = True
    while more:
        new = {a for a, b in sorts if b in want} - want
        want |= new
        more = bool(new)
    return [r[2] for r in rows if r[1] in want]


class Wanted:
    """rules -> does a name fit?"""

    def __init__(self, rules):
        rules = [r for r in rules if isinstance(r, (list, tuple)) and len(r) == 2 and isinstance(r[1], str)]
        kinds = [r[1] for r in rules if r[0] == 1]
        pats = [r[1] for r in rules if r[0] == 0]
        self.all = any(k in ("*/*", "*", "application/octet-stream") for k in kinds)
        self.ends, self.other = set(), []
        for p in pats + (patterns_of(kinds) if kinds and not self.all else []):
            p = p.lower()
            if p in ("*", "*.*"):
                self.all = True
            elif p.startswith("*.") and not set(p[2:]) & set("*?["):
                self.ends.add(p[1:])
            else:
                self.other.append(p)

    def fits(self, name: str) -> bool:
        if self.all:
            return True
        n = name.lower()
        i = n.find(".")
        while i >= 0:
            if n[i:] in self.ends:
                return True
            i = n.find(".", i + 1)
        return any(fnmatch.fnmatchcase(n, p) for p in self.other)
