#!/usr/bin/python3 -I
"""privos private (runs as root): the Private session = a guest account whose home directory lives in RAM.

    private start      a fresh tmpfs becomes the home of "guest" (filled from /etc/skel); the runtime directory is made
    private cleanup    ends everything the guest started, unmounts its home, deletes what it left outside it
    private status     prints "active" while the guest's RAM home is mounted, else "inactive"

Why this is amnesic:
  * the home directory (downloads, browser profile, shell history, settings, caches) is a tmpfs: it only ever exists in
    RAM and is gone the moment it is unmounted - or the VM is switched off,
  * /tmp, /dev/shm and /run/user are RAM too, and /var/tmp (the only other place everybody may write to) becomes a
    tmpfs for the time of the session; swap is zram (compressed RAM), there is no swap on disk,
  * the login records (/var/log/wtmp, /var/log/lastlog: "guest logged in at ...") go to RAM copies for the session,
  * the on-disk home /home/guest is an empty directory owned by root: nothing can be written there without the mount,
  * the guest has no password and no sudo; the start screen is the only way in (login -f), and it logs in only after
    `private start`; when the session ends, the start screen runs `private cleanup` before it shows the menu again
    (a boot-time service does the same after a crash or a power cut),
  * the system journal is volatile (RAM) as well.
What stays on disk, because it belongs to the system and not to the session: Tor's own state (which relays it uses)
and the contents of /var that only root can write."""
import os, pwd, shutil, signal, subprocess, sys, time

GUEST = 'guest'
RUN = '/run/privos'
SKEL = '/etc/skel'
MARK = RUN + '/private-active'                      # exists while a session is prepared; later lines: what we mounted
VARTMP = '/var/tmp'
LOGS = (('wtmp', '/var/log/wtmp', 0o644), ('lastlog', '/var/log/lastlog', 0o664))   # login records: RAM copies meanwhile
SCRATCH = ('/tmp', VARTMP, '/dev/shm')              # RAM or not: what the guest left here goes too


class Fail(Exception):
    pass


def guest():
    try:
        return pwd.getpwnam(GUEST)
    except KeyError:
        raise Fail('there is no account "%s"' % GUEST)


def mounted(path):
    path = os.path.realpath(path)
    try:
        with open('/proc/self/mountinfo') as f:
            for line in f:
                if line.split()[4] == path:
                    return True
    except OSError:
        pass
    return False


def mem_kb():
    try:
        with open('/proc/meminfo') as f:
            for line in f:
                if line.startswith('MemTotal:'):
                    return int(line.split()[1])
    except (OSError, ValueError):
        pass
    return 2 * 1024 * 1024


def pids_of(uid):
    out = []
    for name in os.listdir('/proc'):
        if not name.isdigit():
            continue
        try:
            with open('/proc/%s/status' % name) as f:
                for line in f:
                    if line.startswith('Uid:'):
                        if str(uid) in line.split()[1:5]:
                            out.append(int(name))
                        break
        except OSError:
            continue
    return out


def kill_all(uid):
    """Everything that runs as the guest, hard: its data is about to be erased anyway."""
    for _ in range(50):
        pids = pids_of(uid)
        if not pids:
            return
        for p in pids:
            try:
                os.kill(p, signal.SIGKILL)
            except OSError:
                pass
        time.sleep(0.1)


def remove(path):
    try:
        if os.path.islink(path) or not os.path.isdir(path):
            os.unlink(path)
        else:
            shutil.rmtree(path, ignore_errors=True)
    except OSError:
        pass


def clear_dir(path):
    """Empties a directory (not the directory itself, not across mount points)."""
    try:
        entries = list(os.scandir(path))
    except OSError:
        return
    for e in entries:
        if e.is_dir(follow_symlinks=False) and mounted(e.path):
            continue
        remove(e.path)


def purge_owned(path, uid):
    """Removes what the guest created directly in a shared directory (/tmp ...); other users' files stay."""
    try:
        entries = list(os.scandir(path))
    except OSError:
        return
    for e in entries:
        try:
            if e.stat(follow_symlinks=False).st_uid == uid:
                remove(e.path)
        except OSError:
            pass


def unmount(path):
    for _ in range(20):
        if not mounted(path):
            return
        subprocess.run(['/usr/bin/umount', path], capture_output=True)
        time.sleep(0.1)
    subprocess.run(['/usr/bin/umount', '-l', path], capture_output=True)       # still busy: detach it now, free it later


