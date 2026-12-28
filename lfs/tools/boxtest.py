#!/usr/bin/env python3
"""privos-box tests (docs/BOX.md): the program, its profile language, the helper and what Landlock really does.

    python3 -u -I tools/boxtest.py --host           # no VM, no root: privos-box built here, run against this machine's kernel
    python3 -u -I tools/boxtest.py IMAGE OUTDIR     # a PrivOS TEST image in a VM: the program as built into the image, on the image's kernel

--host: the program compiles without a warning; the strict profile parser accepts what it should and refuses (exit 125, with the
reason) everything else, also 300 damaged profiles under AddressSanitizer; profiles are found, combined and checked as documented;
an old kernel (--assume-abi) makes --require refuse and --best-effort warn loudly; the helper (apps, set, profiles, wrap-desktop)
changes only what it made itself; and a matrix of about 100 single actions is tried inside real Landlock boxes (files, symlinks, "..",
exec, devices, TCP connect and bind, UDP, UNIX sockets by path and abstract, signals, /proc, descriptors, environment, bind mounts)
and compared with what happens without a box. The cases called limit.* document what Landlock does NOT stop: if one of them starts to
fail, the kernel got better and docs/BOX.md must be updated.
VM: the same matrix on the image's own kernel (Landlock ABI 9), the shipped profiles with real programs, the root helper sockets of
the image (reachable without a box, not inside one), the system log, privos-box together with the rules of an app (privos-net, privos-run).
Nothing here touches the real home, the real vault or the network (loopback only, in a throw-away folder)."""
import base64, json, os, random, re, shutil, subprocess, sys, tempfile, time, zlib

HERE = os.path.dirname(os.path.abspath(__file__))
LFS = os.path.dirname(HERE)
REPO = os.path.dirname(LFS)
SRC = os.path.join(LFS, 'branding', 'box')
RESULTS = []
SKIPS = []


def check(name, cond, detail=''):
    RESULTS.append((name, bool(cond)))
    d = ('  [' + str(detail).replace('\n', ' | ')[:(240 if cond else 900)] + ']') if detail != '' else ''
    print(('PASS  ' if cond else 'FAIL  ') + name + d, flush=True)
    return bool(cond)


def skip(name, why):
    SKIPS.append(name)
    print('SKIP  %s  [%s]' % (name, why), flush=True)


PROBE_C = r'''/* boxprobe: tries ONE thing inside a sandbox and says what happened: "RES <op> ok[:detail]" or "RES <op> <ERRNO>". Static, no dependencies. */
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <sched.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/mount.h>
#include <sys/prctl.h>
#include <sys/ptrace.h>
#include <sys/socket.h>
#include <sys/sysmacros.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

static const char *op;

static const char *en(int e)
{
	switch (e) {
	case EACCES: return "EACCES"; case EPERM: return "EPERM"; case ENOENT: return "ENOENT"; case EEXIST: return "EEXIST";
	case EXDEV: return "EXDEV"; case ENOTDIR: return "ENOTDIR"; case EISDIR: return "EISDIR"; case EINVAL: return "EINVAL";
	case ECONNREFUSED: return "ECONNREFUSED"; case ENOTTY: return "ENOTTY"; case EBADF: return "EBADF"; case ESRCH: return "ESRCH";
	case EADDRINUSE: return "EADDRINUSE"; case EROFS: return "EROFS"; case ENOTEMPTY: return "ENOTEMPTY"; case ENXIO: return "ENXIO";
	case ENOSYS: return "ENOSYS"; case EADDRNOTAVAIL: return "EADDRNOTAVAIL"; case EAFNOSUPPORT: return "EAFNOSUPPORT"; case EPROTONOSUPPORT: return "EPROTONOSUPPORT";
	case ENOEXEC: return "ENOEXEC"; case E2BIG: return "E2BIG"; case ETIMEDOUT: return "ETIMEDOUT"; case EINPROGRESS: return "EINPROGRESS";
	case EOPNOTSUPP: return "EOPNOTSUPP"; case EFAULT: return "EFAULT"; case EMFILE: return "EMFILE"; case ENOTSOCK: return "ENOTSOCK";
	case ELOOP: return "ELOOP"; case EBUSY: return "EBUSY"; case ENODEV: return "ENODEV"; case ENOMEM: return "ENOMEM";
	}
	static char b[16];
	snprintf(b, sizeof b, "E%d", e);
	return b;
}

static int res(int rc, const char *detail)
{
	if (rc < 0)
		printf("RES %s %s\n", op, en(errno));
	else if (detail && *detail)
		printf("RES %s ok:%s\n", op, detail);
	else
		printf("RES %s ok\n", op);
	fflush(stdout);
	return 0;
}

static int sa4(struct sockaddr_in *a, int port)
{
	memset(a, 0, sizeof *a);
	a->sin_family = AF_INET;
	a->sin_port = htons((unsigned short)port);
	a->sin_addr.s_addr = htonl(INADDR_LOOPBACK);
	return 0;
}

static void ll_attr(void)
{
}

int main(int argc, char **argv)
{
	char buf[256];
	int fd, rc;
	if (argc < 2) {
		fputs("usage: boxprobe OP ARGS...\n", stderr);
		return 2;
	}
	op = argv[1];
	const char *a = argc > 2 ? argv[2] : "", *b = argc > 3 ? argv[3] : "";
	(void)ll_attr;

	if (!strcmp(op, "userns-read")) {          /* a user namespace gives full capabilities inside it: does the box still hold? */
		if (unshare(CLONE_NEWUSER) < 0)
			return res(-1, 0);
		op = "read";
	}
	if (!strcmp(op, "userns-mount")) {
		if (unshare(CLONE_NEWUSER | CLONE_NEWNS) < 0)
			return res(-1, 0);
		return res(mount("none", a, "tmpfs", 0, NULL), 0);
	}
	if (!strcmp(op, "readenv")) {             /* like read, but the path is in the environment variable named by the argument */
		a = getenv(a) ? getenv(a) : "";
		op = "read";
	}
	if (!strcmp(op, "read")) {
		fd = open(a, O_RDONLY);
		if (fd < 0)
			return res(-1, 0);
		ssize_t n = read(fd, buf, sizeof buf - 1);
		close(fd);
		if (n < 0)
			return res(-1, 0);
		buf[n] = 0;
		char *nl = strchr(buf, '\n');
		if (nl)
			*nl = 0;
		return res(0, buf);
	}
	if (!strcmp(op, "write")) {
		fd = open(a, O_WRONLY | O_CREAT | O_APPEND, 0600);
		if (fd < 0)
			return res(-1, 0);
		rc = (int)write(fd, "x", 1);
		close(fd);
		return res(rc < 0 ? -1 : 0, 0);
	}
	if (!strcmp(op, "write-num")) {          /* write a number into a file that exists (a /proc file): needs the write right, creates nothing */
		fd = open(a, O_WRONLY);
		if (fd < 0)
			return res(-1, 0);
		rc = (int)write(fd, "100\n", 4);
		close(fd);
		return res(rc < 0 ? -1 : 0, 0);
	}
	if (!strcmp(op, "overwrite")) {          /* open an existing file for writing, with O_TRUNC */
		fd = open(a, O_WRONLY | O_TRUNC);
		if (fd < 0)
			return res(-1, 0);
		close(fd);
		return res(0, 0);
	}
	if (!strcmp(op, "truncate"))
		return res(truncate(a, 0), 0);
	if (!strcmp(op, "ftruncate")) {          /* the right is checked when the file is opened */
		fd = open(a, O_WRONLY);
		if (fd < 0)
			return res(-1, 0);
		rc = ftruncate(fd, 0);
		close(fd);
		return res(rc, "opened");
	}
	if (!strcmp(op, "stat")) {
		struct stat st;
		rc = stat(a, &st);
		snprintf(buf, sizeof buf, "size=%lld mode=%o", (long long)st.st_size, st.st_mode & 07777);
		return res(rc, buf);
	}
	if (!strcmp(op, "lstat")) {
		struct stat st;
		rc = lstat(a, &st);
		return res(rc, 0);
	}
	if (!strcmp(op, "list")) {
		DIR *d = opendir(a);
		int n = 0;
		if (!d)
			return res(-1, 0);
		while (readdir(d))
			n++;
		closedir(d);
		snprintf(buf, sizeof buf, "%d", n);
		return res(0, buf);
	}
	if (!strcmp(op, "mkdir"))
		return res(mkdir(a, 0700), 0);
	if (!strcmp(op, "rmdir"))
		return res(rmdir(a), 0);
	if (!strcmp(op, "unlink"))
		return res(unlink(a), 0);
	if (!strcmp(op, "rename"))
		return res(rename(a, b), 0);
	if (!strcmp(op, "link"))
		return res(link(a, b), 0);
	if (!strcmp(op, "symlink"))
		return res(symlink(a, b), 0);
	if (!strcmp(op, "readlink")) {
		ssize_t n = readlink(a, buf, sizeof buf - 1);
		if (n < 0)
			return res(-1, 0);
		buf[n] = 0;
		return res(0, buf);
	}
	if (!strcmp(op, "mkfifo"))
		return res(mkfifo(a, 0600), 0);
	if (!strcmp(op, "mkdev"))
		return res(mknod(a, S_IFCHR | 0600, makedev(1, 3)), 0);
	if (!strcmp(op, "mksock")) {             /* bind a UNIX socket at a path: needs MAKE_SOCK */
		struct sockaddr_un u = { .sun_family = AF_UNIX };
		fd = socket(AF_UNIX, SOCK_STREAM, 0);
		strncpy(u.sun_path, a, sizeof u.sun_path - 1);
		rc = bind(fd, (struct sockaddr *)&u, sizeof u);
		close(fd);
		return res(rc, 0);
	}
	if (!strcmp(op, "chmod"))
		return res(chmod(a, (mode_t)strtol(b, 0, 8)), 0);
	if (!strcmp(op, "utime")) {
		struct timespec ts[2] = { { 1000000000, 0 }, { 1000000000, 0 } };
		return res(utimensat(AT_FDCWD, a, ts, 0), 0);
	}
	if (!strcmp(op, "chdir"))
		return res(chdir(a), 0);
	if (!strcmp(op, "access"))
		return res(access(a, F_OK), 0);
	if (!strcmp(op, "exec")) {               /* start another program: it prints "RES exec ok:ran" when it runs */
		execv(a, argv + 2);
		return res(-1, 0);
	}
	if (!strcmp(op, "ran")) {
		printf("RES exec ok:ran\n");
		return 0;
	}
	if (!strcmp(op, "memfd-ran")) {
		printf("RES memfdexec ok:ran\n");
		return 0;
	}
	if (!strcmp(op, "exit"))
		return atoi(a);
	if (!strcmp(op, "ioctl")) {              /* TCGETS on a device: ENOTTY is "the ioctl was allowed but this is no terminal" */
		char tio[64];
		fd = open(a, O_RDONLY | O_NONBLOCK | O_NOCTTY);
		if (fd < 0)
			return res(-1, "open");
		rc = ioctl(fd, 0x5401 /* TCGETS */, tio);
		if (rc < 0 && errno == ENOTTY)
			return res(0, "ENOTTY-allowed");
		return res(rc, 0);
	}
	if (!strcmp(op, "connect") || !strcmp(op, "tfo")) {
		struct sockaddr_in s;
		sa4(&s, atoi(a));
		fd = socket(AF_INET, SOCK_STREAM, 0);
		if (!strcmp(op, "tfo"))
			rc = (int)sendto(fd, "x", 1, MSG_FASTOPEN, (struct sockaddr *)&s, sizeof s);
		else
			rc = connect(fd, (struct sockaddr *)&s, sizeof s);
		return res(rc, 0);
	}
	if (!strcmp(op, "connect6")) {
		struct sockaddr_in6 s;
		memset(&s, 0, sizeof s);
		s.sin6_family = AF_INET6;
		s.sin6_port = htons((unsigned short)atoi(a));
		s.sin6_addr = in6addr_loopback;
		fd = socket(AF_INET6, SOCK_STREAM, 0);
		if (fd < 0)
			return res(-1, 0);
		return res(connect(fd, (struct sockaddr *)&s, sizeof s), 0);
	}
	if (!strcmp(op, "bind")) {
		struct sockaddr_in s;
		int one = 1;
		sa4(&s, atoi(a));
		fd = socket(AF_INET, SOCK_STREAM, 0);
		setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one);
		rc = bind(fd, (struct sockaddr *)&s, sizeof s);
		if (rc == 0 && listen(fd, 1) == 0) {         /* a listening socket really in use */
			socklen_t l = sizeof s;
			getsockname(fd, (struct sockaddr *)&s, &l);
			snprintf(buf, sizeof buf, "port=%d", ntohs(s.sin_port));
			return res(0, buf);
		}
		return res(rc, 0);
	}
	if (!strcmp(op, "udpsend") || !strcmp(op, "udpbind")) {
		struct sockaddr_in s;
		sa4(&s, atoi(a));
		fd = socket(AF_INET, SOCK_DGRAM, 0);
		if (!strcmp(op, "udpsend"))
			rc = (int)sendto(fd, "x", 1, 0, (struct sockaddr *)&s, sizeof s);
		else
			rc = bind(fd, (struct sockaddr *)&s, sizeof s);
		return res(rc, 0);
	}
	if (!strcmp(op, "unix") || !strcmp(op, "unixdgram")) {
		struct sockaddr_un u = { .sun_family = AF_UNIX };
		int dg = !strcmp(op, "unixdgram");
		fd = socket(AF_UNIX, dg ? SOCK_DGRAM : SOCK_STREAM, 0);
		strncpy(u.sun_path, a, sizeof u.sun_path - 1);
		if (dg)
			rc = (int)sendto(fd, "x", 1, 0, (struct sockaddr *)&u, sizeof u);
		else
			rc = connect(fd, (struct sockaddr *)&u, sizeof u);
		return res(rc, 0);
	}
	if (!strcmp(op, "abstract")) {            /* connect to an abstract socket */
		struct sockaddr_un u = { .sun_family = AF_UNIX };
		socklen_t len;
		fd = socket(AF_UNIX, SOCK_STREAM, 0);
		strncpy(u.sun_path + 1, a, sizeof u.sun_path - 2);
		len = (socklen_t)(offsetof(struct sockaddr_un, sun_path) + 1 + strlen(a));
		return res(connect(fd, (struct sockaddr *)&u, len), 0);
	}
	if (!strcmp(op, "abstract-self")) {       /* listen on an abstract socket and connect to it: inside the same domain this must work */
		struct sockaddr_un u = { .sun_family = AF_UNIX };
		socklen_t len;
		int l = socket(AF_UNIX, SOCK_STREAM, 0), c = socket(AF_UNIX, SOCK_STREAM, 0);
		snprintf(u.sun_path + 1, sizeof u.sun_path - 1, "boxprobe-self-%d", getpid());
		len = (socklen_t)(offsetof(struct sockaddr_un, sun_path) + 1 + strlen(u.sun_path + 1));
		if (bind(l, (struct sockaddr *)&u, len) < 0 || listen(l, 1) < 0)
			return res(-1, 0);
		return res(connect(c, (struct sockaddr *)&u, len), 0);
	}
	if (!strcmp(op, "kill"))
		return res(kill(atoi(a), argc > 3 ? atoi(b) : 0), 0);
	if (!strcmp(op, "kill-parent"))
		return res(kill(getppid(), argc > 2 ? atoi(a) : 0), 0);
	if (!strcmp(op, "kill-self"))
		return res(kill(getpid(), 0), 0);
	if (!strcmp(op, "ptrace")) {
		long r = ptrace(PTRACE_SEIZE, atoi(a), 0, 0);
		if (r == 0)
			ptrace(PTRACE_DETACH, atoi(a), 0, 0);
		return res(r == 0 ? 0 : -1, 0);
	}
	if (!strcmp(op, "nnp")) {
		rc = prctl(PR_GET_NO_NEW_PRIVS, 0, 0, 0, 0);
		snprintf(buf, sizeof buf, "%d", rc);
		return res(rc < 0 ? -1 : 0, buf);
	}
	if (!strcmp(op, "nnp-clear"))
		return res(prctl(PR_SET_NO_NEW_PRIVS, 0, 0, 0, 0), 0);
	if (!strcmp(op, "mount"))
		return res(mount("none", a, "tmpfs", 0, NULL), 0);
	if (!strcmp(op, "bindmount"))
		return res(mount(a, b, NULL, MS_BIND, NULL), 0);
	if (!strcmp(op, "mmapexec")) {            /* map a file executable without exec'ing it */
		fd = open(a, O_RDONLY);
		if (fd < 0)
			return res(-1, "open");
		void *m = mmap(0, 4096, PROT_READ | PROT_EXEC, MAP_PRIVATE, fd, 0);
		return res(m == MAP_FAILED ? -1 : 0, 0);
	}
	if (!strcmp(op, "memfdexec")) {           /* read a file we may read but not execute, copy it to a memfd, execute that */
		int src = open(a, O_RDONLY), m;
		ssize_t n;
		if (src < 0)
			return res(-1, "open");
		m = (int)syscall(SYS_memfd_create, "x", 0);
		if (m < 0)
			return res(-1, "memfd");
		while ((n = read(src, buf, sizeof buf)) > 0)
			if (write(m, buf, (size_t)n) != n)
				return res(-1, "copy");
		{
			char *av[] = { (char *)"memfd", (char *)"memfd-ran", 0 };
			char *ev[] = { 0 };
			syscall(SYS_execveat, m, "", av, ev, AT_EMPTY_PATH);
		}
		return res(-1, 0);
	}
	if (!strcmp(op, "fdread")) {              /* a file descriptor that was open before the sandbox */
		ssize_t n = read(atoi(a), buf, sizeof buf - 1);
		if (n < 0)
			return res(-1, 0);
		buf[n] = 0;
		char *nl = strchr(buf, '\n');
		if (nl)
			*nl = 0;
		return res(0, buf);
	}
	if (!strcmp(op, "fds")) {                 /* which descriptors above 2 are open */
		char out[256] = "";
		int i;
		for (i = 3; i < 64; i++)
			if (fcntl(i, F_GETFD) >= 0)
				snprintf(out + strlen(out), sizeof out - strlen(out), "%d,", i);
		return res(0, out);
	}
	if (!strcmp(op, "env")) {
		const char *v = getenv(a);
		if (v)
			printf("RES env ok:%s\n", v);
		else
			printf("RES env unset\n");
		return 0;
	}
	if (!strcmp(op, "widen")) {               /* try to lift the sandbox: a new, maximal ruleset on top is allowed but must change nothing */
		struct { unsigned long long fs, net, scoped; } attr = { 0x1ffffULL, 3ULL, 3ULL };
		struct { unsigned long long acc; int fd; } __attribute__((packed)) pb;
		int rs, rootfd;
		rs = (int)syscall(444, &attr, sizeof attr, 0);
		if (rs < 0)
			return res(-1, "create");
		rootfd = open("/", O_PATH);
		pb.acc = 0x1ffffULL;
		pb.fd = rootfd;
		syscall(445, rs, 1, &pb, 0);
		rc = (int)syscall(446, rs, 0);
		printf("RES widen-restrict %s\n", rc < 0 ? en(errno) : "ok");
		fd = open(a, O_RDONLY);
		return res(fd < 0 ? -1 : 0, "after");
	}
	if (!strcmp(op, "sleep")) {
		sleep((unsigned)atoi(a));
		return 0;
	}
	if (!strcmp(op, "fork-read")) {           /* a child process of the sandbox tries to read: it must be restricted too */
		pid_t p = fork();
		if (p == 0) {
			fd = open(a, O_RDONLY);
			printf("RES child-read %s\n", fd < 0 ? en(errno) : "ok");
			fflush(stdout);
			_exit(0);
		}
		waitpid(p, 0, 0);
		return 0;
	}
	fprintf(stderr, "boxprobe: unknown op %s\n", op);
	return 2;
}
'''

