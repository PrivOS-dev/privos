"""privos-flatpak: set up and look at Flatpak on PrivOS (the installing itself is `flatpak --user ...` or the Apps window)."""
import argparse
import json
import os
import sys
import tempfile
import time

from . import core
from .core import Error


def _say(*lines):
    for line in lines:
        print(line)


def cmd_status(a):
    s = core.status()
    if a.json:
        print(json.dumps(s, indent=2, sort_keys=True))
        return 1 if s["problems"] and a.check else 0
    _say("Flatpak:        %s" % (s["flatpak"] or "missing"),
         "bubblewrap:     %s" % (s["bwrap"] or "missing"),
         "user namespaces: %s (limit %s)" % ("work" if s["userns"]["usable"] else "DO NOT WORK", s["userns"]["max"]),
         "installation:   %s%s" % (s["installation"], "  (Private session: gone at log-out)" if s["guest"] else ""),
         "desktop role:   %s" % (s["role"] or "unknown"),
         "installed:      %d apps, %d runtimes" % (s["installed"]["apps"], s["installed"]["runtimes"]))
    if not s["remotes"]:
        _say("remotes:        none yet: run `privos-flatpak setup` to add Flathub")
    for r in s["remotes"]:
        _say("remote %s: %s%s" % (r["name"], r["url"], "  [%s]" % r["options"] if r["options"] else ""))
        for k in r["keys"]:
            _say("    key %s (%s) valid until %s" % (k["fingerprint"], k["uid"], core.fmt_date(k["valid_until"])))
    for p in s["problems"]:
        _say("PROBLEM: " + p)
    return 1 if s["problems"] and a.check else 0


def cmd_setup(a):
    _say(*core.setup())
    return 0


def cmd_add_remote(a):
    fprs = [f.replace(" ", "").upper() for f in a.fingerprint]
    repo, keys = core.add_remote(a.name, a.file, fprs, a.title)
    _say("Remote %s added (%s)" % (a.name, repo["url"]))
    for k in keys:
        _say("    key %s (%s) valid until %s" % (k["fingerprint"], k["uid"], core.fmt_date(k["valid_until"])))
    _say("Apps from it are checked against this key. They are still somebody else's software: look at what an app may do "
         "(flatpak info --show-permissions APP) before you run it.")
    return 0


def cmd_key_info(a):
    try:
        with open(a.file, "rb") as fh:
            head = fh.read(core.MAX_REPO_FILE + 1)
    except OSError as e:
        raise Error("cannot read %s: %s" % (a.file, e)) from None
    if b"[Flatpak Repo]" in head[:4096]:
        repo = core.read_repo_file(a.file)
        _say("repository: %s (%s)" % (repo["title"] or "no title", repo["url"] or "no address"))
        if repo["key"] is None:
            raise Error("the file carries no key")
        data = repo["key"]
    else:
        data = head
    for k in core.key_info(data):
        _say("fingerprint %s" % k["fingerprint"], "    %s" % (k["uid"] or "(no name)"),
             "    created %s, valid until %s" % (core.fmt_date(k["created"]), core.fmt_date(k["valid_until"])))
    return 0


def cmd_selftest(a):
    """Build-time and test check: the shipped Flathub file and fingerprint agree, and flatpak takes them into a throw-away
    installation. No network, nothing in the real user installation."""
    fprs = core.read_fingerprints(os.path.join(core.SHARE, "flathub.fpr"))
    repo, keys = core.check_repo_file(os.path.join(core.SHARE, "flathub.flatpakrepo"), fprs)
    if len(keys) != 1:
        raise Error("expected exactly one key in the Flathub file, found %d" % len(keys))
    if keys[0]["valid_until"] is not None and keys[0]["valid_until"] < time.time():
        raise Error("the Flathub key shipped here has run out (%s)" % core.fmt_date(keys[0]["valid_until"]))
    with tempfile.TemporaryDirectory(prefix="privos-flatpak-selftest-") as tmp:
        old = {k: os.environ.get(k) for k in ("FLATPAK_USER_DIR", "FLATPAK_SYSTEM_DIR", "FLATPAK_CONFIG_DIR")}
        os.environ["FLATPAK_USER_DIR"] = os.path.join(tmp, "user")
        os.environ["FLATPAK_SYSTEM_DIR"] = os.path.join(tmp, "system")
        os.environ["FLATPAK_CONFIG_DIR"] = os.path.join(tmp, "config")
        try:
            for d in ("user", "system", "config"):
                os.mkdir(os.path.join(tmp, d))
            core.setup()
            names = [r["name"] for r in core.remotes()]
            if names != [core.FLATHUB]:
                raise Error("expected the remote flathub only, found %s" % names)
            if core.setup() != ["Flathub is set up already (%s)" % repo["url"]]:
                raise Error("setup is not idempotent")
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
    for prog in (core.FLATPAK, core.BWRAP, "/usr/bin/xdg-dbus-proxy"):
        if core.program_version([prog, "--version"]) is None:
            raise Error("%s does not start" % prog)
    _say("selftest: ok (%s, Flathub key %s valid until %s)" % (core.program_version([core.FLATPAK, "--version"]),
                                                              keys[0]["fingerprint"], core.fmt_date(keys[0]["valid_until"])))
    return 0


def cmd_backend(a):
    from . import backend
    return backend.main()


def cmd_auto(a):
    from . import auto
    return auto.main(a.now)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="privos-flatpak", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("status", help="what works, which remotes and keys, what is installed")
    p.add_argument("--json", action="store_true", help="machine-readable")
    p.add_argument("--check", action="store_true", help="exit 1 when there is a problem")
    p.set_defaults(fn=cmd_status)
    p = sub.add_parser("setup", help="add Flathub to your user installation (no network needed)")
    p.set_defaults(fn=cmd_setup)
    p = sub.add_parser("add-remote", help="add another repository: only with the fingerprint of its signing key")
    p.add_argument("name")
    p.add_argument("file", help="a .flatpakrepo file you downloaded")
    p.add_argument("--fingerprint", action="append", required=True, metavar="FPR",
                   help="40-digit fingerprint of the signing key, from the repository's own site; give it once per key in the file")
    p.add_argument("--title")
    p.set_defaults(fn=cmd_add_remote)
    p = sub.add_parser("key-info", help="show the fingerprint and end date of the key in a .flatpakrepo or key file")
    p.add_argument("file")
    p.set_defaults(fn=cmd_key_info)
    p = sub.add_parser("selftest", help="check what PrivOS ships (used by the build and the tests)")
    p.set_defaults(fn=cmd_selftest)
    p = sub.add_parser("backend", help="the helper of the PrivOS Apps window (JSON lines on stdin and stdout; not for people)")
    p.set_defaults(fn=cmd_backend)
    p = sub.add_parser("auto", help="install what is new for your apps, once a day (the desktop starts this by itself; Settings > Updates switches it off)")
    p.add_argument("--now", action="store_true", help="now, also when it is not time or switched off")
    p.set_defaults(fn=cmd_auto)
    a = ap.parse_args(argv)
    try:
        return a.fn(a)
    except Error as e:
        print("privos-flatpak: %s" % e, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
