"""Command line for pvault vaults.  python3 -m pvault --help

Passwords are never taken from the command line or the environment (both leak into process lists and logs): they are asked for on
the terminal, or read as one line from a file descriptor (--password-fd), which is what scripts and the tests use.

Exit codes: 0 ok, 1 error, 2 wrong usage, 3 wrong password or recovery key, 4 damaged or tampered vault, 5 vault in use.
"""
import argparse
import errno
import faulthandler
import getpass
import logging
import os
import signal
import stat
import sys
import threading
import time

from . import FORMAT_VERSION, __version__, crypto
from . import format as fmt
from . import keys as K
from . import transfer
from .errors import (CryptoUnavailable, FormatError, IntegrityError, PVaultError, VaultBusyError, VaultOSError,
                     WrongPasswordError)
from .fsck import fsck
from .vault import Vault, read_header_info

EXIT_OK, EXIT_ERROR, EXIT_USAGE, EXIT_PASSWORD, EXIT_DAMAGED, EXIT_BUSY = 0, 1, 2, 3, 4, 5


class UsageError(Exception):
    pass


_fd_files = {}


def _read_fd_line(fd):
    f = _fd_files.get(fd)
    if f is None:
        f = _fd_files[fd] = os.fdopen(fd, "rb", closefd=False)
    line = f.readline()
    if not line:
        raise UsageError("nothing to read from file descriptor %d" % fd)
    return line.rstrip(b"\r\n").decode("utf-8")


def _secret(args, prompt, fd_attr="password_fd", confirm=False):
    fd = getattr(args, fd_attr, None)
    if fd is not None:
        return _read_fd_line(fd)
    if not sys.stdin.isatty() and not os.path.exists("/dev/tty"):
        raise UsageError("no terminal to ask for the password: use --password-fd")
    while True:
        first = getpass.getpass(prompt)
        if not confirm:
            return first
        if first == getpass.getpass("Repeat: "):
            return first
        print("The two entries differ, try again.", file=sys.stderr)


def _state_dir(args):
    if args.no_state:
        return None
    if args.state_dir:
        return args.state_dir
    base = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    return os.path.join(base, "pvault")


def _open(args, readonly=False):
    if args.recovery_key:
        key = _secret(args, "Recovery key: ")
        v = Vault.open(args.vault, recovery_key=key, readonly=readonly, state_dir=_state_dir(args))
    else:
        v = Vault.open(args.vault, _secret(args, "Password: "), readonly=readonly, state_dir=_state_dir(args))
    for w in v.warnings:
        print("warning: " + w, file=sys.stderr)
    return v


def _mtime(ns):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ns / 1e9))


def _fmode(e):
    return ("d" if e.is_dir else "-") + stat.filemode(e.mode | (stat.S_IFDIR if e.is_dir else stat.S_IFREG))[1:]


def _print_recovery(text):
    print("")
    print("  Recovery key (write it down, keep it apart from the password; it is shown only now):")
    print("")
    print("    " + text)
    print("")


def _kdf_from(args):
    d = K.suggest_kdf()
    m = args.memory_mib * 1024 if args.memory_mib else d.m_kib
    return K.KdfParams(m, args.passes or d.t, args.lanes or d.p)