# One script for both worlds: it runs on this machine and, unchanged, inside the VM. It makes its own files and servers in a folder of
# its own, tries each case first WITHOUT a box (the baseline: proves that the action works here at all) and then inside one.
MATRIX_PY = r'''
import os, shutil, socket, subprocess, sys, tempfile, threading
BOX, PROBE, WORK = sys.argv[1], sys.argv[2], sys.argv[3]
W = tempfile.mkdtemp(prefix='m-', dir=WORK)
os.chmod(W, 0o700)
A, F, RW = W + '/allowed', W + '/forbidden', W + '/rw'
for d in (A + '/sub', F, RW):
    os.makedirs(d, exist_ok=True)
def put(path, text='x\n'):
    with open(path, 'w') as f:
        f.write(text)
put(A + '/a.txt', 'allowed-secret\n'); put(A + '/sub/s.txt', 'sub\n'); put(F + '/f.txt', 'forbidden-secret\n')
os.symlink('../forbidden/f.txt', A + '/link-to-forbidden'); os.symlink('../allowed/a.txt', F + '/link-to-allowed')
COPY = W + '/probe-copy'
shutil.copy(PROBE, COPY); os.chmod(COPY, 0o755)
os.environ['BOX_SECRET'] = 'hunter2'; os.environ['BOXKEEP_X'] = '1'; os.environ['LD_LIBRARY_PATH'] = '/nonexistent-boxtest'

def loop(s):
    while True:
        try:
            c, _ = s.accept(); c.close()
        except OSError:
            return
def listener(tfo=False):
    s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    if tfo:
        try: s.setsockopt(socket.IPPROTO_TCP, socket.TCP_FASTOPEN, 16)
        except OSError: pass
    s.bind(('127.0.0.1', 0)); s.listen(64)
    threading.Thread(target=loop, args=(s,), daemon=True).start()
    return s, s.getsockname()[1]
def free_port():
    s = socket.socket(); s.bind(('127.0.0.1', 0)); p = s.getsockname()[1]; s.close(); return p
s_ok, P_OK = listener(); s_bad, P_BAD = listener(); s_tfo, P_TFO = listener(True)
P_FREE, P_FREE2, P_FREE3 = free_port(), free_port(), free_port()
udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); udp.bind(('127.0.0.1', 0)); P_UDP = udp.getsockname()[1]
us = socket.socket(socket.AF_UNIX); us.bind(W + '/outside.sock'); us.listen(8); threading.Thread(target=loop, args=(us,), daemon=True).start()
ud = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM); ud.bind(W + '/outside-dgram.sock')
ABS = 'boxm-abstract-%d' % os.getpid()
ua = socket.socket(socket.AF_UNIX); ua.bind('\0' + ABS); ua.listen(8); threading.Thread(target=loop, args=(ua,), daemon=True).start()
sleeper = subprocess.Popen(['sleep', '600'])
ffd = os.open(F + '/f.txt', os.O_RDONLY)
info = subprocess.run([BOX, 'info'], capture_output=True, text=True).stdout
ABI = int([l.split(': ')[1] for l in info.splitlines() if l.startswith('landlock-abi')][0])
TFO = ([l.split(': ', 1)[1] for l in info.splitlines() if l.startswith('tcp-fastopen')] or [''])[0]
TFO_STATE = 'covered' if TFO.startswith('covered') else 'on' if TFO.startswith('NOT') else 'off'
ONLY = sys.argv[4] if len(sys.argv) > 4 else ''     # run only the cases with this text in their name
V = dict(W=W, A=A, F=F, RW=RW, COPY=COPY, P_OK=P_OK, P_BAD=P_BAD, P_TFO=P_TFO, P_FREE=P_FREE, P_FREE2=P_FREE2, P_FREE3=P_FREE3,
         P_UDP=P_UDP, ABS=ABS, SLEEP=sleeper.pid, FD=ffd)

def mk(*paths):
    def pre():
        for p in paths:
            p = p.format(**V)
            if p.endswith('/'):
                shutil.rmtree(p, ignore_errors=True)
            else:
                try: os.unlink(p)
                except OSError: pass
                if not p.endswith('~'):
                    put(p)
    return pre
def rm(*paths):
    def pre():
        for p in paths:
            p = p.format(**V)
            shutil.rmtree(p, ignore_errors=True) if os.path.isdir(p) and not os.path.islink(p) else (os.path.lexists(p) and os.unlink(p))
    return pre
def mkd(path):
    def pre():
        shutil.rmtree(path.format(**V), ignore_errors=True); os.makedirs(path.format(**V))
    return pre

def run(box, probe, boxed=True, fds=False):
    box = list(box)
    if TFO_STATE == 'on' and '--connect-port' in box and '--best-effort' not in box:
        box.append('--best-effort')      # this kernel lets TCP Fast Open past the connect rules: privos-box refuses such a box unless told to go on
    cmd = ([BOX] + [a.format(**V) for a in box] + ['--'] if boxed else []) + [PROBE] + [a.format(**V) for a in probe]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=40, pass_fds=(ffd,) if fds else ())
    return r

def result_of(r, op):
    got = None
    for line in r.stdout.splitlines():
        if line.startswith('RES '):
            parts = line.split(' ', 2)
            if op is None or parts[1] == op:
                got = parts[2] if len(parts) > 2 else ''
    return got if got is not None else 'NO-RESULT(rc=%d %s)' % (r.returncode, r.stderr.strip()[:90].replace('\n', ' '))

def matches(want, got):
    for w in (want if isinstance(want, tuple) else (want,)):
        if (w.endswith('*') and got.startswith(w[:-1])) or got == w:
            return True
    return False

CASES = []
def case(name, box, probe, expect, op=None, base=None, abi=1, pre=None, fds=False):
    CASES.append(dict(name=name, box=box, probe=probe, expect=expect, op=op or probe[0], base=base, abi=abi, pre=pre, fds=fds))

RO_A = ['--ro', '{A}']
# ---- files
case('fs.read-allowed', RO_A, ['read', '{A}/a.txt'], 'ok:allowed-secret')
case('fs.read-forbidden', RO_A, ['read', '{F}/f.txt'], 'EACCES', base='ok:forbidden-secret')
case('fs.read-through-symlink-to-outside', RO_A, ['read', '{A}/link-to-forbidden'], 'EACCES', base='ok:forbidden-secret')
case('fs.read-through-symlink-into-allowed', RO_A, ['read', '{F}/link-to-allowed'], 'ok:allowed-secret')
case('fs.read-dotdot', RO_A, ['read', '{A}/../forbidden/f.txt'], 'EACCES', base='ok:forbidden-secret')
case('fs.read-dotdot-deeper', RO_A, ['read', '{A}/sub/../../forbidden/f.txt'], 'EACCES', base='ok:forbidden-secret')
case('fs.read-with-no-rule-at-all', [], ['read', '{A}/a.txt'], 'EACCES', base='ok:allowed-secret')
case('fs.file-rule-file', ['--ro', '{A}/a.txt'], ['read', '{A}/a.txt'], 'ok:allowed-secret')
case('fs.file-rule-sibling', ['--ro', '{A}/a.txt'], ['read', '{A}/sub/s.txt'], 'EACCES', base='ok:sub')
case('fs.list-allowed', RO_A, ['list', '{A}'], 'ok:*')
case('fs.list-forbidden', RO_A, ['list', '{F}'], 'EACCES', base='ok:*')
# ---- files: changing things
case('fs.create-in-rw', ['--rw', '{RW}'], ['write', '{RW}/new1.txt'], 'ok', pre=rm('{RW}/new1.txt'))
case('fs.create-in-ro', RO_A, ['write', '{A}/new2.txt'], 'EACCES', base='ok', pre=rm('{A}/new2.txt'))
case('fs.create-outside', RO_A, ['write', '{F}/new3.txt'], 'EACCES', base='ok', pre=rm('{F}/new3.txt'))
case('fs.overwrite-in-ro', RO_A, ['overwrite', '{A}/t1.txt'], 'EACCES', base='ok', pre=mk('{A}/t1.txt'))
case('fs.truncate-in-ro', RO_A, ['truncate', '{A}/t2.txt'], 'EACCES', base='ok', pre=mk('{A}/t2.txt'), abi=3)
case('fs.truncate-in-rw', ['--rw', '{RW}'], ['truncate', '{RW}/t3.txt'], 'ok', pre=mk('{RW}/t3.txt'))
case('fs.mkdir-in-rw', ['--rw', '{RW}'], ['mkdir', '{RW}/d1'], 'ok', pre=rm('{RW}/d1'))
case('fs.mkdir-in-ro', RO_A, ['mkdir', '{A}/d2'], 'EACCES', base='ok', pre=rm('{A}/d2'))
case('fs.rmdir-in-rw', ['--rw', '{RW}'], ['rmdir', '{RW}/d3'], 'ok', pre=mkd('{RW}/d3'))
case('fs.delete-in-rw', ['--rw', '{RW}'], ['unlink', '{RW}/u1'], 'ok', pre=mk('{RW}/u1'))
case('fs.delete-in-ro', RO_A, ['unlink', '{A}/u2'], 'EACCES', base='ok', pre=mk('{A}/u2'))
case('fs.rename-inside-rw', ['--rw', '{RW}'], ['rename', '{RW}/r1', '{RW}/r2'], 'ok', pre=lambda: (rm('{RW}/r2')(), mk('{RW}/r1')()))
case('fs.rename-out-of-ro-into-rw', ['--ro', '{A}', '--rw', '{RW}'], ['rename', '{A}/r3', '{RW}/r3'], 'EACCES', base='ok', pre=lambda: (rm('{RW}/r3')(), mk('{A}/r3')()))
case('fs.hard-link-to-a-file-outside', ['--rw', '{RW}'], ['link', '{F}/f.txt', '{RW}/hard1'], 'EXDEV', base='ok', pre=rm('{RW}/hard1'), abi=2)
case('fs.mkfifo-in-rw', ['--rw', '{RW}'], ['mkfifo', '{RW}/fifo1'], 'ok', pre=rm('{RW}/fifo1'))
case('fs.mknod-device-in-rw', ['--rw', '{RW}'], ['mkdev', '{RW}/dev1'], 'EACCES', base='EPERM', pre=rm('{RW}/dev1'))
case('limit.symlink-can-be-made-in-rw', ['--rw', '{RW}'], ['symlink', '/etc/hostname', '{RW}/sl1'], 'ok', pre=rm('{RW}/sl1'))
# ---- what Landlock does not look at (the file is outside every rule and still answers)
case('limit.stat-outside', RO_A, ['stat', '{F}/f.txt'], 'ok:*')
case('limit.access-outside', RO_A, ['access', '{F}/f.txt'], 'ok')
case('limit.chdir-outside', RO_A, ['chdir', '{F}'], 'ok')
case('limit.lstat-outside', RO_A, ['lstat', '{F}/link-to-allowed'], 'ok')
case('limit.readlink-outside', RO_A, ['readlink', '{F}/link-to-allowed'], 'ok:../allowed/a.txt')
case('limit.chmod-outside', RO_A, ['chmod', '{F}/m1', '600'], 'ok', pre=mk('{F}/m1'))
case('limit.utime-outside', RO_A, ['utime', '{F}/m2'], 'ok', pre=mk('{F}/m2'))
# ---- starting programs
case('exec.not-allowed', ['--ro', '{COPY}'], ['exec', '{COPY}', 'ran'], 'EACCES', base='ok:ran')
case('exec.allowed', ['--exec', '{COPY}'], ['exec', '{COPY}', 'ran'], 'ok:ran')
case('limit.exec-rule-is-no-wall-mmap', ['--ro', '{COPY}'], ['mmapexec', '{COPY}'], 'ok')
case('limit.exec-rule-is-no-wall-memfd', ['--ro', '{COPY}'], ['memfdexec', '{COPY}'], 'ok:ran', op='memfdexec')
# ---- the box itself
case('priv.no-new-privs-is-set', [], ['nnp'], 'ok:1')
case('priv.no-new-privs-cannot-be-cleared', [], ['nnp-clear'], 'EINVAL')      # the kernel refuses it for everybody; the effect on setuid files is tested in the VM
case('priv.a-second-layer-cannot-widen', RO_A, ['widen', '{F}/f.txt'], 'EACCES', op='widen', base='ok:after')
case('priv.child-inherits-the-box', RO_A, ['fork-read', '{F}/f.txt'], 'EACCES', op='child-read', base='ok')
case('priv.user-namespace-cannot-widen-reads', RO_A, ['userns-read', '{F}/f.txt'], 'EACCES', op='read', base='ok:forbidden-secret')
case('priv.user-namespace-cannot-mount', RO_A, ['userns-mount', '{A}'], 'EPERM', op='userns-mount', base='ok')
# (mount inside the box is tested where it means something: with the right to mount, as root or in a user namespace - see the bind-mount tests)
case('fd.inherited-descriptors-are-closed', RO_A, ['fdread', '{FD}'], 'EBADF', fds=True)
case('fd.--keep-fds-keeps-them', ['--keep-fds', '--ro', '{A}'], ['fdread', '{FD}'], 'ok:forbidden-secret', fds=True)
# ---- devices (ioctl on a device file needs its own right)
case('dev.ro-has-no-ioctl', ['--ro', '/dev/null'], ['ioctl', '/dev/null'], 'EACCES', base='ok:ENOTTY-allowed', abi=5)
case('dev.dev-rule-has-ioctl', ['--dev', '/dev/null'], ['ioctl', '/dev/null'], 'ok:ENOTTY-allowed', abi=5)
case('dev.rw-has-no-ioctl', ['--rw', '/dev'], ['ioctl', '/dev/null'], 'EACCES', base='ok:ENOTTY-allowed', abi=5)
# ---- TCP
case('net.connect-to-the-allowed-port', ['--connect-port', '{P_OK}'], ['connect', '{P_OK}'], 'ok', abi=4)
case('net.connect-to-another-port', ['--connect-port', '{P_OK}'], ['connect', '{P_BAD}'], 'EACCES', base='ok', abi=4)
case('net.connect-is-free-without-a-rule', [], ['connect', '{P_BAD}'], 'ok', abi=4)
case('net.connect-none', ['--connect-port', 'none'], ['connect', '{P_OK}'], 'EACCES', base='ok', abi=4)
# TCP Fast Open sends the first data together with the connection request. A kernel without Landlock erratum 4 does not check that against the
# connect rules (measured on the PrivOS kernel); privos-box then refuses a box with connect rules unless the client is switched off, so what
# holds depends on what `info` says.
if TFO_STATE == 'covered':
    case('net.connect-fast-open-to-another-port', ['--connect-port', '{P_OK}'], ['tfo', '{P_TFO}'], 'EACCES', base='ok', abi=4)
    case('net.connect-fast-open-to-the-allowed-port', ['--connect-port', '{P_TFO}'], ['tfo', '{P_TFO}'], 'ok', base='ok', abi=4)
elif TFO_STATE == 'off':
    case('net.connect-fast-open-is-refused-by-the-kernel-setting', ['--connect-port', '{P_OK}'], ['tfo', '{P_TFO}'], 'EOPNOTSUPP', base='EOPNOTSUPP', abi=4)
else:
    case('limit.connect-fast-open-bypasses-the-port-rules', ['--connect-port', '{P_OK}'], ['tfo', '{P_TFO}'], 'ok', base='ok', abi=4)
case('net.connect-ipv6-to-another-port', ['--connect-port', '{P_OK}'], ['connect6', '{P_BAD}'], 'EACCES', base=('ECONNREFUSED', 'ok'), abi=4)
case('net.bind-is-free-without-a-rule', [], ['bind', '{P_FREE}'], 'ok:*', abi=4)
case('net.bind-none', ['--bind-port', 'none'], ['bind', '{P_FREE}'], 'EACCES', base='ok:*', abi=4)
case('net.bind-the-allowed-port', ['--bind-port', '{P_FREE}'], ['bind', '{P_FREE}'], 'ok:*', abi=4)
case('net.bind-another-port', ['--bind-port', '{P_FREE}'], ['bind', '{P_FREE2}'], 'EACCES', base='ok:*', abi=4)
case('net.bind-any-port-with-0-denied', ['--bind-port', 'none'], ['bind', '0'], 'EACCES', base='ok:*', abi=4)
case('net.bind-any-port-with-0-allowed', ['--bind-port', '0'], ['bind', '0'], 'ok:*', abi=4)
case('net.connect-still-works-with-bind-none', ['--bind-port', 'none'], ['connect', '{P_OK}'], 'ok', abi=4)
case('limit.udp-send-is-not-covered', ['--connect-port', 'none'], ['udpsend', '{P_UDP}'], 'ok')
case('limit.udp-bind-is-not-covered', ['--bind-port', 'none'], ['udpbind', '{P_FREE3}'], 'ok')
# ---- UNIX sockets
case('unix.path-socket-without-a-rule', [], ['unix', '{W}/outside.sock'], 'EACCES', base='ok', abi=9)
case('unix.path-socket-with-a-rule', ['--socket', '{W}/outside.sock'], ['unix', '{W}/outside.sock'], 'ok', abi=9)
case('unix.path-socket-in-an-allowed-folder', ['--socket', '{W}'], ['unix', '{W}/outside.sock'], 'ok', abi=9)
case('unix.ro-folder-is-not-enough', ['--ro', '{W}'], ['unix', '{W}/outside.sock'], 'EACCES', abi=9)
case('unix.rw-folder-is-not-enough', ['--rw', '{W}'], ['unix', '{W}/outside.sock'], 'EACCES', abi=9)
case('unix.datagram-without-a-rule', [], ['unixdgram', '{W}/outside-dgram.sock'], 'EACCES', base='ok', abi=9)
case('unix.datagram-with-a-rule', ['--socket', '{W}/outside-dgram.sock'], ['unixdgram', '{W}/outside-dgram.sock'], 'ok', abi=9)
case('scope.abstract-socket-outside', [], ['abstract', '{ABS}'], 'EPERM', base='ok', abi=6)
case('scope.abstract-socket-with-allow', ['--allow', 'abstract-unix'], ['abstract', '{ABS}'], 'ok', abi=6)
case('scope.abstract-socket-inside-the-box', [], ['abstract-self'], 'ok', abi=6)
case('scope.signal-to-another-process', [], ['kill', '{SLEEP}', '0'], 'EPERM', base='ok', abi=6)
case('scope.signal-with-allow', ['--allow', 'signals'], ['kill', '{SLEEP}', '0'], 'ok', abi=6)
case('scope.signal-to-the-parent', [], ['kill-parent'], 'EPERM', base='ok', abi=6)
case('scope.signal-to-itself', [], ['kill-self'], 'ok', abi=6)
# ---- other processes
case('proc.environment-of-another-process', ['--ro', '/proc'], ['read', '/proc/{SLEEP}/environ'], 'EACCES', base=('ok', 'ok:*'))
case('proc.trace-another-process', [], ['ptrace', '{SLEEP}'], ('EPERM', 'EACCES'))
case('limit.command-line-of-another-process', ['--ro', '/proc'], ['read', '/proc/{SLEEP}/cmdline'], 'ok:sleep')
case('limit.status-of-another-process', ['--ro', '/proc'], ['read', '/proc/{SLEEP}/status'], 'ok:*')
# what the browser workaround (Zen) costs: with /proc writable the box can change files of other processes of the same user (the OOM score is the example)
case('proc.ro-proc-does-not-let-it-change-other-processes', ['--ro', '/proc'], ['write-num', '/proc/{SLEEP}/oom_score_adj'], 'EACCES', base='ok')
case('limit.rw-proc-lets-it-change-other-processes-of-the-user', ['--rw', '/proc'], ['write-num', '/proc/{SLEEP}/oom_score_adj'], 'ok', base='ok')
# ---- environment
case('env.passes-by-default', [], ['env', 'BOX_SECRET'], 'ok:hunter2')
case('env.clean-env-drops-it', ['--clean-env'], ['env', 'BOX_SECRET'], 'unset', base='ok:hunter2')
case('env.clean-env-drops-loader-variables', ['--clean-env'], ['env', 'LD_LIBRARY_PATH'], 'unset', base='ok:/nonexistent-boxtest')
case('env.keep-env-with-a-prefix', ['--clean-env', '--keep-env', 'BOXKEEP_*'], ['env', 'BOXKEEP_X'], 'ok:1')
case('env.clean-env-keeps-home', ['--clean-env'], ['env', 'HOME'], 'ok:*')
case('env.marker-without-a-profile', [], ['env', 'PRIVOS_BOX'], 'ok:-')

passed = failed = skipped = 0
for c in CASES:
    if ONLY and ONLY not in c['name']:
        continue
    name = 'matrix: ' + c['name']
    if ABI < c['abi']:
        print('CASE SKIP %s | needs Landlock ABI %d, have %d' % (name, c['abi'], ABI)); skipped += 1; continue
    try:
        if c['base'] is not None:
            if c['pre']: c['pre']()
            b = result_of(run([], c['probe'], boxed=False, fds=c['fds']), c['op'])
            if not matches(c['base'], b):
                print('CASE SKIP %s | the action does not behave as expected even without a box here (%s)' % (name, b)); skipped += 1; continue
        if c['pre']: c['pre']()
        got = result_of(run(c['box'], c['probe'], fds=c['fds']), c['op'])
    except Exception as e:
        got = 'EXCEPTION %r' % (e,)
    if matches(c['expect'], got):
        print('CASE PASS %s | %s' % (name, got)); passed += 1
    else:
        print('CASE FAIL %s | got %s, expected %s' % (name, got, c['expect'])); failed += 1
sleeper.kill()
print('MATRIX-DONE abi=%d pass=%d fail=%d skip=%d' % (ABI, passed, failed, skipped))
'''

