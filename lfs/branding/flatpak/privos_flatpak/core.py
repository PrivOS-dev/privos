"""Flatpak on PrivOS: the part that talks to flatpak and to key files.

Everything runs with the rights of the desktop user and only in the *user* installation (~/.local/share/flatpak): the system
helper of Flatpak (it needs polkit) is not built, so a normal user has no system installation to manage.
Standard library only, so it runs under `python3 -I`.
"""
import base64
import configparser
import os
import pwd
import re
import subprocess
import tempfile
import time

SHARE = "/usr/share/privos/flatpak"
# the two programs can be replaced by a test double (tools/flatpaktest.py, the host tests of the Apps window): never by anything the
# sandbox or a web page can reach, because this runs as the user in the user's own session
FLATPAK = os.environ.get("PRIVOS_FLATPAK_BIN", "/usr/bin/flatpak")
BWRAP = os.environ.get("PRIVOS_BWRAP_BIN", "/usr/bin/bwrap")
GPG = "/usr/bin/gpg"
FLATHUB = "flathub"
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
FPR_RE = re.compile(r"^[0-9A-F]{40}$")
MAX_REPO_FILE = 1 << 20


class Error(Exception):
    """Something the user can understand and act on; the command line prints it without a traceback."""


def _first_line(text):
    for line in (text or "").splitlines():
        line = line.strip()
        if line:
            return line
    return ""