def cleanup():
    try:
        pw = guest()
    except Fail:
        return
    kill_all(pw.pw_uid)
    try:
        ours = open(MARK).read().split()[1:]
    except OSError:
        ours = []
    if 'vartmp' in ours:
        unmount(VARTMP)                                     # the RAM /var/tmp of the session; the disk one is back
    for tok, path, _mode in LOGS:
        if tok in ours:
            unmount(path)
        remove('%s/priv-%s' % (RUN, tok))
    unmount(pw.pw_dir)
    clear_dir(pw.pw_dir)                                    # whatever got onto the disk directory
    remove('/run/user/%d' % pw.pw_uid)
    for d in SCRATCH:
        purge_owned(d, pw.pw_uid)
    for f in ('/var/spool/mail/' + GUEST, '/var/mail/' + GUEST):
        remove(f)
    remove(MARK)


def chown_tree(path, uid, gid):
    os.lchown(path, uid, gid)
    for root, dirs, files in os.walk(path):
        for n in dirs + files:
            try:
                os.lchown(os.path.join(root, n), uid, gid)
            except OSError:
                pass


def mount_bind(opts, src, dst):
    r = subprocess.run(['/usr/bin/mount'] + opts + [src, dst], capture_output=True, text=True)
    if r.returncode != 0:
        raise Fail('mount %s: %s' % (dst, (r.stderr or r.stdout).strip()[:200]))


def start():
    pw = guest()
    cleanup()                                               # nothing of an earlier session may be left
    os.makedirs(RUN, exist_ok=True)
    size = max(262144, mem_kb() // 2)                       # half of the RAM at most (it only uses what is stored)
    r = subprocess.run(['/usr/bin/mount', '-t', 'tmpfs', '-o',
                        'mode=0700,uid=%d,gid=%d,size=%dk,nosuid,nodev' % (pw.pw_uid, pw.pw_gid, size),
                        'tmpfs', pw.pw_dir], capture_output=True, text=True)
    if r.returncode != 0:
        raise Fail('mount: ' + (r.stderr or r.stdout).strip()[:200])
    try:
        # /var/tmp is on the disk: for this session it is RAM, too (what is written there must not outlive the session)
        todo = (['vartmp'] if not mounted(VARTMP) else []) + [t for t, p, _m in LOGS if not mounted(p)]
        with open(MARK, 'w') as f:                          # first the note, then the mounts: a failure in between is cleaned up
            f.write('%d\n%s\n' % (int(time.time()), '\n'.join(todo)))
        if 'vartmp' in todo:
            mount_bind(['-t', 'tmpfs', '-o', 'mode=1777,size=%dk,nosuid,nodev' % max(131072, mem_kb() // 4)], 'tmpfs', VARTMP)
        for tok, path, mode in LOGS:
            if tok not in todo:
                continue
            ram = '%s/priv-%s' % (RUN, tok)                 # the login records stay readable (a copy), new ones go to RAM
            if os.path.exists(path):
                shutil.copyfile(path, ram)
            else:
                open(ram, 'w').close()
                open(path, 'a').close()
            os.chmod(ram, mode)
            mount_bind(['--bind'], ram, path)
        shutil.copytree(SKEL, pw.pw_dir, symlinks=True, dirs_exist_ok=True)
        os.makedirs(pw.pw_dir + '/tmp', 0o700, exist_ok=True)            # TMPDIR of the session
        chown_tree(pw.pw_dir, pw.pw_uid, pw.pw_gid)
        os.chmod(pw.pw_dir, 0o700)
        rt = '/run/user/%d' % pw.pw_uid                     # there is no PAM/logind session that would make it
        os.makedirs(rt, 0o700, exist_ok=True)
        os.chown(rt, pw.pw_uid, pw.pw_gid)
        os.chmod(rt, 0o700)
    except Exception:
        cleanup()
        raise


def main(argv):
    if os.geteuid() != 0:
        print('private: root only')
        return 1
    cmd = argv[0] if argv else ''
    try:
        if cmd == 'start':
            start()
            print('private: the home of %s is a tmpfs in RAM' % GUEST)
            return 0
        if cmd == 'cleanup':
            cleanup()
            return 0
        if cmd == 'status':
            try:
                print('active' if mounted(guest().pw_dir) else 'inactive')
            except Fail:
                print('inactive')
            return 0
    except Fail as e:
        print(e)
        return 1
    print('usage: private start | cleanup | status')
    return 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