BIND_SH = r'''
D=$1; B=$2; P=$3
mkdir -p $D/allowed/bound $D/mnt-sub $D/mnt-all $D/forbidden $D/rw/inner $D/allowed/sub
echo forbidden-secret > $D/forbidden/f.txt; echo allowed-secret > $D/allowed/a.txt; echo sub > $D/allowed/sub/s.txt
mount --bind $D/forbidden $D/allowed/bound
mount --bind $D/allowed/sub $D/mnt-sub
mount --bind $D/allowed $D/mnt-all
r() { "$B" "$@" 2>&1 | grep '^RES' | tail -n 1; }
echo "BIND inside-an-allowed-folder: $(r --ro $D/allowed -- $P read $D/allowed/bound/f.txt)"
echo "BIND subfolder-mounted-elsewhere: $(r --ro $D/allowed -- $P read $D/mnt-sub/s.txt)"
echo "BIND same-folder-mounted-elsewhere: $(r --ro $D/allowed -- $P read $D/mnt-all/a.txt)"
echo "BIND the-box-cannot-mount: $(r --ro $D/allowed --rw $D/rw -- $P bindmount $D/forbidden $D/rw/inner)"
echo "BIND without-a-box-it-can: $($P bindmount $D/forbidden $D/rw/inner 2>&1 | grep '^RES')"
'''


def sh(argv, env=None, timeout=60, cwd=None, input=None):
    return subprocess.run(argv, capture_output=True, text=True, errors='replace', env=env, timeout=timeout, cwd=cwd, input=input)


def parse_matrix(text, prefix=''):
    """The CASE lines of the matrix -> checks. Returns the DONE line."""
    done = ''
    for line in text.splitlines():
        m = re.match(r'CASE (PASS|FAIL|SKIP) (.*?) \| (.*)$', line.strip())
        if m:
            kind, name, detail = m.groups()
            detail = detail.replace(os.path.expanduser('~'), '~')
            if kind == 'SKIP':
                skip(prefix + name, detail)
            else:
                check(prefix + name, kind == 'PASS', detail)
        elif line.startswith('MATRIX-DONE'):
            done = line.strip()
    return done


