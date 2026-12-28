"""privos-files: the command of the Files window.

    privos-files [PATH]        show the Files window (in the shell), at PATH if one is given
    privos-files backend       the helper of the window: JSON lines on stdin and stdout (see backend.py); not for people
    privos-files selftest      a quick check that the helper and the encryption library work on this computer (no vault of yours is touched)
"""
from __future__ import annotations

import os
import sys

USAGE = __doc__


def _selftest() -> int:
    import shutil
    import tempfile
    from . import config
    try:
        import pvault
        from pvault import KdfParams
    except ImportError as e:
        print("privos-files: the encryption library is missing: %s" % e, file=sys.stderr)
        return 1
    tmp = tempfile.mkdtemp(prefix="privos-files-selftest-")
    try:
        path = os.path.join(tmp, "vault")
        kdf = KdfParams(*pvault.MIN_KDF) if isinstance(pvault.MIN_KDF, tuple) else pvault.MIN_KDF
        with pvault.Vault.create(path, "selftest only password", kdf=kdf, weak_kdf=True, state_dir=os.path.join(tmp, "state")) as v:
            v.mkdir("/a")
            v.write_file("/a/x.txt", b"hello")
        with pvault.Vault.open(path, "selftest only password", state_dir=os.path.join(tmp, "state")) as v:
            assert v.read_file("/a/x.txt") == b"hello"
        try:
            pvault.Vault.open(path, "wrong password", state_dir=os.path.join(tmp, "state"))
        except pvault.WrongPasswordError:
            pass
        else:
            raise AssertionError("a wrong password was accepted")
        if config.runtime_dir() is None:
            print("privos-files: warning: no private place in memory, so a vault file cannot be previewed or opened", file=sys.stderr)
    except Exception as e:                                        # noqa: BLE001
        print("privos-files: selftest failed: %s: %s" % (type(e).__name__, e), file=sys.stderr)
        return 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("privos-files: ok (encryption library %s, python %d.%d)" % (getattr(pvault, "__version__", "?"), *sys.version_info[:2]))
    return 0


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] in (["-h"], ["--help"], ["help"]):
        print(USAGE.strip())
        return 0
    if args[:1] == ["backend"]:
        from .backend import serve
        return serve()
    if args[:1] == ["selftest"]:
        return _selftest()
    if len(args) > 1:
        print(USAGE.strip(), file=sys.stderr)
        return 2
    cmd = ["privos-shell", "files"] + ([os.path.abspath(args[0])] if args else [])
    try:
        os.execvp(cmd[0], cmd)
    except OSError:
        print("privos-files: the PrivOS shell is not running (privos-shell not found)", file=sys.stderr)
        return 1
    return 0