# ---- commands ------------------------------------------------------------------------------------------------------
def cmd_create(args):
    kdf = _kdf_from(args)
    pw = _secret(args, "New password: ", confirm=True)
    if len(pw) < 12 and not args.weak:
        print("warning: this password is short; a longer one (a few random words) is much harder to guess", file=sys.stderr)
    if not pw:
        raise UsageError("the password must not be empty")
    chunk_log2 = args.chunk_kib.bit_length() + 9
    if (1 << chunk_log2) != args.chunk_kib * 1024:
        raise UsageError("--chunk-kib must be a power of two between 1 and 4096")
    v = Vault.create(args.vault, pw, kdf=kdf, weak_kdf=args.weak, chunk_log2=chunk_log2, recovery=args.recovery,
                     state_dir=_state_dir(args))
    try:
        print("created %s (format %d, Argon2id %d MiB / %d passes / %d lanes)" % (v.path, FORMAT_VERSION, kdf.m_kib // 1024, kdf.t, kdf.p))
        if v.new_recovery_key:
            _print_recovery(v.new_recovery_key)
    finally:
        v.close()


def cmd_info(args):
    for h in read_header_info(args.vault):
        parts = []
        for s in h["slots"]:
            if s["type"] == "password":
                a = s["argon2id"]
                parts.append("password (Argon2id %d KiB, %d passes, %d lanes)" % (a["memory_kib"], a["passes"], a["lanes"]))
            else:
                parts.append("recovery key")
        print("%s: format %d, header counter %d, chunk size %d bytes, vault id %s, key slots: %s"
              % (h["file"], h["version"], h["hdr_gen"], h["chunk_size"], h["vault_id"], "; ".join(parts)))
    if args.unlock:
        with _open(args, readonly=True) as v:
            st = v.stats()
            print("%d file(s), %d folder(s), %d byte(s) of content, generation %d%s"
                  % (st["files"], st["folders"], st["bytes"], st["generation"], ", has a recovery key" if st["has_recovery"] else ""))


def cmd_version(args):
    print("pvault %s, vault format version %d" % (__version__, FORMAT_VERSION))
    print("crypto: %s" % crypto.backend_name())


def cmd_ls(args):
    with _open(args, readonly=True) as v:
        def show(path):
            for de in v.scandir(path):
                if args.long:
                    print("%s %10d %s %s%s" % (_fmode(de.stat), de.stat.size, _mtime(de.stat.mtime_ns), de.name, "/" if de.stat.is_dir else ""))
                else:
                    print(de.name + ("/" if de.stat.is_dir else ""))
        if args.recursive:
            for d, dirs, files in v.walk(args.path):
                print("%s:" % d)
                show(d)
                print("")
        elif v.isfile(args.path):
            st = v.stat(args.path)
            print("%s %10d %s %s" % (_fmode(st), st.size, _mtime(st.mtime_ns), args.path) if args.long else args.path)
        else:
            show(args.path)


def cmd_cat(args):
    with _open(args, readonly=True) as v, v.open_read(args.path) as r:
        out = sys.stdout.buffer
        while True:
            b = r.read(1 << 20)
            if not b:
                break
            out.write(b)
        out.flush()


def cmd_put(args):
    with _open(args) as v:
        if args.source == "-":
            n = v.put_stream(args.path, sys.stdin.buffer)
        else:
            if os.path.isdir(args.source):
                raise UsageError("%s is a folder: use 'import'" % args.source)
            st = os.stat(args.source)
            with open(args.source, "rb") as f:
                n = v.put_stream(args.path, f, mode=st.st_mode & fmt.MAX_MODE, mtime_ns=st.st_mtime_ns)
        print("stored %d byte(s) as %s" % (n, args.path))


def cmd_get(args):
    with _open(args, readonly=True) as v, v.open_read(args.path) as r:
        dest = args.dest
        if os.path.isdir(dest):
            dest = os.path.join(dest, os.path.basename(args.path.rstrip("/")))
        fd = os.open(dest, os.O_WRONLY | os.O_CREAT | (os.O_TRUNC if args.force else os.O_EXCL), 0o600)
        try:
            with os.fdopen(fd, "wb") as out:
                while True:
                    b = r.read(1 << 20)
                    if not b:
                        break
                    out.write(b)
                out.flush()
                os.fsync(out.fileno())
        except BaseException:
            os.unlink(dest)
            raise
        print("wrote %d byte(s) to %s" % (r.size, dest))


def cmd_mkdir(args):
    with _open(args) as v:
        v.mkdir(args.path, parents=args.parents, exist_ok=args.parents)


def cmd_rm(args):
    with _open(args) as v:
        if args.recursive and v.isdir(args.path):
            v.rmtree(args.path)
        elif v.isdir(args.path):
            v.rmdir(args.path)
        else:
            v.unlink(args.path)


def cmd_mv(args):
    with _open(args) as v:
        v.rename(args.src, args.dst)


def cmd_fsck(args):
    key = _secret(args, "Recovery key: " if args.recovery_key else "Password: ")
    rep = fsck(args.vault, None if args.recovery_key else key, recovery_key=key if args.recovery_key else None,
               deep=not args.quick, repair=args.repair)
    print(rep.text())
    return EXIT_OK if rep.ok else EXIT_DAMAGED


def cmd_gc(args):
    with _open(args) as v:
        r = v.gc()
        print("removed %d unreferenced object(s) and %d temporary file(s); %d object(s) kept; %d stray file(s) left alone"
              % (r.removed_objects, r.removed_tmp, r.kept_objects, len(r.strays)))
        for s in r.strays:
            print("  stray: " + s)


def cmd_passwd(args):
    with _open(args) as v:
        new = _secret(args, "New password: ", fd_attr="new_password_fd", confirm=True)
        if not new:
            raise UsageError("the password must not be empty")
        v.change_password(new, kdf=_kdf_from(args), weak_kdf=args.weak)
        print("password changed (the data was not re-encrypted; the recovery key, if any, still works)")


def cmd_recovery(args):
    with _open(args) as v:
        if args.action == "add":
            text = v.add_recovery()
            _print_recovery(text)
        else:
            v.remove_recovery()
            print("recovery key removed")


def cmd_import(args):
    def ev(kind, path, **kw):
        if args.verbose:
            print("  " + path, file=sys.stderr)
    with _open(args) as v:
        rep = transfer.import_tree(v, args.source, args.path, verify=not args.no_verify, on_event=ev)
    print(rep.summary())
    for p, why in rep.skipped:
        print("skipped: %s (%s)" % (p, why))
    for p, why in rep.errors:
        print("ERROR: %s (%s)" % (p, why))
    return EXIT_OK if rep.complete else EXIT_ERROR


def cmd_export(args):
    with _open(args, readonly=True) as v:
        rep = transfer.export_tree(v, args.dest, args.path, verify=not args.no_verify)
    print(rep.summary())
    for p, why in rep.errors:
        print("ERROR: %s (%s)" % (p, why))
    return EXIT_OK if rep.complete else EXIT_ERROR


def cmd_backup(args):
    """Copy a consistent snapshot of the vault into a new folder: a vault of its own with the same password, checked afterwards."""
    from . import control
    try:
        control.request(args.vault, {"cmd": "status"}, timeout=5)
    except control.ControlError:
        pass
    else:                                                           # mounted: the helper holds the vault, so it makes the copy
        reply = control.request(args.vault, {"cmd": "snapshot", "dest": os.path.abspath(args.dest), "link": args.link}, timeout=None)
        if not reply.get("ok"):
            print("pvault: the backup failed: %s" % reply.get("error"), file=sys.stderr)
            return EXIT_ERROR
        print("backup of generation %d: %d object(s), %d byte(s) in %s (made by the helper that has the vault mounted)"
              % (reply["generation"], reply["objects"], reply["bytes"], args.dest))
        if args.link:
            print("note: the files are hard links to the originals. This is a restore point on the SAME disk, not a protection against losing it.")
        else:
            print("every copied object was compared byte for byte with the original; to check the backup completely, run "
                  "`pvault fsck` on it with the password")
        return EXIT_OK
    key = pw = None
    if args.recovery_key:
        key = _secret(args, "Recovery key: ")
    else:
        pw = _secret(args, "Password: ")
    with Vault.open(args.vault, pw, recovery_key=key, readonly=True, state_dir=_state_dir(args)) as v:
        for w in v.warnings:
            print("warning: " + w, file=sys.stderr)
        gen, count, size = v.snapshot_to(args.dest, link=args.link)
    print("backup of generation %d: %d object(s), %d byte(s) in %s" % (gen, count, size, args.dest))
    if args.link:
        print("note: the files are hard links to the originals. This is a restore point on the SAME disk, not a protection against losing it.")
    if not args.no_verify:
        rep = fsck(args.dest, pw, recovery_key=key, deep=True)
        if not rep.ok:
            print(rep.text())
            print("the backup does NOT check out", file=sys.stderr)
            return EXIT_DAMAGED
        print("the backup was checked: every chunk decrypts, nothing is missing")


def cmd_migrate(args):
    """Move a folder tree (the mounted old vault) into this vault, optionally some top-level entries into a plain folder."""
    from . import migrate
    try:
        plan = migrate.make_plan(migrate.scan_source(args.source), args.vault, args.open_dir, args.open or [])
    except migrate.Refused as e:
        raise UsageError(str(e))
    print(plan.text())
    if plan.blockers:
        return EXIT_USAGE
    if args.dry_run:
        print("\nDry run: nothing was changed.")
        return EXIT_OK
    key = pw = None
    if args.recovery_key:
        key = _secret(args, "Recovery key: ")
    else:
        pw = _secret(args, "Password: ")

    def opened(readonly):
        v = Vault.open(args.vault, pw, recovery_key=key, readonly=readonly, state_dir=_state_dir(args))
        for w in v.warnings:
            print("warning: " + w, file=sys.stderr)
        return v

    def ev(kind, path, **kw):
        if args.verbose:
            print("  " + path, file=sys.stderr)
    print("\nCopying (the source is only read) ...")
    with opened(False) as v:
        vrep = migrate.copy_to_vault(v, plan, verify=not args.no_verify, on_event=ev)
    orep = migrate.copy_to_open_folder(plan, verify=not args.no_verify, on_event=ev)
    print("vault:  " + vrep.summary())
    if plan.open_names:
        print("open:   " + orep.summary())
    problems = [("skipped", p, w) for p, w in vrep.skipped + orep.skipped] + [("ERROR", p, w) for p, w in vrep.errors + orep.errors]
    for kind, p, why in problems:
        print("%s: %s (%s)" % (kind, p, why))
    vv = vo = None
    if not args.no_verify:
        print("\nChecking everything again, from disk ...")
        with opened(True) as v2:
            vv = migrate.verify_vault(v2, plan)
        vo = migrate.verify_open_folder(plan)
        print("vault:  " + vv.summary())
        if plan.open_names:
            print("open:   " + vo.summary())
        for label, rp in (("vault", vv), ("open folder", vo)):
            for path, what in rp.missing:
                print("MISSING in the %s: %s (%s)" % (label, path, what))
            for path, what in rp.different:
                print("DIFFERENT in the %s: %s (%s)" % (label, path, what))
            for path in rp.extra[:20]:
                print("note: %s is in the %s but not in the source" % (path, label))
    copied_all = vrep.complete and orep.complete and not plan.scan.problems
    verified = vv is not None and vv.ok and vo.ok
    print()
    if copied_all and verified:
        print("RESULT: COMPLETE AND VERIFIED. Every file was copied and compared with the source after the vault was closed and opened again.")
        print("The source was not changed. Delete the old vault only after you have used the new one for a while and have a backup.")
        return EXIT_OK
    if copied_all and args.no_verify:
        print("RESULT: COPIED, NOT RE-CHECKED (--no-verify). The source was not changed.")
        return EXIT_OK
    print("RESULT: INCOMPLETE. Something was not copied or does not match (see above). The source was not changed; run the same command "
          "again after fixing the cause: what is already there is left alone.")
    return EXIT_ERROR


def cmd_mount(args):
    """Unlock a vault and serve it as a folder until it is unmounted (SIGTERM: unmount; SIGUSR1: unmount even if files are open)."""
    from . import control, fusefs, fuseserver
    mnt = os.path.abspath(args.mountpoint)
    logging.basicConfig(level=logging.DEBUG if args.debug else logging.WARNING, format="pvault: %(message)s", stream=sys.stderr)
    fuseserver.find_fusermount()                                   # say so before asking for a password if it is missing
    if not os.path.isdir(mnt):
        raise UsageError("the mount point %s is not a folder" % mnt)
    if fuseserver.is_mounted(mnt):
        raise UsageError("something is mounted at %s already" % mnt)
    v = _open(args, readonly=args.ro)
    fs = srv = ctl = None
    failed = None
    try:
        fs = fusefs.PVaultFS(v, readonly=args.ro)
        if not args.no_gc and not v.readonly:
            r = v.gc()
            if r.removed_objects:
                print("pvault: removed %d object(s) left by an interrupted session" % r.removed_objects, file=sys.stderr)
        srv = fuseserver.Server(fs, mnt, noexec=not args.exec, threads=args.threads)
        srv.mount()
        srv.start()
        if not srv._init_done.wait(15):
            raise fuseserver.MountError(errno.ETIMEDOUT, "the kernel did not start the file system")
        print("pvault: %s is mounted at %s%s" % (args.vault, mnt, " (read-only)" if args.ro else ""), file=sys.stderr)
        try:                                                        # lets other programs of this user ask for a status or a backup
            ctl = control.ControlServer(v, control.socket_path(args.vault), mountpoint=mnt, fs=fs)
            ctl.start()
        except (control.ControlError, OSError) as e:
            ctl = None
            print("pvault: no control socket (%s); backups need the vault unmounted" % e, file=sys.stderr)
        if args.ready_fd is not None:
            os.write(args.ready_fd, b"ok\n")
            os.close(args.ready_fd)

        faulthandler.register(signal.SIGUSR2, all_threads=True)      # kill -USR2 <pid> writes every thread's stack to stderr (finding hangs)
        pending = []

        def handler(signum, _frame):
            pending.append(signum == signal.SIGUSR1)
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP, signal.SIGUSR1):
            signal.signal(sig, handler)
        want_stop = force = told = False
        last_try = 0.0
        deadline = None
        while not srv._gone.is_set() and srv.wait(0.2) is False:
            while pending:
                want_stop = True
                force = pending.pop() or force
                last_try = 0.0                                       # try at once
            if want_stop and time.monotonic() - last_try >= 1.0:
                last_try = time.monotonic()
                err = srv.stop(lazy=force)
                if err is None:
                    want_stop = False                                # the kernel lets go: the request threads end by themselves
                    if force:
                        deadline = time.monotonic() + args.force_wait
                elif not told:
                    told = True
                    print("pvault: cannot unmount yet (%s); will keep trying while files are open" % err, file=sys.stderr)
            if deadline is not None and time.monotonic() > deadline:
                break                                                # detached, but some program still holds a file: save and leave
    except BaseException as e:
        failed = e
    finally:
        err = None
        if ctl is not None:
            ctl.stop()
        if fs is not None:
            try:
                fs.close()                                          # saves what is still open
            except Exception as e:                                  # noqa: BLE001
                err = e
        if srv is not None and srv.fd >= 0 and not srv._gone.is_set():
            fuseserver.unmount(mnt, lazy=True)
        v.close()
        if srv is not None:
            srv.close()
    if failed is not None:
        raise failed
    if err is not None:
        print("pvault: some changes could not be saved: %s" % err, file=sys.stderr)
        return EXIT_ERROR
    print("pvault: unmounted", file=sys.stderr)


def cmd_unmount(args):
    from . import fuseserver
    err = fuseserver.unmount(os.path.abspath(args.mountpoint), lazy=args.lazy)
    if err:
        print("pvault: %s" % err, file=sys.stderr)
        return EXIT_ERROR


# ---- parser --------------------------------------------------------------------------------------------------------
def _parser():
    ap = argparse.ArgumentParser(prog="pvault", description="Encrypted folders (format version %d). Passwords are asked for, "
                                 "never taken from arguments or the environment." % FORMAT_VERSION)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--password-fd", type=int, metavar="FD", help="read the password as one line from this file descriptor")
    common.add_argument("--recovery-key", action="store_true", help="unlock with the recovery key instead of the password")
    common.add_argument("--state-dir", metavar="DIR", help="where to remember the newest generation seen (default: ~/.local/state/pvault)")
    common.add_argument("--no-state", action="store_true", help="do not remember generations (no warning about restored old copies)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("version", help="show the version and which crypto library is used").set_defaults(fn=cmd_version)

    def add(name, fn, help, parents=(), **kw):
        p = sub.add_parser(name, parents=[common, *parents], help=help, description=help, **kw)
        p.set_defaults(fn=fn)
        p.add_argument("vault", help="the vault folder")
        return p

    kdf = argparse.ArgumentParser(add_help=False)
    kdf.add_argument("--memory-mib", type=int, help="Argon2id memory in MiB (default: from the machine's RAM, at most 256)")
    kdf.add_argument("--passes", type=int, help="Argon2id passes (default 3)")
    kdf.add_argument("--lanes", type=int, help="Argon2id lanes (default 4)")
    kdf.add_argument("--weak", action="store_true", help="allow costs below the minimum (tests only)")

    p = add("create", cmd_create, "make a new vault in an empty folder", parents=[kdf])
    p.add_argument("--recovery", action="store_true", help="also make a recovery key (shown once)")
    p.add_argument("--chunk-kib", type=int, default=64, help="chunk size in KiB, a power of two (default 64)")
    p = add("info", cmd_info, "show what the header says (no password needed); --unlock adds counts")
    p.add_argument("--unlock", action="store_true")
    p = add("ls", cmd_ls, "list a folder")
    p.add_argument("path", nargs="?", default="/")
    p.add_argument("-l", "--long", action="store_true")
    p.add_argument("-R", "--recursive", action="store_true")
    p = add("cat", cmd_cat, "write a file to standard output")
    p.add_argument("path")
    p = add("put", cmd_put, "store a file (SOURCE '-' reads standard input)")
    p.add_argument("source")
    p.add_argument("path")
    p = add("get", cmd_get, "copy a file out of the vault")
    p.add_argument("path")
    p.add_argument("dest")
    p.add_argument("-f", "--force", action="store_true", help="overwrite an existing destination")
    p = add("mkdir", cmd_mkdir, "make a folder")
    p.add_argument("path")
    p.add_argument("-p", "--parents", action="store_true")
    p = add("rm", cmd_rm, "remove a file or an empty folder (-r: a folder with everything in it)")
    p.add_argument("path")
    p.add_argument("-r", "--recursive", action="store_true")
    p = add("mv", cmd_mv, "move or rename")
    p.add_argument("src")
    p.add_argument("dst")
    p = add("fsck", cmd_fsck, "check everything (decrypts every chunk); --repair fixes what is safe to fix")
    p.add_argument("--repair", action="store_true")
    p.add_argument("--quick", action="store_true", help="skip decrypting file contents")
    add("gc", cmd_gc, "remove unreferenced objects and temporary files")
    p = add("passwd", cmd_passwd, "change the password", parents=[kdf])
    p.add_argument("--new-password-fd", type=int, metavar="FD")
    p = add("recovery", cmd_recovery, "add (or replace) or remove the recovery key")
    p.add_argument("action", choices=["add", "remove"])
    p = add("import", cmd_import, "copy a folder tree into the vault (the source is only read; every file is verified)")
    p.add_argument("source")
    p.add_argument("path", nargs="?", default="/")
    p.add_argument("--no-verify", action="store_true")
    p.add_argument("-v", "--verbose", action="store_true")
    p = add("backup", cmd_backup, "copy a consistent snapshot of the vault into a new folder and check it")
    p.add_argument("dest", help="a new or empty folder (the backup is a vault of its own, unlocked with the same password)")
    p.add_argument("--link", action="store_true", help="hard links instead of copies where possible: instant, but only a restore point on the same disk")
    p.add_argument("--no-verify", action="store_true", help="do not check the copy afterwards")
    p = add("migrate", cmd_migrate, "copy a folder tree (an old vault, mounted) into this vault; the source is only read and everything is checked twice")
    p.add_argument("source", help="the folder to copy from (for example the mounted old vault)")
    p.add_argument("--open-dir", metavar="DIR", help="a plain, NOT encrypted folder for the entries chosen with --open")
    p.add_argument("--open", action="append", metavar="NAME", help="a top-level entry of the source that goes into --open-dir as plain files "
                   "instead of into the vault (repeatable; everything else goes into the vault)")
    p.add_argument("--dry-run", action="store_true", help="only look: show what would happen and check space and paths; needs no password")
    p.add_argument("--no-verify", action="store_true", help="skip the checks after copying (not recommended)")
    p.add_argument("-v", "--verbose", action="store_true")
    p = add("mount", cmd_mount, "unlock the vault and show it as a folder (stays in the foreground; SIGTERM unmounts)")
    p.add_argument("mountpoint", help="an existing, empty folder")
    p.add_argument("--ro", action="store_true", help="read-only")
    p.add_argument("--exec", action="store_true", help="allow running programs from the mounted folder (off by default)")
    p.add_argument("--threads", type=int, default=6, help="requests handled at the same time (default 6)")
    p.add_argument("--ready-fd", type=int, metavar="FD", help="write 'ok' to this file descriptor once the folder is usable")
    p.add_argument("--force-wait", type=float, default=30.0, help="after SIGUSR1: seconds to wait for open files before giving up")
    p.add_argument("--no-gc", action="store_true", help="do not remove objects left by an interrupted session at the start")
    p.add_argument("--debug", action="store_true", help="log every request")
    p = sub.add_parser("unmount", help="unmount a folder made by 'mount' (with fusermount3)", description="unmount a mounted vault")
    p.set_defaults(fn=cmd_unmount)
    p.add_argument("mountpoint")
    p.add_argument("-z", "--lazy", action="store_true", help="detach now, finish when nothing uses it any more")
    p = add("export", cmd_export, "copy the vault (or a folder in it) out into a new folder")
    p.add_argument("dest")
    p.add_argument("path", nargs="?", default="/")
    p.add_argument("--no-verify", action="store_true")
    return ap


def main(argv=None):
    ap = _parser()
    try:
        args = ap.parse_args(argv)
    except SystemExit as e:
        return EXIT_OK if e.code in (0, None) else EXIT_USAGE
    try:
        rc = args.fn(args)
        return EXIT_OK if rc is None else rc
    except UsageError as e:
        print("pvault: %s" % e, file=sys.stderr)
        return EXIT_USAGE
    except WrongPasswordError as e:
        print("pvault: %s" % e, file=sys.stderr)
        return EXIT_PASSWORD
    except VaultBusyError as e:
        print("pvault: %s" % e, file=sys.stderr)
        return EXIT_BUSY
    except (IntegrityError, FormatError) as e:
        print("pvault: the vault is damaged or was modified: %s" % e, file=sys.stderr)
        return EXIT_DAMAGED
    except CryptoUnavailable as e:
        print("pvault: no usable crypto library: %s" % e, file=sys.stderr)
        return EXIT_ERROR
    except VaultOSError as e:
        print("pvault: %s" % e, file=sys.stderr)
        return EXIT_ERROR
    except PVaultError as e:
        print("pvault: %s" % e, file=sys.stderr)
        return EXIT_ERROR
    except KeyboardInterrupt:
        print("pvault: interrupted", file=sys.stderr)
        return 130
    except BrokenPipeError:
        return EXIT_OK
    except OSError as e:
        print("pvault: %s" % (e.strerror or e), file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