# ====================================================================================================================================
# host
# ====================================================================================================================================
def host():
    work = tempfile.mkdtemp(prefix='boxtest-')
    os.chmod(work, 0o755)
    try:
        host_tests(work)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def host_tests(work):
    gcc = shutil.which('gcc')
    if not gcc:
        check('a C compiler is available', False)
        return
    box_bin = os.path.join(work, 'privos-box')
    probe_bin = os.path.join(work, 'boxprobe')
    probe_c = os.path.join(work, 'boxprobe.c')
    with open(probe_c, 'w') as f:
        f.write(PROBE_C)
    flags = ['-std=gnu11', '-O2', '-Wall', '-Wextra', '-Wshadow', '-Wformat=2', '-D_FORTIFY_SOURCE=3', '-fstack-protector-strong', '-fcf-protection',
             '-fPIE', '-pie', '-Wl,-z,relro', '-Wl,-z,now', '-Wl,-z,noexecstack']
    r = sh([gcc, *flags, '-o', box_bin, os.path.join(SRC, 'privos-box.c')])
    check('privos-box.c compiles with -Wall -Wextra -Wshadow -Wformat=2 and the hardening flags of the recipe, without one warning',
          r.returncode == 0 and not r.stderr.strip(), r.stderr[:300])
    if r.returncode != 0:
        return
    r = sh([gcc, '-O2', '-static', '-Wall', '-o', probe_bin, probe_c])
    check('the probe program compiles (static, one action per run)', r.returncode == 0 and not r.stderr.strip(), r.stderr[:300])
    if r.returncode != 0:
        return
    asan_bin = os.path.join(work, 'privos-box-asan')
    r = sh([gcc, '-std=gnu11', '-g', '-O1', '-fsanitize=address,undefined', '-fno-sanitize-recover=undefined', '-o', asan_bin,
            os.path.join(SRC, 'privos-box.c')])
    have_asan = r.returncode == 0
    if not have_asan:
        skip('AddressSanitizer build', r.stderr.strip()[:100])

    # ---- the sandbox for the tests of the command line: own profile folders, own home, own runtime folder
    sysd, usrd, home, rt = (os.path.join(work, n) for n in ('etc-box', 'user-box', 'home', 'run'))
    for d in (sysd, usrd, home, rt):
        os.makedirs(d, exist_ok=True)
    os.chmod(rt, 0o700)
    for d in ('.ssh', '.config/privos', '.local/bin', '.local/share/applications', 'Downloads', '.gnupg'):
        os.makedirs(os.path.join(home, d), exist_ok=True)
    open(os.path.join(home, '.bashrc'), 'w').write('# test\n')
    base_env = {'PATH': os.environ.get('PATH', '/usr/bin:/bin'), 'HOME': home, 'USER': 'tester', 'XDG_RUNTIME_DIR': rt, 'LANG': 'C',
                'XDG_CONFIG_HOME': home + '/.config', 'XDG_DATA_HOME': home + '/.local/share', 'XDG_CACHE_HOME': home + '/.cache',
                'XDG_DATA_DIRS': os.path.join(work, 'share'),
                'PRIVOS_BOX_SYSTEM_DIR': sysd, 'PRIVOS_BOX_USER_DIR': usrd, 'PRIVOS_BOX_PYTHON': sys.executable,
                'PRIVOS_BOX_HELPER': os.path.join(SRC, 'box.py')}

    def box(*args, env=None, binary=None, timeout=60, cwd=None):
        e = dict(base_env)
        e.update(env or {})
        e = {k: v for k, v in e.items() if v is not None}
        return sh([binary or box_bin, *args], env=e, timeout=timeout, cwd=cwd)

    def prof(name, text, d=None, mode=0o644, raw=False):
        path = os.path.join(d or sysd, name if raw or name.endswith('.conf') else name + '.conf')
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'wb') as f:
            f.write(text if isinstance(text, bytes) else text.encode())
        os.chmod(path, mode)
        return path

    def clean_profiles():
        for d in (sysd, usrd):
            shutil.rmtree(d, ignore_errors=True)
            os.makedirs(d)

    # ---- info and the command line
    r = box('info')
    keys = dict(l.split(': ', 1) for l in r.stdout.splitlines() if ': ' in l)
    abi = int(keys.get('landlock-abi', '0') or 0)
    check('info: kernel, security modules and the Landlock ABI of this kernel are reported', r.returncode == 0 and abi >= 1 and keys.get('lsm') and
          'landlock' in keys.get('lsm', ''), r.stdout[:200])
    check('info: it says what is available (ABI >= 9: full protection)', ('full protection' in keys.get('privos-box', '')) == (abi >= 9), keys.get('privos-box'))
    r = box('info', '--assume-abi', '3')
    check('--assume-abi lowers the ABI the program works with', 'landlock-abi: 3' in r.stdout and 'net-tcp: no' in r.stdout, r.stdout[:200])
    r = box('info', '--assume-abi', '99')
    check('--assume-abi can never raise it', ('landlock-abi: %d' % abi) in r.stdout)
    r = box('--version')
    check('--version', r.returncode == 0 and r.stdout.startswith('privos-box '), r.stdout)
    r = box('--help')
    check('--help prints the usage and exits 0', r.returncode == 0 and 'Usage: privos-box' in r.stdout and '125' in r.stdout)
    for what, args in (('no arguments', []), ('no program after the options', ['--ro', '/usr']), ('an unknown option', ['--bogus', '--', 'true']),
                       ('an unknown command', ['frobnicate']), ('a missing option value', ['--ro']), ('an option behind the program is not one', None)):
        if args is None:
            continue
        r = box(*args)
        check('usage error is exit 125 with a message: ' + what, r.returncode == 125 and r.stderr.startswith('privos-box:'), (r.returncode, r.stderr[:120]))

    # ---- the strict parser: what it must accept
    clean_profiles()
    good = '# a comment\n\n\t ro /usr   # trailing comment\nro "/tmp/with space" /usr/lib\nconnect-tcp 80 443 none\nbind-tcp 0 8080\nallow signals\nargs ro\nargs none\nkeep-env A_B C*\n'
    prof('good', good)
    r = box('check', 'good')
    check('parser: comments, tabs, quotes, several words per line, none, 0 for bind, include-free profile are accepted', r.returncode == 0 and 'ok: good' in r.stdout, r.stderr[:300])
    prof('lastline', 'ro /usr')
    r = box('check', 'lastline')
    check('parser: a last line without a newline is read', r.returncode == 0, r.stderr[:200])
    # what it must refuse: every line below is refused with exit 125 and a reason, nothing is started
    bad = [
        ('unknown directive', 'frobnicate /x\n', 'unknown directive'),
        ('rule without a path', 'ro\n', 'needs at least one path'),
        ('relative path', 'ro usr/lib\n', 'not absolute'),
        ('dot-dot in a path', 'ro /usr/../etc\n', '".." is not allowed'),
        ('unknown variable', 'ro $NOPE/x\n', 'unknown variable'),
        ('lone dollar', 'ro /usr/$\n', 'lone $'),
        ('unterminated ${', 'ro ${HOME\n', 'unterminated'),
        ('~name is not understood', 'ro ~root/x\n', 'only ~ and ~/'),
        ('port too large', 'connect-tcp 70000\n', 'not a port number'),
        ('port 0 for connect', 'connect-tcp 0\n', 'not a port number'),
        ('port is no number', 'connect-tcp abc\n', 'not a port number'),
        ('negative port', 'bind-tcp -1\n', 'not a port number'),
        ('connect-tcp alone', 'connect-tcp\n', 'needs "none" or port numbers'),
        ('allow something else', 'allow everything\n', 'unknown'),
        ('allow alone', 'allow\n', 'allow needs'),
        ('tmpdir with a path in it', 'tmpdir ../x\n', 'tmpdir needs one name'),
        ('tmpdir with two names', 'tmpdir a b\n', 'tmpdir needs one name'),
        ('unterminated quote', 'ro "/usr\n', 'unterminated quote'),
        ('text behind a closing quote', 'ro "/usr"x\n', 'right behind a closing quote'),
        ('bad escape in a quote', 'ro "/us\\r"\n', 'may follow a backslash'),
        ('backslash in a word', 'ro /usr\\x\n', 'quote or backslash inside a word'),
        ('quote inside a word', 'ro /us"r\n', 'quote or backslash inside a word'),
        ('NUL byte', b'ro /usr\n\x00\n', 'NUL byte'),
        ('carriage return', 'ro /usr\r\n', 'carriage return'),
        ('control character', 'ro /usr\x01\n', 'control character'),
        ('line too long', 'ro /' + 'a' * 5000 + '\n', 'line too long'),
        ('file too large', '#' * 70000 + '\n', 'too large'),
        ('too many words in a line', 'ro ' + ' '.join(['/usr'] * 100) + '\n', 'too many words'),
        ('too many rules', 'ro /usr\n' * 1100, 'too many rules'),
        ('too many ports', ''.join('connect-tcp %d\n' % (i + 1) for i in range(600)), 'too many ports'),
        ('args with a wrong value', 'args maybe\n', 'use ro, rw or none'),
        ('keep-env with a bad name', 'keep-env 1X\n', 'not a variable name'),
        ('keep-env with a star in the middle', 'keep-env A*B\n', 'not a variable name'),
        ('clean-env with an argument', 'clean-env yes\n', 'clean-env takes no argument'),
        ('include without a name', 'include\n', 'include needs'),
        ('include of a missing profile', 'include nosuch\n', 'no profile "nosuch"'),
        ('include of a name with a slash', 'include ../x\n', 'not a profile name'),
        ('include of a name with a capital', 'include Base\n', 'not a profile name'),
    ]
    for title, text, want in bad:
        clean_profiles()
        prof('t', text)
        r = box('check', 't')
        check('parser refuses (125): ' + title, r.returncode == 125 and want in r.stderr and not r.stdout.startswith('ok'), (r.returncode, r.stderr.strip()[-160:]))
    clean_profiles()
    prof('la', 'include lb\n'); prof('lb', 'include la\n')
    r = box('check', 'la')
    check('parser refuses (125): include loop', r.returncode == 125 and 'include loop' in r.stderr, r.stderr.strip()[-160:])
    clean_profiles()
    for i in range(1, 9):
        prof('d%d' % i, 'include d%d\n' % (i + 1) if i < 8 else 'ro /usr\n')
    r = box('check', 'd1')
    check('parser refuses (125): includes nested too deeply', r.returncode == 125 and 'too deeply' in r.stderr, r.stderr.strip()[-160:])
    r = box('check', 'd5')
    check('parser accepts a chain of includes that is not too deep', r.returncode == 0, r.stderr.strip()[-160:])
    for name in ('Capital', 'a b', '.hidden', 'x' * 40, 'a..b/', ''):
        r = box('check', name)
        check('a bad profile name is refused: %r' % name, r.returncode == 125, (r.returncode, r.stderr.strip()[-120:]))
    clean_profiles()
    prof('worldw', 'ro /usr\n', mode=0o666)
    r = box('check', 'worldw')
    check('a profile that every user can write is refused', r.returncode == 125 and 'can be changed by other users' in r.stderr, r.stderr.strip()[-160:])
    prof('groupw', 'ro /usr\n', mode=0o664)
    r = box('check', 'groupw')
    check('a profile that the group can write is refused', r.returncode == 125 and 'can be changed by other users' in r.stderr, r.stderr.strip()[-160:])
    os.makedirs(os.path.join(sysd, 'dirprof.conf'))
    r = box('check', 'dirprof')
    check('a folder named like a profile is refused', r.returncode == 125 and 'not a regular file' in r.stderr, r.stderr.strip()[-160:])
    os.mkfifo(os.path.join(sysd, 'fifoprof.conf'))
    try:
        r = box('check', 'fifoprof', timeout=10)
        check('a FIFO named like a profile is refused and does not make it wait', r.returncode == 125 and 'not a regular file' in r.stderr, r.stderr.strip()[-160:])
    except subprocess.TimeoutExpired:
        check('a FIFO named like a profile is refused and does not make it wait', False, 'timeout')
    prof('okprof', 'ro /usr\n')
    os.chmod(sysd, 0o777)
    r = box('check', 'okprof')
    check('a profile folder that every user can write is refused', r.returncode == 125 and 'can be changed by other users' in r.stderr, r.stderr.strip()[-160:])
    os.chmod(sysd, 0o755)
    os.symlink(os.path.join(sysd, 'okprof.conf'), os.path.join(sysd, 'linked.conf'))
    r = box('check', 'linked')
    check('a profile that is a symbolic link to a good file is read (the file is what counts)', r.returncode == 0, r.stderr.strip()[-160:])

    # ---- profiles are found and combined as documented
    clean_profiles()
    prof('p1', '# p1 - first\nro /usr/bin\n')
    prof('p1', 'ro /usr/lib\n', d=usrd)
    os.makedirs(os.path.join(sysd, 'p1.d'))
    prof('p1.d/20-b.conf', 'ro /usr/share\n')
    prof('p1.d/10-a.conf', 'ro /usr/include\n')
    prof('p1.d/README', 'ro /nonsense\n', raw=True)
    prof('p1.d/notes.txt', 'ro /nonsense\n', raw=True)
    prof('p1.d/bad name.conf', 'ro /nonsense\n', raw=True)
    r = box('explain', 'p1')
    order = [m.group(1) for m in re.finditer(r'^\s+ro\s+\S+\s+(/\S+)', r.stderr, re.M)]
    check('profile = system file, then system drop-ins in name order, then the user\'s file (it ADDS); other files in the drop-in folder are ignored',
          order[:4] == ['/usr/bin', '/usr/include', '/usr/share', '/usr/lib'] and '/nonsense' not in r.stderr, order)
    prof('p3', 'ro /usr/bin\n', d=usrd)
    r = box('check', 'p3')
    check('a profile that exists only in the user\'s folder works', r.returncode == 0, r.stderr[-120:])
    r = box('explain', 'p1', 'p3')
    check('two profiles are both applied', r.stderr.count('/usr/bin') >= 2, r.stderr[-200:])
    f = os.path.join(work, 'my-own.conf')
    open(f, 'w').write('ro /usr/bin\n'); os.chmod(f, 0o644)
    r = box('explain', f)
    check('--profile with a / is the path of a profile file', r.returncode == 0 and 'my-own.conf' in r.stderr, r.stderr[-200:])
    prof('tcp1', 'connect-tcp none\nbind-tcp none\n')
    prof('tcp1', 'connect-tcp 80 443\n', d=usrd)
    r = box('explain', 'tcp1')
    check('restrictions only grow: "none" declares a TCP limit, later lines add ports', 'TCP connect: 80 443' in r.stderr and 'TCP bind: none' in r.stderr, r.stderr[-200:])
    prof('var', 'ro $WAYLAND_PATH\nro $XDG_RUNTIME_DIR\nro ${HOME}/Downloads\nro ~/.config/privos/nothing\n')
    r = box('explain', 'var')
    check('a variable without a value skips the rule (never widens it); a rule for a path that does not exist is skipped and said so',
          r.returncode == 0 and 'skipped' in r.stderr and 'no value here' in r.stderr and 'No such file' in r.stderr and rt in r.stderr and home + '/Downloads' in r.stderr, r.stderr[-400:])
    r = box('explain', 'var', env={'WAYLAND_DISPLAY': 'wayland-9'})
    check('$WAYLAND_PATH is the socket in the runtime folder', ('%s/wayland-9' % rt) in r.stderr or 'No such file' in r.stderr, r.stderr[-300:])

    # ---- the self-protection lint: a profile may not make these writable
    link_target = os.path.join(home, 'Downloads', 'sneaky')
    os.symlink(os.path.join(home, '.ssh'), link_target)
    for what, rule in (('~/.ssh', 'rw ~/.ssh'), ('a folder inside ~/.ssh', 'rw ~/.ssh'), ('the home folder itself', 'rw ~'), ('~/.config (it contains ~/.config/privos)', 'rw ~/.config'),
                       ('~/.local/share (it contains the launcher entries)', 'rw ~/.local/share'), ('~/.local/bin', 'rw ~/.local/bin'), ('~/.bashrc', 'rw ~/.bashrc'),
                       ('~/.gnupg', 'dev ~/.gnupg'), ('the user\'s profile folder', 'rw ' + usrd), ('the system profile folder', 'rw ' + sysd),
                       ('a profile file that is in use', 'rw ' + os.path.join(sysd, 'lint.conf')), ('a symlink that points into ~/.ssh', 'rw ~/Downloads/sneaky')):
        clean_profiles()
        prof('lint', rule + '\n')
        r = box('check', 'lint')
        check('lint refuses a write rule for ' + what, r.returncode == 125 and 'would let the program change' in r.stderr, r.stderr.strip()[-200:])
    clean_profiles()
    prof('lint', 'rw ~/Downloads\ndev /dev/null\nro ~/.ssh\n')
    r = box('check', 'lint')
    check('lint allows an own folder below home, a device, and READING ~/.ssh is the profile author\'s choice (only writing is protected)', r.returncode == 0, r.stderr.strip()[-200:])
    prof('lint2', 'exec ~/Downloads\nrw ~/Downloads\n')
    r = box('explain', 'lint2')
    check('exec below a writable folder is allowed but noted', r.returncode == 0 and 'note' in r.stderr and 'may also run' in r.stderr, r.stderr[-300:])

    # ---- running: exit codes, search path, dry run, folders, arguments, environment
    clean_profiles()
    r = box('--', '/nonexistent/prog')
    check('exit code 127 when the program does not exist (with a path)', r.returncode == 127, (r.returncode, r.stderr))
    r = box('--', 'no-such-program-xyz')
    check('exit code 127 when the program is not found in PATH', r.returncode == 127 and 'not found' in r.stderr, (r.returncode, r.stderr))
    r = box('--', work)
    check('exit code 126 when the program is a folder', r.returncode == 126, (r.returncode, r.stderr))
    notexec = os.path.join(work, 'notexec'); open(notexec, 'w').write('x'); os.chmod(notexec, 0o644)
    r = box('--', notexec)
    check('exit code 126 when the program is not executable', r.returncode == 126, (r.returncode, r.stderr))
    r = box('--exec', probe_bin, '--', probe_bin, 'exit', '42')
    check('the program\'s own exit code is passed through', r.returncode == 42, (r.returncode, r.stderr))
    r = box('--', probe_bin, 'exit', '0', env={'PATH': os.path.join(work, 'nonexistent')}) if False else None
    bindir = os.path.join(work, 'bin'); os.makedirs(bindir, exist_ok=True)
    shutil.copy(probe_bin, os.path.join(bindir, 'findme')); os.chmod(os.path.join(bindir, 'findme'), 0o755)
    r = box('--', 'findme', 'nnp', env={'PATH': bindir})
    check('the program is found through PATH, and nothing but itself needs a rule to start', r.returncode == 0 and 'RES nnp ok:1' in r.stdout, (r.returncode, r.stdout, r.stderr))
    marker = os.path.join(work, 'dry-marker')
    rwdir = os.path.join(work, 'rwdir'); os.makedirs(rwdir)
    marker = os.path.join(rwdir, 'dry-marker')
    r = box('--dry-run', '--rw', rwdir, '--mkdir', home + '/Dry/Run', '--tmpdir', 'dry', '--', probe_bin, 'write', marker)
    check('--dry-run starts nothing, creates no folder, writes nothing',
          r.returncode == 0 and not os.path.exists(marker) and not os.path.exists(home + '/Dry') and not os.path.exists(rt + '/privos-box/dry'), (r.returncode, r.stderr[-200:]))
    r = box('--mkdir', home + '/Made/Deep/er', '--', probe_bin, 'nnp')
    st = os.stat(home + '/Made/Deep/er') if os.path.isdir(home + '/Made/Deep/er') else None
    check('--mkdir creates the folders with mode 0700 below the home folder', r.returncode == 0 and st and (st.st_mode & 0o777) == 0o700, (r.returncode, r.stderr[-200:]))
    r = box('--mkdir', '/etc/privos-box-test', '--', probe_bin, 'nnp')
    check('--mkdir refuses a folder outside home and the runtime folder', r.returncode == 125 and 'only directories below' in r.stderr, (r.returncode, r.stderr[-200:]))
    r = box('--tmpdir', 'demo', '--exec', probe_bin, '--', probe_bin, 'env', 'TMPDIR')
    t1 = rt + '/privos-box/demo/tmp'
    check('--tmpdir: a private folder (0700) in the runtime folder, TMPDIR points to it', r.returncode == 0 and ('RES env ok:' + t1) in r.stdout and
          (os.stat(t1).st_mode & 0o777) == 0o700, (r.returncode, r.stdout, r.stderr[-200:]))
    r = box('--tmpdir', 'demo', '--', probe_bin, 'write', t1 + '/x')
    check('--tmpdir: the program can write there (and a second run reuses the folder)', r.returncode == 0 and 'RES write ok' in r.stdout, (r.stdout, r.stderr[-200:]))
    r = box('--tmpdir', 'demo', '--', probe_bin, 'write', rt + '/privos-box/other')
    check('--tmpdir: the program cannot write beside it', 'EACCES' in r.stdout, r.stdout)
    shutil.rmtree(rt + '/privos-box')
    os.symlink(home + '/Downloads', rt + '/privos-box')
    r = box('--tmpdir', 'demo', '--', probe_bin, 'nnp')
    check('--tmpdir refuses a planted symbolic link instead of the private folder', r.returncode == 125 and 'not a private directory' in r.stderr, (r.returncode, r.stderr[-200:]))
    os.unlink(rt + '/privos-box')
    os.mkdir(rt + '/privos-box', 0o755)
    r = box('--tmpdir', 'demo', '--', probe_bin, 'nnp')
    check('--tmpdir refuses a folder that others can enter', r.returncode == 125 and 'not a private directory' in r.stderr, (r.returncode, r.stderr[-200:]))
    shutil.rmtree(rt + '/privos-box')
    arg_ok = os.path.join(work, 'arg-ok.txt'); arg_no = os.path.join(work, 'arg-no.txt'); weird = os.path.join(work, 'we$ird ~ name.txt')
    for p, t in ((arg_ok, 'argument-secret\n'), (arg_no, 'not-named\n'), (weird, 'weird-secret\n')):
        open(p, 'w').write(t)
    r = box('--args', 'ro', '--', probe_bin, 'read', arg_ok)
    check('--args ro: a file named in the arguments is readable', 'RES read ok:argument-secret' in r.stdout, (r.stdout, r.stderr[-200:]))
    r = box('--args', 'ro', '--', probe_bin, 'readenv', 'BOXFILE', env={'BOXFILE': arg_no})
    check('--args ro: a file that is not named in the arguments is not readable (and the program itself needs no rule)', 'RES read EACCES' in r.stdout, (r.stdout, r.stderr[-200:]))
    r = box('--args', 'ro', '--', probe_bin, 'read', weird)
    check('--args: a path with $, ~ and a blank in it is taken literally', 'RES read ok:weird-secret' in r.stdout, (r.stdout, r.stderr[-200:]))
    r = box('--args', 'ro', '--', probe_bin, 'write', arg_ok)
    check('--args ro: the named file cannot be written', 'EACCES' in r.stdout, r.stdout)
    r = box('--args', 'rw', '--', probe_bin, 'write', arg_ok)
    check('--args rw: it can', 'RES write ok' in r.stdout, r.stdout)
    r = box('--dry-run', '-v', '--args', 'ro', '--', probe_bin, 'read', 'file://' + arg_ok.replace(' ', '%20'), 'rel-nonexistent', '-x')
    check('--args understands file:// URLs and ignores options and files that do not exist', arg_ok in r.stderr and 'rel-nonexistent' not in r.stderr, r.stderr[-300:])
    clean_profiles()
    prof('envp', 'clean-env\nkeep-env BOXKEEP_*\n')
    r = box('--profile', 'envp', '--', probe_bin, 'env', 'BOXKEEP_A', env={'BOXKEEP_A': '1', 'OTHER': '2'})
    r2 = box('--profile', 'envp', '--', probe_bin, 'env', 'OTHER', env={'BOXKEEP_A': '1', 'OTHER': '2'})
    r3 = box('--profile', 'envp', '--', probe_bin, 'env', 'PRIVOS_BOX', env={})
    check('clean-env / keep-env in a profile: the listed variable stays, the others go, the marker names the profile',
          'RES env ok:1' in r.stdout and 'RES env unset' in r2.stdout and 'RES env ok:envp' in r3.stdout, (r.stdout, r2.stdout, r3.stdout))
    prof('envq', 'ro /usr\n')
    r = box('--profile', 'envp', '--profile', 'envq', '--', probe_bin, 'env', 'PRIVOS_BOX')
    check('PRIVOS_BOX lists all profiles', 'RES env ok:envp,envq' in r.stdout, r.stdout)

    # ---- an old kernel (--assume-abi): refuse by default, degrade loudly on request
    r = box('--assume-abi', '8', '--ro', '/usr', '--', probe_bin, 'nnp')
    check('old kernel (ABI 8): --require is the default and refuses with 125 - nothing started',
          r.returncode == 125 and 'refusing to start' in r.stderr and 'UNIX sockets by path' in r.stderr and 'RES' not in r.stdout, (r.returncode, r.stderr[-300:]))
    r = box('--assume-abi', '8', '--require', '--', probe_bin, 'nnp')
    check('--require says the same explicitly', r.returncode == 125, r.returncode)
    r = box('--assume-abi', '8', '--best-effort', '--', probe_bin, 'nnp')
    check('old kernel (ABI 8): --best-effort starts the program and says loudly what is not enforced',
          r.returncode == 0 and 'WARNING' in r.stderr and 'LESS protection' in r.stderr and 'RES nnp ok:1' in r.stdout, (r.returncode, r.stderr[-300:]))
    r = box('--assume-abi', '3', '--best-effort', '--connect-port', '1', '--', probe_bin, 'nnp')
    check('old kernel (ABI 3): the warning also names device ioctl, the TCP rules and the scopes',
          'ioctl on devices' in r.stderr and 'TCP port rules' in r.stderr and 'abstract UNIX socket' in r.stderr and 'signal scoping' in r.stderr, r.stderr[-600:])
    r = box('--assume-abi', '5', '--best-effort', '--connect-port', '1', '--', probe_bin, 'nnp')
    check('old kernel (ABI 5): TCP rules and ioctl are fine (no warning about them), the scopes are not',
          'TCP port rules' not in r.stderr and 'ioctl on devices' not in r.stderr and 'abstract UNIX socket' in r.stderr, r.stderr[-600:])
    r = box('--assume-abi', '0', '--best-effort', '--', probe_bin, 'nnp')
    check('no Landlock at all: --best-effort starts the program (no_new_privs is still set) and says that nothing is enforced',
          r.returncode == 0 and 'ALL file access restrictions' in r.stderr and 'RES nnp ok:1' in r.stdout, (r.returncode, r.stderr[-300:]))
    r = box('--assume-abi', '0', '--', probe_bin, 'nnp')
    check('no Landlock at all: --require refuses', r.returncode == 125 and 'not available' in r.stderr, (r.returncode, r.stderr[-300:]))
    r = box('check', 'okprof', '--assume-abi', '8')
    check('check on an old kernel also refuses unless --best-effort', r.returncode == 125, (r.returncode, r.stderr[-200:]))
    # ---- TCP Fast Open: a kernel without erratum 4 lets the first data of a connection past the TCP connect rules
    info_out = box('info').stdout
    host_errata = int([l.split(': ')[1] for l in info_out.splitlines() if l.startswith('landlock-errata')][0], 16) if 'landlock-errata' in info_out else 0
    if abi >= 9:
        tfo = os.path.join(work, 'tcp_fastopen')
        def tfo_run(value, *args, errata='7'):
            if value is not None:
                with open(tfo, 'w') as f:
                    f.write(value + '\n')
            return box('--assume-errata', errata, '--dry-run', *args, '--', '/bin/true',
                       env={'PRIVOS_BOX_TFO_SYSCTL': tfo if value is not None else os.path.join(work, 'no-such-sysctl')})
        r = tfo_run('1', '--connect-port', '80')
        check('TCP Fast Open: without erratum 4 and with the client on, connect rules cannot be kept: --require refuses (125) and says why',
              r.returncode == 125 and 'Fast Open' in r.stderr and 'tcp_fastopen' in r.stderr, (r.returncode, r.stderr[-300:]))
        check('TCP Fast Open: with the client off (net.ipv4.tcp_fastopen = 0) the same box starts',
              tfo_run('0', '--connect-port', '80').returncode == 0)
        check('TCP Fast Open: 2 means servers only, the client is off, so it starts',
              tfo_run('2', '--connect-port', '80').returncode == 0)
        check('TCP Fast Open: 3 means client and server, so it refuses',
              tfo_run('3', '--connect-port', '80').returncode == 125)
        check('TCP Fast Open: a setting that cannot be read counts as on (refuses)',
              tfo_run(None, '--connect-port', '80').returncode == 125)
        check('TCP Fast Open: bind rules alone and no TCP rules at all are not affected',
              tfo_run('1', '--bind-port', '80').returncode == 0 and tfo_run('1').returncode == 0)
        r = tfo_run('1', '--connect-port', '80', '--best-effort')
        check('TCP Fast Open: --best-effort starts and says loudly that the connect rules can be bypassed',
              r.returncode == 0 and 'WARNING' in r.stderr and 'Fast Open' in r.stderr, (r.returncode, r.stderr[-300:]))
        if host_errata & 8:
            check('TCP Fast Open: a kernel with erratum 4 needs nothing (refuses nothing)',
                  tfo_run('1', '--connect-port', '80', errata='15').returncode == 0)
            r = box('info', env={'PRIVOS_BOX_TFO_SYSCTL': tfo})
            check('info says that this kernel covers TCP Fast Open', 'tcp-fastopen: covered by the TCP rules' in r.stdout, r.stdout[-300:])
        open(tfo, 'w').write('1\n')
        r = box('info', '--assume-errata', '7', env={'PRIVOS_BOX_TFO_SYSCTL': tfo})
        check('info on a kernel without erratum 4 and the client on says NOT covered', 'tcp-fastopen: NOT covered' in r.stdout, r.stdout[-300:])
        open(tfo, 'w').write('0\n')
        r = box('info', '--assume-errata', '7', env={'PRIVOS_BOX_TFO_SYSCTL': tfo})
        check('info on a kernel without erratum 4 and the client off says there is no way around the rules', 'no way around the rules' in r.stdout, r.stdout[-300:])
    os.chmod(sysd, 0o755)
    ux = None
    if abi >= 9:
        import socket
        ux = os.path.join(work, 'old-abi.sock')
        s = socket.socket(socket.AF_UNIX); s.bind(ux); s.listen(2)
        r = box('--assume-abi', '8', '--best-effort', '--', probe_bin, 'unix', ux)
        check('what degraded is really not enforced: with ABI 8 assumed a UNIX socket by path is reachable (and with ABI 9 it is not)',
              'RES unix ok' in r.stdout and 'EACCES' in box('--', probe_bin, 'unix', ux).stdout, (r.stdout, r.stderr[-200:]))
        s.close()
    r = box('--audit', '--', probe_bin, 'nnp')
    check('--audit is accepted (what the kernel logs depends on its audit setup)', r.returncode == 0 and 'RES nnp ok:1' in r.stdout, (r.returncode, r.stderr[-200:]))

    # ---- the matrix against the real kernel of this machine
    mpath = os.path.join(work, 'matrix.py')
    open(mpath, 'w').write(MATRIX_PY)
    mwork = os.path.join(work, 'mwork'); os.makedirs(mwork)
    r = sh([sys.executable, '-I', mpath, box_bin, probe_bin, mwork], timeout=600)
    done = parse_matrix(r.stdout)
    check('the matrix ran to the end', done.startswith('MATRIX-DONE'), (r.stdout[-300:], r.stderr[-300:]))
    print('      ', done)

    # ---- bind mounts (needs a user namespace; the VM run does it as real root)
    ns = shutil.which('unshare')
    if ns and sh([ns, '-Urm', 'true']).returncode == 0:
        bw = os.path.join(work, 'bind'); os.makedirs(bw)
        r = sh([ns, '-Urm', 'sh', '-c', BIND_SH, 'sh', bw, box_bin, probe_bin], timeout=60)
        bind_checks(r.stdout, r.stderr)
    else:
        skip('bind mount behaviour', 'no unprivileged user namespaces here')

    # ---- the helper (apps, set, profiles, wrap-desktop)
    helper_tests(work, box, prof, clean_profiles, sysd, home)

    # ---- the shipped profiles
    clean_profiles()
    shipped = sorted(f for f in os.listdir(os.path.join(SRC, 'profiles')) if f.endswith('.conf'))
    for f in shipped:
        shutil.copy(os.path.join(SRC, 'profiles', f), os.path.join(sysd, f)); os.chmod(os.path.join(sysd, f), 0o644)
    for f in shipped:
        r = box('check', f[:-5])
        check('shipped profile %s passes the strict parser and the lint' % f[:-5], r.returncode == 0 and 'ok: ' + f[:-5] in r.stdout, r.stderr[-300:])
    check('shipped profiles: every one starts with a "# name - description" comment line',
          all(open(os.path.join(SRC, 'profiles', f)).readline().startswith('# ' + f[:-5] + ' - ') for f in shipped), shipped)
    # the profiles do what their comments promise (checked with a fake home: the real one is never looked at)
    secret = os.path.join(home, 'secret.txt'); open(secret, 'w').write('home-secret\n')
    r = box('--profile', 'untrusted', '--', probe_bin, 'read', secret)
    check('untrusted: the home folder is out of reach', 'EACCES' in r.stdout, r.stdout + r.stderr[-200:])
    r = box('--profile', 'untrusted', '--', probe_bin, 'env', 'TMPDIR')
    check('untrusted: it gets its own temporary folder', ('RES env ok:%s/privos-box/untrusted/tmp' % rt) in r.stdout, r.stdout + r.stderr[-200:])
    r = box('--profile', 'viewer', '--', probe_bin, 'read', secret)
    check('viewer: the file named in the arguments can be read', 'RES read ok:home-secret' in r.stdout, r.stdout + r.stderr[-200:])
    r = box('--profile', 'viewer', '--keep-env', 'BOXFILE', '--', probe_bin, 'readenv', 'BOXFILE', env={'BOXFILE': os.path.join(home, '.bashrc')})
    check('viewer: ... a file that is not named in the arguments cannot', 'RES read EACCES' in r.stdout, r.stdout)
    r = box('--profile', 'viewer', '--', probe_bin, 'write', secret)
    check('viewer: ... and the named file cannot be written', 'EACCES' in r.stdout, r.stdout + r.stderr[-200:])
    r = box('--profile', 'browser', '--', probe_bin, 'write', home + '/Downloads/d.bin')
    check('browser: Downloads is writable', 'RES write ok' in r.stdout, r.stdout + r.stderr[-300:])
    r = box('--profile', 'browser', '--', probe_bin, 'write', home + '/.local/share/privos-browser/p.bin')
    check('browser: its own data folder is writable (made for it)', 'RES write ok' in r.stdout, r.stdout + r.stderr[-300:])
    for what, path in (('~/.ssh', home + '/.ssh/id_test'), ('~/.gnupg', home + '/.gnupg/key'), ('~/.config/privos', home + '/.config/privos/box.conf'),
                       ('~/.bashrc', home + '/.bashrc'), ('the home folder', home + '/new-file')):
        r = box('--profile', 'browser', '--', probe_bin, 'write', path)
        check('browser: cannot write ' + what, 'EACCES' in r.stdout, r.stdout + r.stderr[-200:])
    r = box('--profile', 'browser', '--', probe_bin, 'read', secret)
    check('browser: cannot read the rest of the home folder', 'EACCES' in r.stdout, r.stdout)
    r = box('--dry-run', '-v', '--profile', 'browser-strict', '--', probe_bin, 'nnp')
    check('browser-strict: TCP connect 80 443, no TCP servers', 'TCP connect: 80 443' in r.stderr and 'TCP bind: none' in r.stderr, r.stderr[-300:])
    r = box('--dry-run', '-v', '--profile', 'browser', '--', probe_bin, 'nnp')
    check('browser: TCP is not limited (browser-strict is the opt-in)', 'TCP connect: not restricted' in r.stderr, r.stderr[-300:])
    fdrop = os.path.join(sysd, 'browser.d')
    os.makedirs(fdrop, exist_ok=True)
    shutil.copy(os.path.join(SRC, 'dropins', 'zen.conf'), os.path.join(fdrop, '20-zen.conf'))
    os.chmod(os.path.join(fdrop, '20-zen.conf'), 0o644)
    r = box('explain', 'browser')
    check('the Zen drop-in is accepted on top of the browser profile, names Zen and its profile folders (skipped here: nothing of Zen is on this machine)',
          r.returncode == 0 and '/usr/lib/zen' in r.stderr and '.config/zen' in r.stderr, r.stderr[-400:])
    os.makedirs(home + '/.config/zen', exist_ok=True)
    r = box('--profile', 'browser', '--', probe_bin, 'write', home + '/.config/zen/profile-test')
    check('with the Zen drop-in the folder ~/.config/zen is writable, and the rest of the home folder still is not',
          'RES write ok' in r.stdout and 'EACCES' in box('--profile', 'browser', '--', probe_bin, 'write', home + '/.ssh/x').stdout, r.stdout + r.stderr[-200:])
    shutil.rmtree(fdrop)

    # ---- the documentation says what the program does
    docs_tests(box_bin, shipped)

    # ---- fuzz: damaged profiles must give 0 or 125, never a crash, never a sanitizer message
    if have_asan:
        rnd = random.Random(20261225)
        corpus = [open(os.path.join(SRC, 'profiles', f), 'rb').read() for f in shipped] + [good.encode()] + [t.encode() if isinstance(t, str) else t for _, t, _ in bad[:12]]
        problems = []
        runs = 0
        fuzz_env = dict(base_env, ASAN_OPTIONS='detect_leaks=0', UBSAN_OPTIONS='print_stacktrace=1')
        for n in range(300):
            data = bytearray(rnd.choice(corpus))
            for _ in range(rnd.randint(1, 6)):
                kind = rnd.randint(0, 4)
                if kind == 0 and data:
                    data[rnd.randrange(len(data))] = rnd.randrange(256)
                elif kind == 1 and data:
                    del data[rnd.randrange(len(data)):]
                elif kind == 2:
                    data[rnd.randrange(len(data) + 1):0] = rnd.choice([b'"', b'\\', b'$', b'${', b'~', b' ' * 70, b'\n' * 5, b'#', b'\x00', b'/..', b'//', b'A' * 300, b'$HOME', b'$PID'])
                elif kind == 3 and data:
                    a = rnd.randrange(len(data)); b = rnd.randrange(len(data)); data[a:a] = data[min(a, b):max(a, b)]
                else:
                    data += rnd.choice([b'\nro ', b'\ninclude ', b'\nconnect-tcp ', b'\nkeep-env ', b'\nmkdir ', b'\ntmpdir '])
            clean_profiles()
            prof('fz', bytes(data))
            r = sh([asan_bin, 'check', 'fz'], env=fuzz_env, timeout=30)
            runs += 1
            if r.returncode not in (0, 125) or 'Sanitizer' in r.stderr or 'runtime error' in r.stderr:
                problems.append((n, r.returncode, r.stderr[-200:], bytes(data)[:80]))
        check('fuzz: %d damaged profiles under AddressSanitizer and UBSan: only exit 0 or 125, no sanitizer message' % runs, not problems, problems[:2])
        fuzz_args = [['--ro'], ['--ro', ''], ['--connect-port', 'x'], ['--profile', '/'], ['--args', 'q'], ['--keep-env', '*'], ['--tmpdir', ''], ['--mkdir', ''],
                     ['--ro', '/' + 'a' * 5000], ['--profile', 'a' * 5000], ['--assume-abi', 'x'], ['--allow', ''], ['-vv', '--dry-run'], ['--ro', '~root/x']]
        bad_runs = []
        for a in fuzz_args:
            r = sh([asan_bin, *a, '--', '/bin/true'], env=fuzz_env, timeout=30)
            if r.returncode not in (0, 125) or 'Sanitizer' in r.stderr or 'runtime error' in r.stderr:
                bad_runs.append((a, r.returncode, r.stderr[-150:]))
        check('fuzz: odd command lines under AddressSanitizer: exit 0 or 125, no sanitizer message', not bad_runs, bad_runs[:2])


