"""Where things are: the vault folder, the standard folders of the home folder, the private temporary folder."""
from __future__ import annotations

import json
import os
import re
import stat

MIN_PASSWORD = 8


def home() -> str:
    return os.environ.get("HOME") or os.path.expanduser("~")


def _xdg(var: str, fallback: str) -> str:
    v = os.environ.get(var, "")
    return v if v.startswith("/") else os.path.join(home(), fallback)


def config_file() -> str:
    # the same file and default as the desktop version of PrivOS Files: a vault made by one opens in the other
    return os.path.join(_xdg("XDG_CONFIG_HOME", ".config"), "privos-files", "files.json")


def vault_path() -> str:
    env = os.environ.get("PRIVOS_FILES_VAULT", "")
    if env.startswith("/"):
        return env
    try:
        with open(config_file(), encoding="utf-8") as f:
            v = json.load(f).get("vault", "")
        if isinstance(v, str) and v.startswith("/"):
            return v
    except (OSError, ValueError, AttributeError):
        pass
    return os.path.join(_xdg("XDG_DATA_HOME", ".local/share"), "privos-files", "vault")


_DEFAULT_DIRS = (("desktop", "Desktop"), ("documents", "Documents"), ("downloads", "Downloads"), ("music", "Music"),
                 ("pictures", "Pictures"), ("videos", "Videos"))
_XDG_NAMES = {"XDG_DESKTOP_DIR": "desktop", "XDG_DOCUMENTS_DIR": "documents", "XDG_DOWNLOAD_DIR": "downloads",
              "XDG_MUSIC_DIR": "music", "XDG_PICTURES_DIR": "pictures", "XDG_VIDEOS_DIR": "videos"}


def standard_dirs() -> list[tuple[str, str]]:
    """(id, path) of the standard folders that exist: Desktop, Documents, Downloads, Music, Pictures, Videos"""
    h = home()
    found = {k: os.path.join(h, d) for k, d in _DEFAULT_DIRS}
    try:
        with open(os.path.join(_xdg("XDG_CONFIG_HOME", ".config"), "user-dirs.dirs"), encoding="utf-8") as f:
            for line in f:
                m = re.match(r'\s*(XDG_[A-Z]+_DIR)="([^"]*)"', line)
                if m and m.group(1) in _XDG_NAMES:
                    p = m.group(2).replace("$HOME", h)
                    if p.startswith("/") and os.path.normpath(p) != h:
                        found[_XDG_NAMES[m.group(1)]] = os.path.normpath(p)
    except OSError:
        pass
    return [(k, p) for k, _ in _DEFAULT_DIRS for p in [found[k]] if os.path.isdir(p)]


def runtime_dir() -> str | None:
    """a private folder in memory (tmpfs) for what has to be shown or opened in plain form; None if there is no safe place"""
    base = os.environ.get("XDG_RUNTIME_DIR", "")
    cands = [base] if base.startswith("/") else []
    cands.append("/dev/shm")
    for c in cands:
        try:
            st = os.stat(c)
        except OSError:
            continue
        if not stat.S_ISDIR(st.st_mode):
            continue
        if c != "/dev/shm" and (st.st_uid != os.getuid() or st.st_mode & 0o077):
            continue
        d = os.path.join(c, "privos-files" if c != "/dev/shm" else "privos-files-%d" % os.getuid())
        try:
            os.makedirs(d, mode=0o700, exist_ok=True)
            st = os.lstat(d)
            if st.st_uid == os.getuid() and not st.st_mode & 0o077 and stat.S_ISDIR(st.st_mode):
                return d
        except OSError:
            continue
    return None