def flatpak(*args, timeout=120, check=True):
    """Run flatpak (callers put --user themselves) and return the finished process (text mode); Error when it fails."""
    try:
        p = subprocess.run([FLATPAK, *args], capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        raise Error("flatpak is not installed (%s)" % FLATPAK) from None
    except subprocess.TimeoutExpired:
        raise Error("flatpak did not answer within %d seconds" % timeout) from None
    if check and p.returncode != 0:
        raise Error(_first_line(p.stderr) or "flatpak failed (exit %d)" % p.returncode)
    return p


def program_version(argv):
    """First line of `PROGRAM --version`, or None when it is missing or fails."""
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return _first_line(p.stdout) or None if p.returncode == 0 else None


# ---------------------------------------------------------------- keys

def key_info(data):
    """The OpenPGP primary keys in a key block (bytes) as a list of dicts:
    fingerprint (40 upper-case hex), uid, created (epoch), expires (epoch or None) and valid_until: the earliest expiry of the
    primary key and its subkeys (None = never), because a key whose signing subkey ran out can no longer verify anything.
    Read with gpg in a private empty home, so nothing is written to the user's own keyring."""
    with tempfile.TemporaryDirectory(prefix="privos-gpg-") as home:
        os.chmod(home, 0o700)
        try:
            p = subprocess.run([GPG, "--homedir", home, "--batch", "--no-tty", "--quiet", "--show-keys", "--with-colons"],
                               input=data, capture_output=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            raise Error("gpg is not available") from None
    if p.returncode != 0 or not p.stdout:
        raise Error("this is not a readable OpenPGP key")
    keys, cur, in_sub = [], None, False
    for line in p.stdout.decode("utf-8", "replace").splitlines():
        f = line.split(":")
        t = f[0]
        if t == "pub":
            cur = {"fingerprint": "", "uid": "", "created": int(f[5] or 0), "expires": int(f[6]) if f[6] else None,
                   "bits": int(f[2] or 0), "_ends": [int(f[6])] if f[6] else []}
            keys.append(cur)
            in_sub = False
        elif t == "sub" and cur is not None:
            in_sub = True
            if f[6]:
                cur["_ends"].append(int(f[6]))
        elif t == "fpr" and cur is not None and not in_sub and not cur["fingerprint"]:
            cur["fingerprint"] = f[9].upper()
        elif t == "uid" and cur is not None and not cur["uid"]:
            cur["uid"] = f[9]
    for k in keys:
        k["valid_until"] = min(k.pop("_ends")) if k["_ends"] else None
        if not FPR_RE.match(k["fingerprint"]):
            raise Error("gpg did not report a usable fingerprint")
    return keys


def read_repo_file(path):
    """A .flatpakrepo file: {"title", "url", "key" (bytes or None), "gpg_verify" (bool), ...}."""
    try:
        if os.path.getsize(path) > MAX_REPO_FILE:
            raise Error("%s is too big for a repository file" % path)
        cp = configparser.RawConfigParser(strict=False, interpolation=None)
        cp.optionxform = str
        with open(path, encoding="utf-8") as fh:
            cp.read_file(fh)
    except (OSError, UnicodeDecodeError, configparser.Error) as e:
        raise Error("cannot read %s: %s" % (path, e)) from None
    if not cp.has_section("Flatpak Repo"):
        raise Error("%s is not a .flatpakrepo file" % path)
    d = dict(cp.items("Flatpak Repo"))
    key = d.get("GPGKey", "")
    try:
        raw = base64.b64decode("".join(key.split()), validate=True) if key.strip() else None
    except ValueError:
        raise Error("the GPGKey in %s is not valid base64" % path) from None
    return {"title": d.get("Title", ""), "url": d.get("Url", ""), "key": raw,
            "gpg_verify": d.get("GPGVerify", "true").strip().lower() != "false", "raw": d}


def read_fingerprints(path):
    """The fingerprints listed in a .fpr file (one 40-hex fingerprint per line, # starts a comment)."""
    out = []
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.split("#", 1)[0].strip().replace(" ", "").upper()
                if line:
                    if not FPR_RE.match(line):
                        raise Error("%s: %r is not a 40-digit fingerprint" % (path, line))
                    out.append(line)
    except OSError as e:
        raise Error("cannot read %s: %s" % (path, e)) from None
    if not out:
        raise Error("%s lists no fingerprint" % path)
    return out


def check_repo_file(path, fingerprints):
    """The repository file must carry a key, ask for signature checking, and every key in it must be one of `fingerprints`.
    Returns (repo, keys); Error otherwise. Flatpak trusts EVERY key in the file for that remote, hence 'every'."""
    repo = read_repo_file(path)
    if not repo["url"].startswith("https://"):
        raise Error("the repository address must start with https:// (it is %r)" % repo["url"])
    if repo["key"] is None or not repo["gpg_verify"]:
        raise Error("this repository does not ask for signature checking: PrivOS only adds repositories that do")
    keys = key_info(repo["key"])
    wanted = set(fingerprints)
    for k in keys:
        if k["fingerprint"] not in wanted:
            raise Error("the key in %s has the fingerprint %s, which is not one you allowed" % (path, k["fingerprint"]))
    return repo, keys


# ---------------------------------------------------------------- the user installation

def is_guest():
    try:
        return pwd.getpwuid(os.getuid()).pw_name == "guest"
    except KeyError:
        return False


def installation_dir():
    d = os.environ.get("FLATPAK_USER_DIR")
    if d:
        return d
    return os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "flatpak")


def remotes():
    """The remotes of the user installation: [{"name", "url", "options", "title"}]."""
    p = flatpak("remotes", "--user", "--columns=name,url,options,title")
    out = []
    for line in p.stdout.splitlines():
        f = line.split("\t")
        if len(f) >= 2 and f[0]:
            out.append({"name": f[0], "url": f[1], "options": f[2] if len(f) > 2 else "", "title": f[3] if len(f) > 3 else ""})
    return out


def remote_keys(name):
    """The keys flatpak trusts for this remote (read from its keyring file), [] if there is none."""
    path = os.path.join(installation_dir(), "repo", name + ".trustedkeys.gpg")
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError:
        return []
    return key_info(data) if data else []


def add_remote(name, repo_file, fingerprints, title=None):
    """Add a remote from a .flatpakrepo file, after the check above. The name must be new: nothing is replaced."""
    if not NAME_RE.match(name):
        raise Error("%r is not a good remote name (letters, digits, . _ -)" % name)
    if any(r["name"] == name for r in remotes()):
        raise Error("a remote called %s exists already: remove it first (flatpak remote-delete --user %s)" % (name, name))
    repo, keys = check_repo_file(repo_file, fingerprints)
    args = ["remote-add", "--user"]
    if title:
        args.append("--title=" + title)
    flatpak(*args, name, repo_file)
    have = {k["fingerprint"] for k in remote_keys(name)}
    if not have or not have <= set(fingerprints):
        flatpak("remote-delete", "--user", "--force", name, check=False)
        raise Error("flatpak stored a different key than the one in the file: the remote was taken out again")
    return repo, keys


def setup():
    """Add Flathub to the user installation (once). No network: the repository file and its key ship with PrivOS.
    Returns a list of lines saying what was done."""
    if is_guest():
        raise Error("This is the Private session: its home folder lives in RAM and is gone at log-out, so apps are not installed here")
    fprs = read_fingerprints(os.path.join(SHARE, "flathub.fpr"))
    repo_file = os.path.join(SHARE, "flathub.flatpakrepo")
    for r in remotes():
        if r["name"] == FLATHUB:
            have = {k["fingerprint"] for k in remote_keys(FLATHUB)}
            if have and have <= set(fprs) and "disabled" not in r["options"]:
                return ["Flathub is set up already (%s)" % r["url"]]
            raise Error("a remote called flathub exists but not with the key PrivOS ships: look at it with `privos-flatpak status`; "
                        "to start again: flatpak remote-delete --user --force flathub")
    repo, keys = add_remote(FLATHUB, repo_file, fprs)
    return ["Flathub added to your user installation (%s)" % repo["url"],
            "signature key %s, valid until %s" % (keys[0]["fingerprint"], fmt_date(keys[0]["valid_until"]))]


def fmt_date(ts):
    return "no end date" if ts is None else time.strftime("%Y-%m-%d", time.gmtime(ts))


def userns_usable():
    """Can this user make a user namespace? (what bubblewrap needs first)"""
    try:
        p = subprocess.run(["/usr/bin/unshare", "--user", "--map-root-user", "/usr/bin/true"], capture_output=True, timeout=20,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return p.returncode == 0


def _read(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError:
        return ""


def status():
    """Facts about Flatpak on this system as a dict (the command line prints it, the Apps window reads the JSON)."""
    problems = []
    d = {"flatpak": program_version([FLATPAK, "--version"]), "bwrap": program_version([BWRAP, "--version"]),
         "installation": installation_dir(), "guest": is_guest(), "role": _read("/run/privos/role") or None}
    if d["flatpak"] is None:
        problems.append("flatpak is missing or does not start")
    if d["bwrap"] is None:
        problems.append("bubblewrap (the sandbox) is missing or does not start")
    mx = _read("/proc/sys/user/max_user_namespaces")
    d["userns"] = {"max": int(mx) if mx.isdigit() else None, "usable": userns_usable()}
    if not d["userns"]["usable"]:
        problems.append("user namespaces do not work for you (sysctl user.max_user_namespaces=0?): apps cannot start")
    d["remotes"] = []
    d["installed"] = {"apps": 0, "runtimes": 0}
    if d["flatpak"]:
        try:
            for r in remotes():
                keys = remote_keys(r["name"])
                r["keys"] = [{"fingerprint": k["fingerprint"], "uid": k["uid"], "valid_until": k["valid_until"]} for k in keys]
                d["remotes"].append(r)
                soon = [k for k in keys if k["valid_until"] is not None and k["valid_until"] < time.time() + 90 * 86400]
                if soon:
                    problems.append("the signing key of %s runs out on %s: new apps and updates from it will stop working until "
                                    "PrivOS ships the new key" % (r["name"], fmt_date(min(k["valid_until"] for k in soon))))
            for kind in ("app", "runtime"):
                p = flatpak("list", "--user", "--" + kind, "--columns=application", check=False)
                d["installed"][kind + "s"] = len([x for x in p.stdout.splitlines() if x.strip()]) if p.returncode == 0 else 0
        except Error as e:
            problems.append(str(e))
    d["problems"] = problems
    return d