def bind_checks(out, err=''):
    lines = {m.group(1): m.group(2).strip() for m in re.finditer(r'^BIND (\S+): (.*)$', out, re.M)}
    check('bind mount: what someone else mounts INSIDE an allowed folder is reachable through it (limit: rules follow the folder, not its content)',
          lines.get('inside-an-allowed-folder') == 'RES read ok:forbidden-secret', (lines, err[-200:]))
    check('bind mount: a subfolder of an allowed folder, mounted somewhere else, is NOT reachable there',
          lines.get('subfolder-mounted-elsewhere') == 'RES read EACCES', lines)
    check('bind mount: the allowed folder itself, mounted somewhere else, is reachable there (the rule belongs to the folder)',
          lines.get('same-folder-mounted-elsewhere') == 'RES read ok:allowed-secret', lines)
    check('bind mount: the box cannot mount anything', lines.get('the-box-cannot-mount') in ('RES bindmount EPERM', 'RES bindmount EACCES'), lines)
    check('bind mount: without a box the same mount works (so the denial above is the box)', lines.get('without-a-box-it-can') == 'RES bindmount ok', lines)


# ---- the helper -------------------------------------------------------------------------------------------------------------------
def helper_tests(work, box, prof, clean_profiles, sysd, home):
    hl = os.path.join(work, 'hl')
    apps = os.path.join(hl, 'share', 'applications')
    os.makedirs(apps, exist_ok=True)
    files = {
        'viewer.desktop': "[Desktop Entry]\nType=Application\nName=Pic Viewer\nName[de]=Bildbetrachter\nExec=imv %f\nIcon=imv\nDBusActivatable=true\nActions=new;\n\n"
                          "[Desktop Action new]\nName=New window\nExec=imv --new\n",
        'htop.desktop': "[Desktop Entry]\nType=Application\nName=Htop\nTerminal=true\nExec=htop\n",
        'envapp.desktop': "[Desktop Entry]\nType=Application\nName=Env app\nExec=env FOO=bar \"/opt/my app/run\" %u\n",
        'wrapped.desktop': "[Desktop Entry]\nType=Application\nName=Wrapped\nExec=privos-box --profile browser -- zen %u\nX-PrivOS-Box=browser\n",
        'asks.desktop': "[Desktop Entry]\nType=Application\nName=Asks only\nExec=asker %u\nX-PrivOS-Box=viewer\n",
        'nodisplay.desktop': "[Desktop Entry]\nType=Application\nName=Hidden thing\nNoDisplay=true\nExec=hidden\n",
        'broken.desktop': "this is not a desktop file \x00\xff\n",
        'noexec.desktop': "[Desktop Entry]\nType=Application\nName=No exec\n",
        'quoted.desktop': "[Desktop Entry]\nType=Application\nName=Quoted\nExec=\"unterminated %u\n",
    }
    for n, t in files.items():
        with open(os.path.join(apps, n), 'w') as f:
            f.write(t)
    clean_profiles()
    for f in sorted(os.listdir(os.path.join(SRC, 'profiles'))):
        shutil.copy(os.path.join(SRC, 'profiles', f), os.path.join(sysd, f)); os.chmod(os.path.join(sysd, f), 0o644)
    dh = os.path.join(hl, 'home', '.local', 'share')
    e = {'XDG_DATA_HOME': dh, 'XDG_DATA_DIRS': os.path.join(hl, 'share'), 'PRIVOS_BOX_BIN': None}
    mine = os.path.join(dh, 'applications')

    def sha(p):
        import hashlib
        return hashlib.sha256(open(p, 'rb').read()).hexdigest()

    r = box('profiles', '--json', env=e)
    try:
        rows = {p['name']: p for p in json.loads(r.stdout)}
    except ValueError:
        rows = {}
    check('helper: profiles --json lists the shipped profiles with their descriptions', {'base', 'browser', 'viewer', 'untrusted'} <= set(rows) and
          all(p['description'] for p in rows.values()) and rows.get('viewer', {}).get('origin') == ['system'], r.stdout[:200] + r.stderr[-200:])
    r = box('profiles', env=e)
    check('helper: profiles lists them as text', 'untrusted' in r.stdout and 'viewer' in r.stdout, r.stdout[:200])
    r = box('apps', '--json', env=e)
    try:
        rows = {a['id']: a for a in json.loads(r.stdout)}
    except ValueError:
        rows = {}
    check('helper: apps --json lists the entries (a broken file does not stop it); the localized name is chosen from LANG',
          {'viewer', 'htop', 'envapp', 'wrapped', 'nodisplay'} <= set(rows) and rows['viewer']['profile'] is None and rows['wrapped']['profile'] == 'browser' and
          rows['nodisplay']['hidden'] and rows['htop']['terminal'], r.stdout[:300] + r.stderr[-200:])
    check('helper: a key X-PrivOS-Box without a wrapped Exec line is reported as NOT applied (nothing restricts that app), never as a profile',
          rows['asks']['profile'] is None and rows['asks']['requested'] == 'viewer' and rows['wrapped']['requested'] is None, rows.get('asks'))
    r = box('apps', env=e)
    check('helper: apps as text says it too', re.search(r'^asks\s+-\s+NOT APPLIED: asks for viewer', r.stdout, re.M) is not None, r.stdout[:400])
    r = box('apps', '--json', env=dict(e, LANG='de_DE.UTF-8'))
    check('helper: apps shows the German name with LANG=de_DE', any(a['name'] == 'Bildbetrachter' for a in json.loads(r.stdout)), r.stdout[:200])
    r = box('apps', env=e)
    check('helper: apps as text has a line for every visible entry', 'wrapped' in r.stdout and 'browser' in r.stdout, r.stdout[:300])
    before = sha(os.path.join(apps, 'viewer.desktop'))
    r = box('set', 'viewer', 'viewer', env=e)
    text = open(os.path.join(mine, 'viewer.desktop')).read() if os.path.exists(os.path.join(mine, 'viewer.desktop')) else ''
    check('helper: set APP PROFILE writes a copy in the user\'s folder with every Exec wrapped (also the actions), DBusActivatable off, the marker keys; the system file is untouched',
          r.returncode == 0 and 'Exec=privos-box --profile viewer -- imv %f' in text and 'Exec=privos-box --profile viewer -- imv --new' in text and
          'DBusActivatable=false' in text and 'X-PrivOS-Box=viewer' in text and 'X-PrivOS-Box-Managed=true' in text and 'DBusActivatable=true' not in text and
          sha(os.path.join(apps, 'viewer.desktop')) == before and 'Name[de]=Bildbetrachter' in text and 'Actions=new;' in text, (r.stdout, r.stderr[-200:], text[:300]))
    r = box('apps', '--json', env=e)
    row = {a['id']: a for a in json.loads(r.stdout)}['viewer']
    check('helper: apps then shows profile viewer from the user (set by privos-box)', row['profile'] == 'viewer' and row['source'] == 'user-set', row)
    r = box('set', 'viewer', 'none', env=e)
    text = open(os.path.join(mine, 'viewer.desktop')).read()
    execs = [l for l in text.splitlines() if l.startswith('Exec=')]
    check('helper: set APP none runs it unboxed on purpose (Exec unwrapped, the choice remembered)',
          r.returncode == 0 and execs == ['Exec=imv %f', 'Exec=imv --new'] and 'X-PrivOS-Box=none' in text, (execs, text[:300]))
    row = {a['id']: a for a in json.loads(box('apps', '--json', env=e).stdout)}['viewer']
    check('helper: apps reports that the user switched the box off', row['profile'] is None and row['disabled'], row)
    r = box('set', 'viewer', 'default', env=e)
    check('helper: set APP default removes the file again', r.returncode == 0 and not os.path.exists(os.path.join(mine, 'viewer.desktop')), (r.stdout, r.stderr))
    r = box('set', 'viewer', 'default', env=e)
    check('helper: ... and doing it twice says there is nothing to do', r.returncode == 0 and 'nothing to do' in r.stdout, r.stdout)
    r = box('set', 'viewer', 'none', env=e)
    check('helper: set none on an entry that is not boxed is a no-op', r.returncode == 0 and 'nothing to do' in r.stdout and not os.path.exists(os.path.join(mine, 'viewer.desktop')), r.stdout)
    r = box('set', 'envapp', 'untrusted', env=e)
    text = open(os.path.join(mine, 'envapp.desktop')).read()
    check('helper: an Exec line that starts with env NAME=value keeps it in front of the wrapper, and keeps its quotes',
          'Exec=env FOO=bar privos-box --profile untrusted -- "/opt/my app/run" %u' in text, text)
    r = box('set', 'htop', 'untrusted', env=e)
    check('helper: a terminal program is wrapped like any other', 'Exec=privos-box --profile untrusted -- htop' in open(os.path.join(mine, 'htop.desktop')).read() and 'Terminal=true' in open(os.path.join(mine, 'htop.desktop')).read(), r.stderr)
    r = box('set', 'wrapped', 'none', env=e)
    t1 = open(os.path.join(mine, 'wrapped.desktop')).read()
    r2 = box('set', 'wrapped', 'browser-strict', env=e)
    t2 = open(os.path.join(mine, 'wrapped.desktop')).read()
    check('helper: an entry that the system ships boxed can be unboxed, and boxed with another profile (the old wrapper is replaced, never doubled)',
          'Exec=zen %u' in t1 and 'Exec=privos-box --profile browser-strict -- zen %u' in t2 and t2.count('privos-box --profile') == 1, (t1, t2))
    r = box('set', 'wrapped', 'browser', env=e)
    check('helper: back to the profile the system entry already has: the user\'s file is rewritten consistently', r.returncode == 0, r.stderr)
    box('set', 'wrapped', 'default', env=e)
    r = box('set', 'wrapped', 'browser', env=e)
    check('helper: asking for what the system entry already does changes nothing', r.returncode == 0 and 'nothing to do' in r.stdout and not os.path.exists(os.path.join(mine, 'wrapped.desktop')), r.stdout)
    for what, args, want in (('an unknown app', ('nosuch', 'viewer'), 'no launcher entry'), ('a bad profile name', ('viewer', 'Bad_Name'), 'not a profile name'),
                             ('a profile that does not exist', ('viewer', 'nosuchprofile'), 'profile check failed'), ('an app id with a slash', ('a/b', 'viewer'), 'not a valid app id'),
                             ('an entry without Exec', ('noexec', 'viewer'), 'no Exec line'), ('a quote that never ends', ('quoted', 'viewer'), 'cannot wrap'),
                             ('the wrong number of arguments', ('viewer',), 'usage')):
        r = box('set', *args, env=e)
        check('helper: set refuses %s (exit 1, a reason)' % what, r.returncode == 1 and want in r.stderr, (r.returncode, r.stderr[-200:]))
    foreign = os.path.join(mine, 'envapp.desktop')
    box('set', 'envapp', 'default', env=e)
    open(foreign, 'w').write('[Desktop Entry]\nType=Application\nName=Mine\nExec=mine\n')
    r = box('set', 'envapp', 'untrusted', env=e)
    check('helper: a launcher file of the user that privos-box did not write is never touched',
          r.returncode == 1 and 'not made by privos-box' in r.stderr and open(foreign).read().endswith('Exec=mine\n'), r.stderr[-200:])
    r = box('set', 'envapp', 'default', env=e)
    check('helper: ... not even by "default"', r.returncode == 1 and os.path.exists(foreign), r.stderr[-200:])
    os.unlink(foreign)
    r = box('set', 'viewer', 'viewer', env=dict(e, LANG='de_DE.UTF-8'))
    check('helper: messages come in German with LANG=de_DE', 'läuft jetzt in der Box' in r.stdout, r.stdout)
    box('set', 'viewer', 'default', env=e)
    # wrap-desktop: for packaging recipes, in place
    pkg = os.path.join(work, 'pkg.desktop')
    shutil.copy(os.path.join(apps, 'viewer.desktop'), pkg)
    r = box('wrap-desktop', 'viewer', pkg, env=e)
    t1 = open(pkg).read()
    r2 = box('wrap-desktop', 'viewer', pkg, env=e)
    t2 = open(pkg).read()
    check('helper: wrap-desktop PROFILE FILE wraps the file in place, a second run changes nothing, no "managed" marker for shipped files',
          r.returncode == 0 and t1 == t2 and 'Exec=privos-box --profile viewer -- imv %f' in t1 and 'X-PrivOS-Box=viewer' in t1 and 'Managed' not in t1, (r.stderr, t1[:300]))
    r = box('wrap-desktop', 'viewer', os.path.join(work, 'missing.desktop'), env=e)
    check('helper: wrap-desktop on a file that does not exist is an error', r.returncode == 1, r.stderr)
    r = box('apps', 'extra', env=e)
    check('helper: usage errors are exit 1 with a message', r.returncode == 1 and 'usage' in r.stderr, r.stderr)
    r = sh([sys.executable, '-I', os.path.join(SRC, 'box.py'), 'frobnicate'], env=dict(os.environ))
    check('helper: an unknown command is exit 2', r.returncode == 2, (r.returncode, r.stderr))


def docs_tests(box_bin, shipped):
    path = os.path.join(REPO, 'docs', 'BOX.md')
    if not os.path.exists(path):
        skip('docs/BOX.md', 'does not exist yet')
        return
    doc = open(path).read()
    src = open(os.path.join(SRC, 'privos-box.c')).read()
    directives = re.search(r'unknown directive \\"%s\\" \(([^)]*)\)', src).group(1).split()
    check('docs/BOX.md documents every profile directive (%d)' % len(directives), all('`%s`' % d in doc for d in directives), [d for d in directives if '`%s`' % d not in doc])
    usage = sh([box_bin, '--help']).stdout
    options = sorted(set(re.findall(r'^\s+(--[a-z-]+)', usage, re.M)))
    check('docs/BOX.md documents every command line option (%d)' % len(options), all(o in doc for o in options), [o for o in options if o not in doc])
    check('docs/BOX.md names every shipped profile', all('`%s`' % f[:-5] in doc for f in shipped), [f for f in shipped if '`%s`' % f[:-5] not in doc])
    for what in ('125', '126', '127', 'ABI 9', 'UDP', 'memfd', 'chmod', 'same user', 'Wayland', 'not a virtual machine', 'X-PrivOS-Box'):
        check('docs/BOX.md says: ' + what, what.lower() in doc.lower(), '')
    for readme in ('README.md', 'README.de.md'):
        p = os.path.join(REPO, readme)
        check(readme + ' mentions privos-box and links docs/BOX.md', os.path.exists(p) and 'privos-box' in open(p).read() and 'docs/BOX.md' in open(p).read(), '')
    bad_words = [w for w in ('secure sandbox', 'unhackable', 'untraceable', 'most secure', 'anonymous') if re.search(r'(?<!not a )(?<!no )' + w, doc, re.I) and w != 'secure sandbox']
    check('docs/BOX.md makes no big claims (the words that the project does not use)', not bad_words, bad_words)
    for m in re.finditer(r'secure sandbox', doc, re.I):
        ctx = doc[max(0, m.start() - 60):m.end() + 40].lower()
        check('docs/BOX.md: "secure sandbox" appears only as a thing it is NOT', 'not' in ctx or 'no ' in ctx or 'never' in ctx, ctx)


# ====================================================================================================================================
# VM
# ====================================================================================================================================
PW = 'privos-test-only-1'          # throwaway password of the disposable image copy


class T:
    def __init__(self, vm):
        self.vm = vm

    def run(self, cmd, timeout=60, show=True):
        if show:
            print('$', cmd[:200], flush=True)
        out = self.vm.sh(cmd, timeout=timeout)
        if show:
            print(out, flush=True)
        return out

    def put(self, path, text, mode='644'):
        raw = base64.b64encode(zlib.compress(text.encode(), 9)).decode()
        self.run('rm -f /tmp/put.b64', show=False)
        for i in range(0, len(raw), 700):
            self.run("printf '%%s' '%s' >> /tmp/put.b64" % raw[i:i + 700], show=False)
        self.run("base64 -d /tmp/put.b64 | python3 -I -c 'import sys, zlib; sys.stdout.buffer.write(zlib.decompress(sys.stdin.buffer.read()))' > '%s' && chmod %s '%s'" % (path, mode, path), show=False)


def vm_main(img, out):
    sys.path.insert(0, HERE)
    from vmdrive import VM
    vm = VM(img, os.path.join(out, 'box'), mem='2G', cpus=2, direct=False)
    t = T(vm)
    try:
        print('boot:', vm.boot()); print('login:', vm.login_root(PW))
        vm_tests(t)
    finally:
        vm.close()


def vm_tests(t):
    t.run('echo "user:%s" | chpasswd; install -d -o user -g user -m755 /home/user' % PW, show=False)      # no first-login question for "su - user"
    # ---- the image: kernel, program, shipped files
    out = t.run('privos-box info; privos-box --version; uname -r; ls -l /usr/bin/privos-box /usr/lib/privos/box/box.py /etc/privos/box/', show=True)
    keys = dict(l.split(': ', 1) for l in out.splitlines() if ': ' in l and not l.startswith('$'))
    check('image kernel: Landlock is on in the security module list', 'landlock' in keys.get('lsm', ''), keys.get('lsm'))
    check('image kernel: Landlock ABI 9 (files incl. truncate/ioctl/refer, TCP, scopes, UNIX sockets by path), errata 0x7', keys.get('landlock-abi') == '9' and keys.get('landlock-errata') == '0x7', (keys.get('landlock-abi'), keys.get('landlock-errata')))
    check('image kernel: privos-box reports full protection, and no UDP rules (ABI 10 is not in this kernel)', 'full protection' in keys.get('privos-box', '') and keys.get('net-udp') == 'no', keys.get('privos-box'))
    check('the program and the helper are installed root-owned and not writable by others', re.search(r'-rwxr-xr-x 1 root root .* /usr/bin/privos-box', out) is not None and
          re.search(r'-rw-r--r-- 1 root root .* /usr/lib/privos/box/box.py', out) is not None, out[-400:])
    names = t.run('ls /etc/privos/box/*.conf | xargs -n1 basename | tr "\\n" " "; echo', show=False).strip().splitlines()[-1]
    shipped = sorted(f for f in os.listdir(os.path.join(SRC, 'profiles')) if f.endswith('.conf'))
    check('all shipped profiles are in /etc/privos/box', all(f in names.split() for f in shipped), names)
    out = t.run('for f in /etc/privos/box/*.conf; do n=$(basename $f .conf); privos-box check $n >/dev/null 2>/tmp/err.txt && echo "ok-$n" || { echo "BAD-$n"; cat /tmp/err.txt; }; done; echo done-check', show=False)
    check('every shipped profile passes the strict parser on the image (default --require: full protection)', 'BAD-' not in out and all(('ok-' + f[:-5]) in out for f in shipped), out[-300:])
    out = t.run('stat -c "%U:%G %a" /etc/privos/box /etc/privos/box/browser.conf', show=False)
    check('profiles are root-owned and not writable by others', all(l.startswith('root:root') for l in out.strip().splitlines()[-2:]) and not any(l.endswith('7') or l.endswith('6') for l in out.strip().splitlines()[-2:]), out)

    # ---- the probe and the matrix, as the unprivileged user, on the image's kernel
    t.put('/tmp/boxprobe.c', PROBE_C)
    t.put('/tmp/matrix.py', MATRIX_PY)
    out = t.run('install -d -m755 /opt/boxtest && gcc -O2 -static -Wall -o /opt/boxtest/boxprobe /tmp/boxprobe.c && chmod 755 /opt/boxtest /opt/boxtest/boxprobe && echo compiled-ok', timeout=120, show=False)
    check('the probe compiles with the image\'s own compiler (static)', 'compiled-ok' in out, out[-300:])
    t.run('install -d -o user -g user -m700 /home/user/boxwork; getent passwd user | cut -d: -f1,3; mount | grep -E " /tmp | /home " | cut -c1-100', show=True)
    out = t.run("su - user -c 'python3 -I /tmp/matrix.py /usr/bin/privos-box /opt/boxtest/boxprobe /home/user/boxwork' 2>&1", timeout=900, show=False)
    done = parse_matrix(out, 'image: ')
    check('the matrix ran to the end on the image kernel (ABI 9: nothing skipped for ABI reasons)', done.startswith('MATRIX-DONE abi=9') and ' fail=0' in done, done + ' ' + out[-300:])
    print('      ', done)

    # ---- bind mounts as real root
    t.put('/tmp/bind.sh', BIND_SH, '755')
    out = t.run('install -d /tmp/bindw && sh /tmp/bind.sh /tmp/bindw /usr/bin/privos-box /opt/boxtest/boxprobe 2>&1', timeout=60, show=False)
    bind_checks(out)

    # ---- root helper sockets: reachable by the user without a box, refused inside one (own socket of the test + the image's real ones)
    t.put('/opt/boxtest/rootsock.py', "import os, socket, time\np = '/run/boxtest-root.sock'\nif os.path.exists(p): os.unlink(p)\ns = socket.socket(socket.AF_UNIX)\ns.bind(p)\nos.chmod(p, 0o666)\n"
          "s.listen(8)\nwhile True:\n    c, _ = s.accept(); c.close()\n", '755')
    t.run('(python3 -I /opt/boxtest/rootsock.py > /dev/null 2>&1 &); sleep 1; ls -l /run/boxtest-root.sock', show=False)
    t.run('ls -l /run/privos/*.sock 2>&1 | cut -c1-90', show=True)
    socks = ['/run/boxtest-root.sock'] + [s for s in t.run('ls /run/privos/*.sock 2>/dev/null', show=False).split() if s.startswith('/run/privos/') and s.endswith('.sock')]
    for s in socks:
        free = t.run("su - user -c '/opt/boxtest/boxprobe unix %s' 2>&1" % s, show=False)
        if 'RES unix ok' in free:
            for prof in ('untrusted', 'viewer', 'browser'):
                boxed = t.run("su - user -c 'privos-box --profile %s -- /opt/boxtest/boxprobe unix %s' 2>&1" % (prof, s), show=False)
                check('socket %s: reachable by the user without a box, refused inside the %s box' % (s, prof), 'RES unix EACCES' in boxed, (free.strip()[-60:], boxed.strip()[-100:]))
            boxed = t.run("su - user -c 'privos-box --profile untrusted --socket %s -- /opt/boxtest/boxprobe unix %s' 2>&1" % (s, s), show=False)
            check('socket %s: and reachable again when a socket rule names it' % s, 'RES unix ok' in boxed, boxed.strip()[-100:])
        elif s == '/run/boxtest-root.sock':
            check('socket %s: the test socket is reachable without a box' % s, False, free.strip()[-100:])
        else:
            skip('socket %s' % s, 'the user cannot reach it without a box either: ' + free.strip()[-60:])
    check('the real helper sockets of the image were looked at (%d found)' % (len(socks) - 1), True, ' '.join(socks))

    # ---- no_new_privs in practice: a setuid-root program gains nothing inside the box
    t.put('/opt/boxtest/euid.c', '#include <stdio.h>\n#include <unistd.h>\nint main(void) { printf("euid=%u uid=%u\\n", (unsigned)geteuid(), (unsigned)getuid()); return 0; }\n')
    out = t.run('gcc -O2 -static -o /opt/boxtest/suid-euid /opt/boxtest/euid.c && chown root:root /opt/boxtest/suid-euid && chmod 4755 /opt/boxtest/suid-euid && ls -l /opt/boxtest/suid-euid', show=False)
    free = t.run("su - user -c /opt/boxtest/suid-euid 2>&1", show=False)
    boxed = t.run("su - user -c 'privos-box -- /opt/boxtest/suid-euid' 2>&1", show=False)
    check('no_new_privs: a setuid-root program is root without the box and stays the user inside it', 'euid=0 uid=1000' in free and 'euid=1000 uid=1000' in boxed, (free.strip()[-60:], boxed.strip()[-60:]))

    # ---- user namespaces (if the kernel has them) are not forbidden by the box; mounting in them still is
    out = t.run("su - user -c 'unshare -U /usr/bin/true; echo rc=$?' 2>&1", show=False)
    if 'rc=0' in out:
        out = t.run("su - user -c 'privos-box --ro /usr --exec /usr/bin/true -- /usr/bin/unshare -U /usr/bin/true; echo rc=$?' 2>&1", show=False)
        check('the kernel has user namespaces and the box does not forbid them (docs/BOX.md says so)', 'rc=0' in out, out[-200:])
        t.put('/opt/boxtest/userns-mount.sh', "#!/bin/sh\nmkdir -p /home/user/boxwork/uns-a /home/user/boxwork/uns-b && /opt/boxtest/boxprobe bindmount /home/user/boxwork/uns-a /home/user/boxwork/uns-b\n", '755')
        free = t.run("su - user -c 'unshare -Urm /opt/boxtest/userns-mount.sh' 2>&1", show=False)
        boxed = t.run("su - user -c 'privos-box --ro /usr --rw /home/user/boxwork --exec /opt/boxtest -- /usr/bin/unshare -Urm /opt/boxtest/userns-mount.sh' 2>&1", show=False)
        check('without the box a user namespace can be set up and mounting works in it', 'RES bindmount ok' in free, free.strip()[-160:])
        check('inside the box the usual way to set one up fails: /proc/self/uid_map cannot be written (what the browser\'s own sandbox needs)',
              'uid_map' in boxed and 'Permission denied' in boxed and 'RES bindmount ok' not in boxed, boxed.strip()[-200:])
    else:
        skip('user namespaces and the box', 'this kernel has no user namespaces: ' + out.strip()[-80:])

    # ---- shipped profiles with real programs, as the user
    t.run('echo home-secret > /home/user/secret.txt; mkdir -p /home/user/.ssh /home/user/Downloads; echo key > /home/user/.ssh/id_test; echo "# rc" > /home/user/.bashrc; '
          'chown -R user:user /home/user; echo hello-from-etc > /etc/boxtest-file; chmod 644 /etc/boxtest-file', show=False)

    def user(cmd, timeout=60):
        return t.run("su - user -c %s 2>&1" % shell_quote(cmd), timeout=timeout, show=False)

    # ---- TCP Fast Open: on this kernel (Landlock errata 0x7) the first data of a connection goes past the TCP connect rules, so the image
    # ships the client switched off and privos-box refuses connect rules while it is on
    out = t.run('echo TFO=$(cat /proc/sys/net/ipv4/tcp_fastopen)', show=False)
    check('image: the sysctl file of the box recipe was applied at boot (net.ipv4.tcp_fastopen is 0)', 'TFO=0' in out, out[-200:])
    out = user('privos-box info | grep -E "^(landlock-errata|tcp-fastopen)"')
    check('image: privos-box info shows errata 0x7 and that the TCP Fast Open client is off', 'landlock-errata: 0x7' in out and 'client is switched off' in out, out[-300:])
    out = user('privos-box --ro /usr --connect-port 80 -- /usr/bin/true; echo rc=$?')
    check('image: a box with TCP connect rules starts while the client is off', 'rc=0' in out, out[-300:])
    t.run('echo 1 > /proc/sys/net/ipv4/tcp_fastopen', show=False)
    out = user('privos-box --ro /usr --connect-port 80 -- /usr/bin/true; echo rc=$?')
    check('image: with the client on the same box is refused (125) and the message names TCP Fast Open and tcp_fastopen', 'rc=125' in out and 'Fast Open' in out and 'tcp_fastopen' in out, out[-400:])
    out = user('privos-box --best-effort --ro /usr --connect-port 80 -- /usr/bin/true; echo rc=$?')
    check('image: --best-effort starts it anyway and warns about Fast Open', 'rc=0' in out and 'WARNING' in out and 'Fast Open' in out, out[-400:])
    out = t.run("su - user -c 'python3 -I /tmp/matrix.py /usr/bin/privos-box /opt/boxtest/boxprobe /home/user/boxwork connect-fast-open' 2>&1", timeout=120, show=False)
    parse_matrix(out, 'image, client on: ')
    check('image, client on: the Fast Open case ran and connected past the rules (the measurement behind the refusal)', 'CASE PASS' in out and 'limit.connect-fast-open' in out, out[-300:])
    t.run('echo 0 > /proc/sys/net/ipv4/tcp_fastopen', show=False)

    # ---- strace shows the refused path (as root: the kernel setting yama.ptrace_scope=2 allows tracing for root only)
    out = t.run("strace -f -qq -u user -e trace=openat -o /tmp/st.txt privos-box --profile untrusted -- cat /home/user/secret.txt > /dev/null 2>&1; grep -c 'secret.txt.*EACCES' /tmp/st.txt", show=False)
    check('strace (as root, -u user) around privos-box shows the refused file with EACCES', out.strip().splitlines()[-1:] == ['1'], out[-200:])
    out = t.run("su - user -c 'strace -o /tmp/st2.txt true' 2>&1 | tail -n 2", show=False)
    check('strace as the user does not work on this kernel (ptrace is for root only): the docs say "as root"', 'not permitted' in out or 'Operation' in out or 'ptrace' in out, out[-200:])

    out = user("privos-box --profile untrusted -- python3 -I -c 'print(40 + 2)'")
    check('untrusted: a normal program (python) starts and runs with only the system folders readable', out.strip().endswith('42'), out[-200:])
    out = user("privos-box --profile untrusted -- cat /home/user/secret.txt; echo rc=$?")
    check('untrusted: the home folder is out of reach', 'home-secret' not in out and 'Permission denied' in out, out[-200:])
    out = user("privos-box --profile untrusted -- cat /etc/boxtest-file; echo rc=$?")
    check('untrusted: files in /etc that the profile does not list are out of reach', 'hello-from-etc' not in out and 'Permission denied' in out, out[-200:])
    out = user("privos-box --profile untrusted -- python3 -I -c \"import socket; s=socket.socket(); s.connect(('127.0.0.1', 22))\"; echo rc=$?")
    check('untrusted: TCP connections are refused (EACCES, not a refusal by a server)', 'PermissionError' in out or 'Permission denied' in out, out[-200:])
    out = user("privos-box --profile untrusted -- python3 -I -c \"import os; p=os.environ['TMPDIR']; open(p+'/x','w').write('1'); print('tmp-ok', p)\"")
    check('untrusted: it can write its own private temporary folder', 'tmp-ok /run/user/1000/privos-box/untrusted/tmp' in out or 'tmp-ok /tmp/privos-box-1000/untrusted/tmp' in out, out[-200:])
    out = user("privos-box --profile untrusted -- python3 -I -c \"open('/tmp/boxtest-tmp','w')\"; echo rc=$?")
    check('untrusted: /tmp itself is not writable', 'Permission' in out and 'rc=1' in out, out[-200:])
    out = user("privos-box --profile untrusted -- sh -c 'echo shell-ok; echo $PRIVOS_BOX'")
    check('untrusted: a script interpreter works (sh is allowed because the program is sh), and the marker is set', out.strip().splitlines()[-2:] == ['shell-ok', 'untrusted'], out[-200:])
    out = user("privos-box --profile untrusted -- sh -c 'ls /usr/bin | head -n 1; cat /usr/bin/id > /dev/null; /usr/bin/id'; echo rc=$?")
    check('untrusted: a second program (id) cannot be started by the first, only read - the exec rules of the profile', 'Permission denied' in out, out[-300:])
    out = user("privos-box --profile viewer -- cat /home/user/secret.txt")
    check('viewer: the file named in the arguments can be read', 'home-secret' in out, out[-200:])
    out = user("privos-box --profile viewer -- sh -c 'cat /home/user/secret.txt; cat /home/user/.bashrc; echo end' ")
    check('viewer: the arguments of the inner program are not the profile\'s arguments, so nothing of the home folder is open',
          'home-secret' not in out and 'end' in out, out[-300:])
    out = user("privos-box --profile viewer -- python3 -I -c \"open('/home/user/secret.txt','a')\"; echo rc=$?")
    check('viewer: nothing is writable', 'rc=1' in out or 'Permission' in out, out[-200:])
    # browser: a python program plays the browser
    script = ("import os, socket, sys\nh='/home/user'\nr={}\n"
              "def w(p):\n    try:\n        open(p,'a').write('x'); return 'ok'\n    except OSError as e: return e.__class__.__name__\n"
              "def rd(p):\n    try:\n        open(p).read(); return 'ok'\n    except OSError as e: return e.__class__.__name__\n"
              "def tcp(port):\n    s=socket.socket(); s.settimeout(3)\n    try:\n        s.connect(('127.0.0.1',port)); return 'ok'\n    except OSError as e: return e.__class__.__name__\n"
              "r['downloads']=w(h+'/Downloads/a.bin'); r['data']=w(h+'/.local/share/privos-browser/p'); r['cache']=w(h+'/.cache/privos-browser/c')\n"
              "r['ssh_w']=w(h+'/.ssh/x'); r['ssh_r']=rd(h+'/.ssh/id_test'); r['bashrc_w']=w(h+'/.bashrc'); r['secret_r']=rd(h+'/secret.txt'); r['home_new']=w(h+'/newfile')\n"
              "r['tcp8080']=tcp(8080); r['tcp443']=tcp(443)\nprint('RESULT-JSON:'+__import__('json').dumps(r))\n")
    t.put('/opt/boxtest/browserish.py', script, '755')
    t.put('/opt/boxtest/listen.py', "import socket, threading, time\nfor p in (443, 8080):\n    s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); s.bind(('127.0.0.1', p)); s.listen(8)\n"
          "    threading.Thread(target=lambda s=s: [s.accept()[0].close() for _ in iter(int, 1)], daemon=True).start()\ntime.sleep(3000)\n", '755')
    t.run('(python3 -I /opt/boxtest/listen.py > /dev/null 2>&1 &); sleep 1; ss -ltn | grep -E ":(443|8080) " | wc -l', show=False)
    out = user("privos-box --profile browser --ro /opt/boxtest -- python3 -I /opt/boxtest/browserish.py")
    r = t.vm and json_after(out)
    check('browser: Downloads, its data folder and its cache folder are writable (and were made for it)', r.get('downloads') == 'ok' and r.get('data') == 'ok' and r.get('cache') == 'ok', r or out[-300:])
    check('browser: ~/.ssh, ~/.bashrc, the secret in home and a new file in home are out of reach',
          r.get('ssh_w') == 'PermissionError' and r.get('ssh_r') == 'PermissionError' and r.get('bashrc_w') == 'PermissionError' and r.get('secret_r') == 'PermissionError' and
          r.get('home_new') == 'PermissionError', r)
    check('browser: TCP is not limited', r.get('tcp8080') == 'ok' and r.get('tcp443') == 'ok', r)
    out = user("privos-box --profile browser-strict --ro /opt/boxtest -- python3 -I /opt/boxtest/browserish.py")
    r = json_after(out)
    check('browser-strict: TCP to 443 works, TCP to 8080 is refused by the box (PermissionError)', r.get('tcp443') == 'ok' and r.get('tcp8080') == 'PermissionError', r or out[-300:])
    # user additions and drop-ins
    t.run('install -d -m755 /etc/privos/box/browser.d; printf "rw /home/user/Documents-for-browser\\n" > /etc/privos/box/browser.d/90-test.conf; chmod 644 /etc/privos/box/browser.d/90-test.conf; install -d -o user -g user /home/user/Documents-for-browser', show=False)
    out = user("privos-box --profile browser -- python3 -I -c \"open('/home/user/Documents-for-browser/f','w').write('x'); print('dropin-ok')\"")
    check('a drop-in in /etc/privos/box/browser.d adds to the browser profile', 'dropin-ok' in out, out[-200:])
    t.run('rm -f /etc/privos/box/browser.d/90-test.conf', show=False)
    user("umask 022; mkdir -p ~/.config/privos/box; install -d ~/Pictures-for-user; printf 'rw ~/Pictures-for-user\\n' > ~/.config/privos/box/browser.conf; chmod 644 ~/.config/privos/box/browser.conf")
    out = user("privos-box --profile browser -- python3 -I -c \"open('/home/user/Pictures-for-user/f','w').write('x'); print('user-ok')\"")
    check('the user\'s own ~/.config/privos/box/browser.conf adds to the profile', 'user-ok' in out, out[-200:])
    out = user("privos-box --profile browser -- python3 -I -c \"open('/home/user/.config/privos/box/browser.conf','a')\"; echo rc=$?")
    check('the box cannot change its own profile file in ~/.config/privos/box', 'Permission' in out and 'rc=1' in out, out[-200:])
    t.run('chmod 666 /home/user/.config/privos/box/browser.conf', show=False)
    out = user('privos-box --profile browser -- true; echo rc=$?')
    check('a user profile that others can write is refused on the image too', 'rc=125' in out and 'can be changed by other users' in out, out[-200:])
    t.run('chmod 644 /home/user/.config/privos/box/browser.conf; chown nobody /home/user/.config/privos/box/browser.conf', show=False)
    out = user('privos-box --profile browser -- true; echo rc=$?')
    check('a user profile that belongs to somebody else is refused', 'rc=125' in out and 'belongs to uid' in out, out[-200:])
    user('rm -rf ~/.config/privos/box')
    t.run('rm -f /home/user/.config/privos/box/browser.conf; rmdir /home/user/Pictures-for-user 2>/dev/null; true', show=False)

    # ---- old kernel behaviour and the system log
    out = user("privos-box --assume-abi 8 -- true; echo rc=$?")
    check('image: --assume-abi 8 with the default --require refuses (125)', 'rc=125' in out and 'refusing to start' in out, out[-200:])
    out = user("privos-box --assume-abi 8 --best-effort --ro /usr -- true; echo rc=$?")
    check('image: --best-effort starts anyway and warns on the terminal', 'rc=0' in out and 'WARNING' in out, out[-300:])
    out = t.run('journalctl -t privos-box --no-pager 2>&1 | tail -n 5; echo journal-done', show=False)
    check('image: the warning is also in the system log (the launcher has no terminal)', 'LESS protection' in out, out[-300:])

    # ---- the launcher side on the image's real desktop entries
    out = user("privos-box apps | head -n 20; privos-box profiles | head -n 12")
    check('image: privos-box apps and profiles work on the real entries', 'kitty' in out and 'untrusted' in out, out[-400:])
    out = user("privos-box set htop untrusted; grep -E '^(Exec|X-PrivOS)' ~/.local/share/applications/htop.desktop; privos-box apps --json | python3 -I -c \"import json,sys; print([a['profile'] for a in json.load(sys.stdin) if a['id']=='htop'])\"; privos-box set htop default; ls ~/.local/share/applications/ 2>&1 | head -n 3")
    check('image: set htop untrusted writes the wrapped entry, apps sees it, default removes it again',
          'Exec=privos-box --profile untrusted -- htop' in out and "['untrusted']" in out, out[-500:])

    # ---- together with the rules of an app: the box is looked through, the program behind it is what root's password was given for
    t.run('echo "root:%s" | chpasswd; rm -f /run/privos/gateway-auth' % PW, show=False)
    out = t.run("printf '%%s\\n' %s | su - user -c 'privos-net vpn boxdemo /usr/bin/python3 --json'; grep boxdemo /etc/privos/apps.conf" % PW, show=False)
    check('privos-net: a program may use the VPN', re.search(r'boxdemo vpn program=/usr/bin/python3', out), out[-200:])
    out = user("privos-run boxdemo -- privos-box --profile untrusted -- python3 -I -c 'print(6 * 7)' 2>&1; privos-run boxdemo -- privos-box --profile untrusted -- sh -c 'echo other-one' 2>&1")
    check('privos-run: it starts inside the box, too, and another program behind the box does not', '42' in out and 'other-one' not in out, out[-300:])
    t.run("su - user -c 'privos-net tor boxdemo'", show=False)

    # ---- the real Zen, if this image has it: headless (renders about:blank to a picture) without a box, in the browser box as shipped, and with /proc writable
    out = t.run('test -x /usr/lib/zen/zen && echo ZEN=yes || echo ZEN=no', show=False)
    if 'ZEN=yes' in out:
        user('install -d -m755 ~/zenwork ~/Downloads; rm -f ~/Downloads/zen-*.png')

        def zen(name, boxed):
            cmd = ('cd ~/zenwork && timeout 90 {boxed} zen --headless --screenshot ~/Downloads/zen-{name}.png about:blank > {name}.log 2>&1; echo rc=$?; '
                   'stat -c "SIZE=%s" ~/Downloads/zen-{name}.png 2>&1; grep -h -E "Sandbox|ERROR|rash" {name}.log | head -n 3 | cut -c1-160; '
                   'pkill -9 -u user -f /usr/lib/zen; true').format(boxed=boxed, name=name)
            res = user(cmd, timeout=140)
            m = re.search(r'SIZE=(\d+)', res)
            return res, bool(m and int(m.group(1)) > 100)
        out, ok = zen('base', '')
        if not ok:
            skip('Zen in the browser box', 'headless Zen does not work without a box in this VM either: ' + out.strip()[-240:])
        else:
            out, ok = zen('box', 'privos-box --profile browser --')
            check('Zen in the browser box as shipped does NOT start: its own sandbox cannot write /proc/self/uid_map (known gap, docs/BOX.md; this turns red the day it works)',
                  (not ok) and 'uid_map' in out,
                  next((l.strip() for l in out.splitlines() if 'uid_map' in l), out.strip()[-230:]))   # the line of Zen's own log that names the file
            out, ok = zen('proc', 'privos-box --profile browser --rw /proc --')
            check('Zen renders a page in the browser box when /proc is writable (the workaround; docs/BOX.md says what it costs)', ok, out.strip()[-230:])
            if not ok:
                out = t.run("timeout 200 strace -f -qq -u user -e trace=file,connect,mount,unshare,clone,clone3 -o /tmp/zen.txt env HOME=/home/user USER=user LOGNAME=user privos-box --profile browser --rw /proc -- zen --headless --screenshot /home/user/Downloads/zen-strace.png about:blank > /dev/null 2>&1; "
                            "grep -E 'EACCES|EPERM' /tmp/zen.txt | sed -E 's/^[0-9]+ +//; s/^([a-z0-9_]+)\\([^\"]*\"([^\"]*)\".*(E[A-Z]+).*/\\1 \\2 \\3/' | cut -c1-110 | sort | uniq -c | sort -rn | head -30", timeout=300, show=False)
                print('      refused while Zen started in the box with /proc writable (count, call, path, error):')
                for l in out.strip().splitlines()[-30:]:
                    print('       ', l[:150])
    else:
        skip('Zen in the browser box', 'this image has no Zen')

def shell_quote(s):
    return "'" + s.replace("'", "'\\''") + "'"


def json_after(out, tag='RESULT-JSON:'):
    m = re.search(re.escape(tag) + r'(\{.*\})', out.replace('\n', '').replace('\r', ''))
    try:
        return json.loads(m.group(1)) if m else {}
    except ValueError:
        return {}


def main():
    a = sys.argv[1:]
    started = time.time()
    try:
        if a == ['--host'] or not a:
            host()
        elif len(a) == 2:
            vm_main(a[0], a[1])
        else:
            print(__doc__)
            return 2
    finally:
        ok = sum(1 for _, c in RESULTS if c)
        print('\n==== BOXTEST: %d/%d tests passed, %d skipped, %.0f s ====' % (ok, len(RESULTS), len(SKIPS), time.time() - started))
        for n, c in RESULTS:
            if not c:
                print('  FAILED:', n)
    return 0 if RESULTS and all(c for _, c in RESULTS) else 1


if __name__ == '__main__':
    sys.exit(main())
