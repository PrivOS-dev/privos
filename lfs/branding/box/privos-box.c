/* SPDX-License-Identifier: GPL-3.0-or-later */
/*
 * privos-box - run a program under Landlock restrictions.
 *
 *   privos-box [OPTIONS] -- PROGRAM [ARGS...]
 *
 * Everything the profile(s) and options do not allow is denied: files, device ioctls, UNIX sockets (by path),
 * abstract UNIX sockets, signals to other processes and - when asked - TCP ports. no_new_privs is always set.
 * The program is exec'ed in place (same process id), so the caller sees it as the process it started.
 * It is NOT a virtual machine: same user, same desktop; see docs/BOX.md for what it covers and what it does not.
 *
 * Why C: this program runs with the user's rights BEFORE the restriction exists. It has no interpreter start-up,
 * no search path for code, and nothing in the environment can change what it does except the documented
 * PRIVOS_BOX_* test variables. It is built in the image with the image's compiler (stage2/94-box.sh).
 *
 * Landlock is used through the three raw system calls; the structures and constants are declared here (they are
 * stable kernel ABI), so the program builds with kernel headers of any age.
 */
#define _GNU_SOURCE
#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <pwd.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/types.h>
#include <sys/utsname.h>
#include <syslog.h>
#include <unistd.h>

#define VERSION "0.1.0"

#ifndef __NR_landlock_create_ruleset
#define __NR_landlock_create_ruleset 444
#define __NR_landlock_add_rule 445
#define __NR_landlock_restrict_self 446
#endif
#ifndef __NR_close_range
#define __NR_close_range 436
#endif
#ifndef PR_SET_NO_NEW_PRIVS
#define PR_SET_NO_NEW_PRIVS 38
#endif
#ifndef PR_GET_NO_NEW_PRIVS
#define PR_GET_NO_NEW_PRIVS 39
#endif

/* ---- Landlock ABI (kernel uapi/linux/landlock.h, declared here on purpose) ---- */
struct pb_ruleset_attr {                /* the three fields that exist since ABI 6; larger ones are not needed */
	uint64_t handled_access_fs;
	uint64_t handled_access_net;
	uint64_t scoped;
};
struct pb_path_beneath {
	uint64_t allowed_access;
	int32_t parent_fd;
} __attribute__((packed));
struct pb_net_port {
	uint64_t allowed_access;
	uint64_t port;
};

#define LL_CREATE_RULESET_VERSION (1U << 0)
#define LL_CREATE_RULESET_ERRATA (1U << 1)
#define LL_RESTRICT_SELF_LOG_NEW_EXEC_ON (1U << 1)
#define LL_RULE_PATH_BENEATH 1
#define LL_RULE_NET_PORT 2

#define FS_EXECUTE (1ULL << 0)
#define FS_WRITE_FILE (1ULL << 1)
#define FS_READ_FILE (1ULL << 2)
#define FS_READ_DIR (1ULL << 3)
#define FS_REMOVE_DIR (1ULL << 4)
#define FS_REMOVE_FILE (1ULL << 5)
#define FS_MAKE_CHAR (1ULL << 6)
#define FS_MAKE_DIR (1ULL << 7)
#define FS_MAKE_REG (1ULL << 8)
#define FS_MAKE_SOCK (1ULL << 9)
#define FS_MAKE_FIFO (1ULL << 10)
#define FS_MAKE_BLOCK (1ULL << 11)
#define FS_MAKE_SYM (1ULL << 12)
#define FS_REFER (1ULL << 13)           /* ABI 2 */
#define FS_TRUNCATE (1ULL << 14)        /* ABI 3 */
#define FS_IOCTL_DEV (1ULL << 15)       /* ABI 5 */
#define FS_RESOLVE_UNIX (1ULL << 16)    /* ABI 9 */
#define NET_BIND_TCP (1ULL << 0)        /* ABI 4 */
#define NET_CONNECT_TCP (1ULL << 1)
#define SCOPE_ABSTRACT_UNIX (1ULL << 0) /* ABI 6 */
#define SCOPE_SIGNAL (1ULL << 1)

#define FS_ABI1 ((1ULL << 13) - 1)      /* bits 0..12 */
#define FS_FILE_RIGHTS (FS_EXECUTE | FS_WRITE_FILE | FS_READ_FILE | FS_TRUNCATE | FS_IOCTL_DEV | FS_RESOLVE_UNIX)
#define FS_MAKE_ALL (FS_MAKE_CHAR | FS_MAKE_DIR | FS_MAKE_REG | FS_MAKE_SOCK | FS_MAKE_FIFO | FS_MAKE_BLOCK | FS_MAKE_SYM)

/* the ABI that gives the full set of protections privos-box promises (see docs/BOX.md) */
#define ABI_FULL 9

enum { EX_FAIL = 125, EX_NOEXEC = 126, EX_NOTFOUND = 127 };

/* ---- limits of the strict parser ---- */
#define MAXRULES 1024
#define MAXPORTS 512
#define MAXMKDIR 64
#define MAXFILES 128
#define MAXTOK 64
#define MAXLINE 4096
#define MAXCONF (64 * 1024)
#define MAXDEPTH 6

enum kind { K_RO, K_RW, K_EXEC, K_DEV, K_SOCKET };
static const char *const kind_name[] = { "ro", "rw", "exec", "dev", "socket" };

struct rule {
	enum kind kind;
	char *path;     /* expanded, absolute, normalized */
	char *src;      /* where it came from: file name or "command line" */
	int line;
	bool undef;     /* uses a variable that has no value here: the rule is skipped (stricter, never wider) */
};

static struct rule rules[MAXRULES];
static int nrules;
static uint16_t cports[MAXPORTS], bports[MAXPORTS];
static int ncports, nbports;
static bool c_declared, b_declared;          /* a restriction was asked for (an empty list = no TCP connections at all) */
static bool allow_abstract, allow_signals;   /* scopes left open on purpose */
static char *mkdirs[MAXMKDIR];
static int nmkdirs;
static char *tmpdir_name;
static bool clean_env;                       /* start the program with a short list of environment variables only */
static char *keep_env[64];                   /* more names to keep (a trailing * matches a prefix) */
static int nkeep_env;
static char args_mode;                       /* 0 none, 'r' read, 'w' read-write: files named in the arguments */
static char *used_files[MAXFILES];           /* profile files and directories that were read (protected from writing) */
static int nused;
static char *loaded[64];
static int nloaded;
static char *stack[MAXDEPTH + 1];
static int depth;
static char *main_profile;                   /* first profile name: $PROFILE and the default tmpdir name */
static char *profile_names;                  /* comma separated, for PRIVOS_BOX */

static int verbose;
static bool dryrun, best_effort, keep_fds, want_audit;
static int assume_abi = -1;
static int assume_errata = -1;               /* testing: only clears bits of the kernel's errata mask */

/* ---- messages ---- */
static void die(const char *fmt, ...) __attribute__((noreturn, format(printf, 1, 2)));
static void die(const char *fmt, ...)
{
	va_list ap;
	fputs("privos-box: ", stderr);
	va_start(ap, fmt);
	vfprintf(stderr, fmt, ap);
	va_end(ap);
	fputc('\n', stderr);
	exit(EX_FAIL);
}

/* A message that must not be missed: terminal or log, and the system log as well (the launcher has no terminal). */
static void loud(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
static void loud(const char *fmt, ...)
{
	char buf[1024];
	va_list ap;
	va_start(ap, fmt);
	vsnprintf(buf, sizeof buf, fmt, ap);
	va_end(ap);
	fprintf(stderr, "privos-box: %s\n", buf);
	if (!dryrun) {
		openlog("privos-box", LOG_PID, LOG_USER);
		syslog(LOG_WARNING, "%s", buf);
		closelog();
	}
}

static void *xmalloc(size_t n)
{
	void *p = malloc(n ? n : 1);
	if (!p)
		die("out of memory");
	return p;
}

static char *xstrdup(const char *s)
{
	size_t n = strlen(s) + 1;
	return memcpy(xmalloc(n), s, n);
}

static char *xfmt(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
static char *xfmt(const char *fmt, ...)
{
	va_list ap, ap2;
	int n;
	char *p;
	va_start(ap, fmt);
	va_copy(ap2, ap);
	n = vsnprintf(NULL, 0, fmt, ap);
	va_end(ap);
	if (n < 0)
		die("internal error (format)");
	p = xmalloc((size_t)n + 1);
	vsnprintf(p, (size_t)n + 1, fmt, ap2);
	va_end(ap2);
	return p;
}

/* ---- Landlock system calls ---- */
static int ll_abi(int *errata)
{
	long v = syscall(__NR_landlock_create_ruleset, NULL, 0, LL_CREATE_RULESET_VERSION);
	if (v < 0)
		return -errno;
	if (errata) {
		long e = syscall(__NR_landlock_create_ruleset, NULL, 0, LL_CREATE_RULESET_ERRATA);
		*errata = e < 0 ? 0 : (int)e;
	}
	return (int)v;
}

/* ---- variables of profile paths ---- */
static char *trim_slash(char *s)
{
	size_t n = strlen(s);
	while (n > 1 && s[n - 1] == '/')
		s[--n] = 0;
	return s;
}

static const char *v_home(void)
{
	static char *home;
	const char *e;
	struct passwd *pw;
	if (home)
		return home;
	e = getenv("HOME");
	if (e && e[0] == '/' && strlen(e) < PATH_MAX) {
		home = trim_slash(xstrdup(e));
	} else if ((pw = getpwuid(getuid())) && pw->pw_dir && pw->pw_dir[0] == '/' && strlen(pw->pw_dir) < PATH_MAX) {
		home = trim_slash(xstrdup(pw->pw_dir));
	}
	return home;
}

static const char *v_user(void)
{
	static char *user;
	struct passwd *pw;
	if (user)
		return user;
	if ((pw = getpwuid(getuid())) && pw->pw_name)
		user = xstrdup(pw->pw_name);
	return user;
}

static const char *v_xdg(const char *env, const char *rel)
{
	const char *e = getenv(env), *h;
	if (e && e[0] == '/' && strlen(e) < PATH_MAX)
		return trim_slash(xstrdup(e));
	h = v_home();
	return h ? xfmt("%s/%s", h, rel) : NULL;
}

static const char *v_runtime(void)
{
	static char *rt;
	const char *e;
	if (rt)
		return rt;
	e = getenv("XDG_RUNTIME_DIR");
	if (e && e[0] == '/' && strlen(e) < PATH_MAX)
		rt = trim_slash(xstrdup(e));
	else
		rt = xfmt("/run/user/%u", (unsigned)getuid());
	return rt;
}

static const char *v_wayland(void)
{
	const char *d = getenv("WAYLAND_DISPLAY");
	if (!d || !*d || strlen(d) >= PATH_MAX - 64)
		return NULL;
	if (d[0] == '/')
		return xstrdup(d);
	if (strchr(d, '/'))
		return NULL;
	return xfmt("%s/%s", v_runtime(), d);
}

/* NULL with *known = 1: a known variable without a value here (the rule is skipped); *known = 0: a typo (an error) */
static const char *lookup_var(const char *name, int *known)
{
	*known = 1;
	if (!strcmp(name, "HOME"))
		return v_home();
	if (!strcmp(name, "USER"))
		return v_user();
	if (!strcmp(name, "UID"))
		return xfmt("%u", (unsigned)getuid());
	if (!strcmp(name, "XDG_RUNTIME_DIR"))
		return v_runtime();
	if (!strcmp(name, "XDG_CONFIG_HOME"))
		return v_xdg("XDG_CONFIG_HOME", ".config");
	if (!strcmp(name, "XDG_DATA_HOME"))
		return v_xdg("XDG_DATA_HOME", ".local/share");
	if (!strcmp(name, "XDG_CACHE_HOME"))
		return v_xdg("XDG_CACHE_HOME", ".cache");
	if (!strcmp(name, "XDG_STATE_HOME"))
		return v_xdg("XDG_STATE_HOME", ".local/state");
	if (!strcmp(name, "WAYLAND_PATH"))
		return v_wayland();
	if (!strcmp(name, "PROFILE"))
		return main_profile;
	if (!strcmp(name, "PID"))                  /* the program replaces this process: /proc/$PID is the program's own /proc directory */
		return xfmt("%ld", (long)getpid());
	*known = 0;
	return NULL;
}

/* 0 = ok, 1 = a variable has no value here, -1 = syntax error (message in err) */
static int expand(const char *in, char *out, size_t sz, const char **err)
{
	size_t o = 0;
	const char *p = in, *v;
	int known;
	char name[64];
	size_t n, vl;

	if (*p == '~') {
		if (p[1] != '/' && p[1] != 0) {
			*err = "only ~ and ~/... are understood (not ~name)";
			return -1;
		}
		v = v_home();
		if (!v)
			return 1;
		vl = strlen(v);
		if (vl >= sz) {
			*err = "path too long";
			return -1;
		}
		memcpy(out, v, vl);
		o = vl;
		p++;
	}
	while (*p) {
		if (*p == '$') {
			p++;
			n = 0;
			if (*p == '{') {
				p++;
				while (*p && *p != '}' && n < sizeof name - 1)
					name[n++] = *p++;
				if (*p != '}') {
					*err = "unterminated ${";
					return -1;
				}
				p++;
			} else {
				while ((isalnum((unsigned char)*p) || *p == '_') && n < sizeof name - 1)
					name[n++] = *p++;
			}
			name[n] = 0;
			if (!n) {
				*err = "a lone $ (write \\$ is not possible: variables are HOME, USER, UID, XDG_RUNTIME_DIR, XDG_CONFIG_HOME, XDG_DATA_HOME, XDG_CACHE_HOME, XDG_STATE_HOME, WAYLAND_PATH, PROFILE, PID)";
				return -1;
			}
			v = lookup_var(name, &known);
			if (!known) {
				*err = "unknown variable (known: HOME, USER, UID, XDG_RUNTIME_DIR, XDG_CONFIG_HOME, XDG_DATA_HOME, XDG_CACHE_HOME, XDG_STATE_HOME, WAYLAND_PATH, PROFILE, PID)";
				return -1;
			}
			if (!v)
				return 1;
			vl = strlen(v);
			if (o + vl >= sz) {
				*err = "path too long";
				return -1;
			}
			memcpy(out + o, v, vl);
			o += vl;
		} else {
			if (o + 1 >= sz) {
				*err = "path too long";
				return -1;
			}
			out[o++] = *p++;
		}
	}
	out[o] = 0;
	return 0;
}

/* absolute, no "..", collapse "//" and "/./", cut a trailing "/" */
static int norm_path(char *p, const char **err)
{
	char *r = p, *w = p;
	if (*p != '/') {
		*err = "the path is not absolute (start it with /, ~ or a variable)";
		return -1;
	}
	while (*r) {
		char *e;
		size_t len;
		while (*r == '/')
			r++;
		if (!*r)
			break;
		e = strchr(r, '/');
		len = e ? (size_t)(e - r) : strlen(r);
		if (len == 1 && r[0] == '.') {
			r += len;
			continue;
		}
		if (len == 2 && r[0] == '.' && r[1] == '.') {
			*err = "\"..\" is not allowed in a path";
			return -1;
		}
		*w++ = '/';
		memmove(w, r, len);
		w += len;
		r += len;
	}
	if (w == p)
		*w++ = '/';
	*w = 0;
	return 0;
}

/* path of an open file descriptor as the kernel sees it (no symlinks left) */
static char *fd_path(int fd)
{
	char link[64], buf[PATH_MAX + 1];
	ssize_t n;
	snprintf(link, sizeof link, "/proc/self/fd/%d", fd);
	n = readlink(link, buf, PATH_MAX);
	if (n <= 0 || buf[0] != '/')
		return NULL;
	buf[n] = 0;
	{
		const char *del = strstr(buf, " (deleted)");
		if (del && del[10] == 0)
			buf[del - buf] = 0;
	}
	return xstrdup(buf);
}

static bool path_within(const char *a, const char *b)       /* a is b or lies below b */
{
	size_t n = strlen(b);
	if (n == 1 && b[0] == '/')
		return a[0] == '/';
	return !strncmp(a, b, n) && (a[n] == 0 || a[n] == '/');
}

static bool valid_name(const char *s)
{
	size_t n = strlen(s), i;
	if (!n || n > 32 || !(islower((unsigned char)s[0]) || isdigit((unsigned char)s[0])))
		return false;
	for (i = 0; i < n; i++)
		if (!(islower((unsigned char)s[i]) || isdigit((unsigned char)s[i]) || s[i] == '.' || s[i] == '_' || s[i] == '-'))
			return false;
	return true;
}

/* ---- the strict parser ---- */
static void perr(const char *file, int line, const char *fmt, ...) __attribute__((noreturn, format(printf, 3, 4)));
static void perr(const char *file, int line, const char *fmt, ...)
{
	va_list ap;
	fprintf(stderr, "privos-box: %s", file);
	if (line > 0)
		fprintf(stderr, ":%d", line);
	fputs(": ", stderr);
	va_start(ap, fmt);
	vfprintf(stderr, fmt, ap);
	va_end(ap);
	fputc('\n', stderr);
	exit(EX_FAIL);
}

static void note_used(const char *path)
{
	if (nused < MAXFILES)
		used_files[nused++] = xstrdup(path);
}

/* a path that is used exactly as given (arguments of the program, the private temporary directory): no ~ and no $ */
static void add_rule_literal(enum kind kind, const char *path, const char *file, int line)
{
	char buf[PATH_MAX];
	const char *err = "";
	if (nrules >= MAXRULES)
		perr(file, line, "too many rules (at most %d)", MAXRULES);
	if (strlen(path) >= PATH_MAX)
		perr(file, line, "path too long");
	strcpy(buf, path);
	if (norm_path(buf, &err) < 0)
		perr(file, line, "%s: %s", path, err);
	rules[nrules].kind = kind;
	rules[nrules].undef = false;
	rules[nrules].path = xstrdup(buf);
	rules[nrules].src = xstrdup(file);
	rules[nrules].line = line;
	nrules++;
}

static void add_rule_path(enum kind kind, const char *raw, const char *file, int line)
{
	char buf[PATH_MAX];
	const char *err = "";
	int r;
	if (nrules >= MAXRULES)
		perr(file, line, "too many rules (at most %d)", MAXRULES);
	if (strlen(raw) >= PATH_MAX || memchr(raw, '\n', strlen(raw)))
		perr(file, line, "path too long");
	r = expand(raw, buf, sizeof buf, &err);
	if (r < 0)
		perr(file, line, "%s: %s", raw, err);
	if (r == 1) {
		rules[nrules].undef = true;
		rules[nrules].path = xstrdup(raw);
	} else {
		if (norm_path(buf, &err) < 0)
			perr(file, line, "%s: %s", raw, err);
		rules[nrules].undef = false;
		rules[nrules].path = xstrdup(buf);
	}
	rules[nrules].kind = kind;
	rules[nrules].src = xstrdup(file);
	rules[nrules].line = line;
	nrules++;
}

static void add_port(uint16_t *list, int *n, const char *tok, bool allow_zero, const char *file, int line)
{
	char *end;
	long v;
	int i;
	if (!isdigit((unsigned char)tok[0]))
		perr(file, line, "%s: not a port number (1-65535) and not \"none\"", tok);
	v = strtol(tok, &end, 10);
	if (*end || v < (allow_zero ? 0 : 1) || v > 65535)
		perr(file, line, "%s: not a port number (%d-65535)", tok, allow_zero ? 0 : 1);
	for (i = 0; i < *n; i++)
		if (list[i] == v)
			return;
	if (*n >= MAXPORTS)
		perr(file, line, "too many ports (at most %d)", MAXPORTS);
	list[(*n)++] = (uint16_t)v;
}

static void load_profile(const char *name, const char *from, int fline);

static void directive(const char *file, int line, char **t, int n)
{
	const char *d = t[0];
	int i;
	if (!strcmp(d, "ro") || !strcmp(d, "rw") || !strcmp(d, "exec") || !strcmp(d, "dev") || !strcmp(d, "socket")) {
		enum kind k = !strcmp(d, "ro") ? K_RO : !strcmp(d, "rw") ? K_RW : !strcmp(d, "exec") ? K_EXEC : !strcmp(d, "dev") ? K_DEV : K_SOCKET;
		if (n < 2)
			perr(file, line, "%s needs at least one path", d);
		for (i = 1; i < n; i++)
			add_rule_path(k, t[i], file, line);
	} else if (!strcmp(d, "connect-tcp") || !strcmp(d, "bind-tcp")) {
		bool c = !strcmp(d, "connect-tcp");
		if (n < 2)
			perr(file, line, "%s needs \"none\" or port numbers", d);
		if (c)
			c_declared = true;
		else
			b_declared = true;
		for (i = 1; i < n; i++) {
			if (!strcmp(t[i], "none"))
				continue;
			if (c)
				add_port(cports, &ncports, t[i], false, file, line);
			else
				add_port(bports, &nbports, t[i], true, file, line);
		}
	} else if (!strcmp(d, "allow")) {
		if (n < 2)
			perr(file, line, "allow needs abstract-unix and/or signals");
		for (i = 1; i < n; i++) {
			if (!strcmp(t[i], "abstract-unix"))
				allow_abstract = true;
			else if (!strcmp(t[i], "signals"))
				allow_signals = true;
			else
				perr(file, line, "allow %s: unknown (abstract-unix, signals)", t[i]);
		}
	} else if (!strcmp(d, "mkdir")) {
		if (n < 2)
			perr(file, line, "mkdir needs at least one path");
		for (i = 1; i < n; i++) {
			char buf[PATH_MAX];
			const char *err = "";
			int r = expand(t[i], buf, sizeof buf, &err);
			if (r < 0)
				perr(file, line, "%s: %s", t[i], err);
			if (r == 1)
				continue;
			if (norm_path(buf, &err) < 0)
				perr(file, line, "%s: %s", t[i], err);
			if (nmkdirs >= MAXMKDIR)
				perr(file, line, "too many mkdir lines");
			mkdirs[nmkdirs++] = xstrdup(buf);
		}
	} else if (!strcmp(d, "tmpdir")) {
		if (n != 2 || !valid_name(t[1]))
			perr(file, line, "tmpdir needs one name (lower-case letters, digits, . _ -)");
		free(tmpdir_name);
		tmpdir_name = xstrdup(t[1]);
	} else if (!strcmp(d, "clean-env")) {
		if (n != 1)
			perr(file, line, "clean-env takes no argument (use keep-env NAME... for the exceptions)");
		clean_env = true;
	} else if (!strcmp(d, "keep-env")) {
		if (n < 2)
			perr(file, line, "keep-env needs at least one variable name (a trailing * matches a prefix)");
		for (i = 1; i < n; i++) {
			const char *c;
			size_t len = strlen(t[i]);
			if (!len || len > 64 || !(isalpha((unsigned char)t[i][0]) || t[i][0] == '_'))
				perr(file, line, "keep-env %s: not a variable name", t[i]);
			for (c = t[i]; *c; c++)
				if (!(isalnum((unsigned char)*c) || *c == '_' || (*c == '*' && c[1] == 0)))
					perr(file, line, "keep-env %s: not a variable name (only a trailing * is a wildcard)", t[i]);
			if (nkeep_env >= (int)(sizeof keep_env / sizeof *keep_env))
				perr(file, line, "too many keep-env names");
			keep_env[nkeep_env++] = xstrdup(t[i]);
		}
	} else if (!strcmp(d, "args")) {
		if (n != 2)
			perr(file, line, "args needs ro, rw or none");
		if (!strcmp(t[1], "ro"))
			args_mode = args_mode == 'w' ? 'w' : 'r';
		else if (!strcmp(t[1], "rw"))
			args_mode = 'w';
		else if (strcmp(t[1], "none"))
			perr(file, line, "args %s: use ro, rw or none", t[1]);
	} else if (!strcmp(d, "include")) {
		if (n < 2)
			perr(file, line, "include needs a profile name");
		for (i = 1; i < n; i++)
			load_profile(t[i], file, line);
	} else {
		perr(file, line, "unknown directive \"%s\" (ro rw exec dev socket connect-tcp bind-tcp allow mkdir tmpdir args clean-env keep-env include)", d);
	}
}

/* split one line into words: blanks separate, "..." quotes (only \" and \\ inside), # starts a comment at the start of a word */
static int tokenize(char *s, char **tok, int max, const char **err)
{
	int n = 0;
	for (;;) {
		while (*s == ' ' || *s == '\t')
			s++;
		if (!*s || *s == '#')
			break;
		if (n == max) {
			*err = "too many words on one line";
			return -1;
		}
		if (*s == '"') {
			char *w;
			s++;
			tok[n] = w = s;
			while (*s && *s != '"') {
				if (*s == '\\') {
					s++;
					if (*s != '"' && *s != '\\') {
						*err = "only \\\" and \\\\ may follow a backslash";
						return -1;
					}
				}
				*w++ = *s++;
			}
			if (*s != '"') {
				*err = "unterminated quote";
				return -1;
			}
			s++;
			if (*s && *s != ' ' && *s != '\t') {
				*err = "text right behind a closing quote";
				return -1;
			}
			*w = 0;
			n++;
		} else {
			tok[n++] = s;
			while (*s && *s != ' ' && *s != '\t') {
				if (*s == '"' || *s == '\\') {
					*err = "a quote or backslash inside a word (put the whole word in double quotes)";
					return -1;
				}
				s++;
			}
			if (*s)
				*s++ = 0;
		}
	}
	return n;
}

/* A profile file is trusted configuration: it must belong to root or to you and nobody else may write it. */
static void check_trust(const struct stat *st, const char *what, const char *path)
{
	if (st->st_uid != 0 && st->st_uid != geteuid())
		die("%s %s belongs to uid %u (it must belong to root or to you)", what, path, (unsigned)st->st_uid);
	if (st->st_mode & 022)
		die("%s %s can be changed by other users (mode %04o): refused", what, path, (unsigned)(st->st_mode & 07777));
}

static void parse_file(const char *path, const char *label)
{
	char *dir, *buf, *p;
	struct stat st;
	int fd, line = 0;
	size_t len = 0, cap;
	ssize_t r;

	fd = open(path, O_RDONLY | O_CLOEXEC | O_NOCTTY | O_NONBLOCK);        /* a FIFO named x.conf must not make this wait */
	if (fd < 0)
		die("cannot read profile %s: %s", path, strerror(errno));
	if (fstat(fd, &st) < 0 || !S_ISREG(st.st_mode))
		die("profile %s is not a regular file", path);
	check_trust(&st, "profile", path);
	if (st.st_size > MAXCONF)
		die("profile %s is too large (more than %d bytes)", path, MAXCONF);
	dir = xstrdup(path);
	{
		char *sl = strrchr(dir, '/');
		if (sl && sl != dir) {
			*sl = 0;
			if (stat(dir, &st) == 0)
				check_trust(&st, "profile directory", dir);
		}
	}
	note_used(path);
	note_used(dir);
	free(dir);
	cap = (size_t)MAXCONF + 2;
	buf = xmalloc(cap);
	while ((r = read(fd, buf + len, cap - 1 - len)) > 0) {
		len += (size_t)r;
		if (len > MAXCONF)
			die("profile %s is too large (more than %d bytes)", path, MAXCONF);
	}
	if (r < 0)
		die("cannot read profile %s: %s", path, strerror(errno));
	close(fd);
	buf[len] = 0;
	if (memchr(buf, 0, len))
		perr(label, 0, "contains a NUL byte");

	for (p = buf; p < buf + len;) {
		char *nl = memchr(p, '\n', (size_t)(buf + len - p)), *tok[MAXTOK];
		const char *err = "";
		size_t ll = nl ? (size_t)(nl - p) : (size_t)(buf + len - p);
		int n, i;
		char *copy;
		line++;
		if (ll >= MAXLINE)
			perr(label, line, "line too long (more than %d bytes)", MAXLINE);
		copy = xmalloc(ll + 1);
		memcpy(copy, p, ll);
		copy[ll] = 0;
		p += ll + (nl ? 1 : 0);
		for (i = 0; i < (int)ll; i++) {
			unsigned char c = (unsigned char)copy[i];
			if (c == '\r')
				perr(label, line, "carriage return (use Unix line ends)");
			if (c < 0x20 && c != '\t')
				perr(label, line, "control character 0x%02x", c);
		}
		n = tokenize(copy, tok, MAXTOK, &err);
		if (n < 0)
			perr(label, line, "%s", err);
		if (n > 0)
			directive(label, line, tok, n);
		free(copy);
	}
	free(buf);
}

static const char *system_dir(void)
{
	const char *e = getenv("PRIVOS_BOX_SYSTEM_DIR");
	return e && *e ? e : "/etc/privos/box";
}

static char *user_dir(void)
{
	const char *e = getenv("PRIVOS_BOX_USER_DIR");
	const char *c;
	if (e && *e)
		return xstrdup(e);
	c = v_xdg("XDG_CONFIG_HOME", ".config");
	return c ? xfmt("%s/privos/box", c) : NULL;
}

static int cmp_names(const struct dirent **a, const struct dirent **b)
{
	return strcmp((*a)->d_name, (*b)->d_name);
}

static int conf_filter(const struct dirent *e)
{
	size_t n = strlen(e->d_name), i;
	if (n < 6 || strcmp(e->d_name + n - 5, ".conf"))
		return 0;
	for (i = 0; i < n; i++)
		if (!(isalnum((unsigned char)e->d_name[i]) || e->d_name[i] == '.' || e->d_name[i] == '_' || e->d_name[i] == '-'))
			return 0;
	return 1;
}

/* system file, system drop-ins (the NAME.d directory), then the same in the user's directory: later lines add to earlier ones */
static int load_from_dir(const char *dir, const char *name)
{
	int found = 0;
	char *f = xfmt("%s/%s.conf", dir, name), *d = xfmt("%s/%s.d", dir, name);
	struct stat st;
	struct dirent **list = NULL;
	int n, i;
	if (stat(f, &st) == 0) {
		parse_file(f, f);
		found++;
	}
	n = scandir(d, &list, conf_filter, cmp_names);
	for (i = 0; i < n; i++) {
		char *df = xfmt("%s/%s", d, list[i]->d_name);
		parse_file(df, df);
		found++;
		free(df);
		free(list[i]);
	}
	free(list);
	free(f);
	free(d);
	return found;
}

static void load_profile(const char *name, const char *from, int fline)
{
	int i, found;
	char *ud;
	if (!valid_name(name))
		perr(from, fline, "%s: not a profile name (lower-case letters, digits, . _ -, at most 32)", name);
	for (i = 0; i < depth; i++)
		if (!strcmp(stack[i], name))
			perr(from, fline, "include loop: profile %s includes itself", name);
	if (depth >= MAXDEPTH)
		perr(from, fline, "profiles include each other too deeply (more than %d)", MAXDEPTH);
	for (i = 0; i < nloaded; i++)
		if (!strcmp(loaded[i], name))
			return;                     /* already part of the policy */
	if (nloaded < (int)(sizeof loaded / sizeof *loaded))
		loaded[nloaded++] = xstrdup(name);
	stack[depth++] = xstrdup(name);
	found = load_from_dir(system_dir(), name);
	ud = user_dir();
	if (ud) {
		found += load_from_dir(ud, name);
		free(ud);
	}
	free(stack[--depth]);
	if (!found)
		perr(from, fline, "no profile \"%s\" (looked in %s and the user directory)", name, system_dir());
}

static void add_profile_arg(const char *arg)
{
	char *nm;
	if (strchr(arg, '/')) {
		const char *base = strrchr(arg, '/') + 1;
		char *dot;
		nm = xstrdup(*base ? base : "file");
		dot = strrchr(nm, '.');
		if (dot && !strcmp(dot, ".conf"))
			*dot = 0;
		if (!valid_name(nm)) {
			free(nm);
			nm = xstrdup("file");
		}
	} else {
		nm = xstrdup(arg);
	}
	if (!main_profile)
		main_profile = nm;
	else
		free(nm);
	if (strchr(arg, '/'))
		parse_file(arg, arg);
	else
		load_profile(arg, "command line", 0);
	if (!profile_names) {
		profile_names = xstrdup(arg);
	} else {
		char *n = xfmt("%s,%s", profile_names, arg);
		free(profile_names);
		profile_names = n;
	}
}

/* ---- planning and applying ---- */
struct plan_item {
	int rule;          /* index into rules[], -1 for the private temporary directory */
	char *real;
	uint64_t rights;
	const char *skip;  /* NULL: applied */
};

static int abi_real, abi_eff, errata_eff;
#define ERRATUM_TFO 0x8                      /* erratum 4: sendto(MSG_FASTOPEN) is checked like connect(); kernels 7.1.8 and older: it is not */
static uint64_t handled_fs, handled_net, scoped_set;
static int rsfd = -1;
static char *tmp_path;

static uint64_t rights_for(enum kind k, bool isdir)
{
	uint64_t r;
	switch (k) {
	case K_RO:
		r = FS_READ_FILE | (isdir ? FS_READ_DIR : 0);
		break;
	case K_EXEC:
		r = FS_EXECUTE | FS_READ_FILE | (isdir ? FS_READ_DIR : 0);
		break;
	case K_RW:
		r = FS_READ_FILE | FS_WRITE_FILE | FS_TRUNCATE;
		if (isdir)
			r |= FS_READ_DIR | FS_REMOVE_DIR | FS_REMOVE_FILE | FS_MAKE_DIR | FS_MAKE_REG | FS_MAKE_SOCK | FS_MAKE_FIFO |
			     FS_MAKE_SYM | FS_REFER;
		break;
	case K_DEV:
		r = FS_READ_FILE | FS_WRITE_FILE | FS_IOCTL_DEV | (isdir ? FS_READ_DIR : 0);
		break;
	default:
		r = FS_RESOLVE_UNIX;
		break;
	}
	return r;
}

static void rights_str(uint64_t r, char *out)
{
	static const struct { uint64_t bits; char c; } m[] = {
		{ FS_READ_FILE, 'r' }, { FS_READ_DIR, 'l' }, { FS_WRITE_FILE, 'w' }, { FS_TRUNCATE, 't' },
		{ FS_MAKE_ALL, 'c' }, { FS_REMOVE_DIR | FS_REMOVE_FILE, 'd' }, { FS_REFER, 'm' }, { FS_EXECUTE, 'x' },
		{ FS_IOCTL_DEV, 'i' }, { FS_RESOLVE_UNIX, 's' },
	};
	size_t i, o = 0;
	for (i = 0; i < sizeof m / sizeof *m; i++)
		if (r & m[i].bits)
			out[o++] = m[i].c;
	if (!o)
		out[o++] = '-';
	out[o] = 0;
}

/* Places that other (unsandboxed) programs of the user read as configuration or run later: a profile must not make them
 * writable, or the program could rewrite its own sandbox, or start something outside it, the next time. */
static const char *const protect_home[] = {
	".bashrc", ".bash_profile", ".bash_login", ".profile", ".bash_logout", ".inputrc", ".pam_environment", ".gitconfig",
	".config/git", ".config/privos", ".config/hypr", ".config/autostart", ".config/kitty", ".config/systemd",
	".local/bin", ".local/share/applications", ".ssh", ".gnupg",
};

static const char *lint_write(const char *real)
{
	static char why[PATH_MAX + 64];
	const char *h = v_home();
	size_t i;
	for (i = 0; h && i < sizeof protect_home / sizeof *protect_home; i++) {
		char *p = xfmt("%s/%s", h, protect_home[i]);
		bool bad = path_within(real, p) || path_within(p, real);
		if (bad) {
			snprintf(why, sizeof why, "%s (startup, launcher or login data of your user)", p);
			free(p);
			return why;
		}
		free(p);
	}
	for (i = 0; i < (size_t)nused; i++) {
		if (path_within(real, used_files[i]) || path_within(used_files[i], real)) {
			snprintf(why, sizeof why, "%s (a profile that is in use)", used_files[i]);
			return why;
		}
	}
	{
		const char *dirs[2];
		char *ud = user_dir();
		dirs[0] = system_dir();
		dirs[1] = ud;
		for (i = 0; i < 2; i++) {
			if (dirs[i] && (path_within(real, dirs[i]) || path_within(dirs[i], real))) {
				snprintf(why, sizeof why, "%s (the profile directory)", dirs[i]);
				free(ud);
				return why;
			}
		}
		free(ud);
	}
	return NULL;
}

static void mkdir_p(const char *path)
{
	char *p = xstrdup(path), *s;
	const char *h = v_home(), *rt = v_runtime();
	struct stat st;
	if (!((h && path_within(path, h)) || path_within(path, rt)))
		die("mkdir %s: only directories below your home or %s may be created", path, rt);
	for (s = p + 1; *s; s++) {
		if (*s != '/')
			continue;
		*s = 0;
		if (mkdir(p, 0700) < 0 && errno != EEXIST)
			die("cannot create %s: %s", p, strerror(errno));
		*s = '/';
	}
	if (mkdir(p, 0700) < 0 && errno != EEXIST)
		die("cannot create %s: %s", p, strerror(errno));
	if (stat(p, &st) < 0 || !S_ISDIR(st.st_mode))
		die("%s exists and is not a directory", p);
	free(p);
}

/* a directory only the user can enter: ownership and mode are checked, a planted symlink or foreign directory is refused */
static void private_dir(const char *path)
{
	struct stat st;
	if (mkdir(path, 0700) < 0 && errno != EEXIST)
		die("cannot create %s: %s", path, strerror(errno));
	if (lstat(path, &st) < 0 || !S_ISDIR(st.st_mode) || st.st_uid != geteuid() || (st.st_mode & 077))
		die("%s is not a private directory of yours (symlink, other owner or open permissions): refused", path);
}

static char *make_tmpdir(const char *name)
{
	char *base, *a, *b, *c;
	const char *rt = v_runtime();
	struct stat st;
	if (stat(rt, &st) == 0 && S_ISDIR(st.st_mode) && st.st_uid == geteuid()) {
		base = xfmt("%s/privos-box", rt);
	} else {
		base = xfmt("/tmp/privos-box-%u", (unsigned)geteuid());
	}
	private_dir(base);
	a = xfmt("%s/%s", base, name);
	private_dir(a);
	b = xfmt("%s/tmp", a);
	private_dir(b);
	c = b;
	free(base);
	free(a);
	return c;
}

static int add_fs_rule(uint64_t rights, int fd)
{
	struct pb_path_beneath pb = { .allowed_access = rights, .parent_fd = fd };
	return (int)syscall(__NR_landlock_add_rule, rsfd, LL_RULE_PATH_BENEATH, &pb, 0);
}

static int nplan, nskipped, nlint_warn;

static void print_item(const char *kind, const char *want, const char *real, uint64_t rights, const char *skip, const char *src, int line)
{
	char rs[32];
	rights_str(rights, rs);
	if (skip) {
		if (verbose >= 2 || dryrun)
			fprintf(stderr, "  skipped  %-6s %s  (%s)\n", kind, want, skip);
		return;
	}
	fprintf(stderr, "  %-6s   %-7s %-40s", kind, rs, real ? real : want);
	if (src && line > 0)
		fprintf(stderr, "  <- %s:%d", src, line);
	else if (src)
		fprintf(stderr, "  <- %s", src);
	fputc('\n', stderr);
}

static void apply_one(enum kind kind, const char *path, const char *src, int line, bool undef)
{
	int fd;
	struct stat st;
	char *real;
	uint64_t rights;
	bool isdir;
	bool show = verbose || dryrun;

	if (undef) {
		nskipped++;
		if (show)
			print_item(kind_name[kind], path, NULL, 0, "uses a variable that has no value here", src, line);
		return;
	}
	fd = open(path, O_PATH | O_CLOEXEC);
	if (fd < 0) {
		nskipped++;
		if (show)
			print_item(kind_name[kind], path, NULL, 0, strerror(errno), src, line);
		return;
	}
	if (fstat(fd, &st) < 0) {
		close(fd);
		nskipped++;
		return;
	}
	isdir = S_ISDIR(st.st_mode);
	real = fd_path(fd);
	if (!real)
		real = xstrdup(path);
	if (kind == K_RW || kind == K_DEV) {
		const char *why = lint_write(real);
		if (why)
			die("%s:%d: %s %s would let the program change %s - refused. Give it a narrower directory of its own.",
			    src, line, kind_name[kind], path, why);
	}
	rights = rights_for(kind, isdir) & handled_fs;
	if (!isdir)
		rights &= FS_FILE_RIGHTS;
	if (!rights) {
		close(fd);
		nskipped++;
		if (show)
			print_item(kind_name[kind], path, real, 0, "this kernel has no access right for it", src, line);
		free(real);
		return;
	}
	if (rsfd >= 0 && add_fs_rule(rights, fd) < 0) {
		int e = errno;
		close(fd);
		die("%s:%d: the kernel refused the rule for %s: %s", src, line, real, strerror(e));
	}
	close(fd);
	nplan++;
	if (show)
		print_item(kind_name[kind], path, real, rights, NULL, src, line);
	/* a program may run what it can also write: not an error (build sandboxes need it), but worth saying */
	if (kind == K_EXEC && (verbose || dryrun)) {
		int i;
		for (i = 0; i < nrules; i++)
			if ((rules[i].kind == K_RW) && !rules[i].undef && (path_within(real, rules[i].path) || path_within(rules[i].path, real))) {
				fprintf(stderr, "  note     exec %s overlaps rw %s: what the program writes there it may also run\n", real, rules[i].path);
				nlint_warn++;
				break;
			}
	}
	free(real);
}

static void apply_net(void)
{
	int i;
	if (rsfd < 0)
		return;
	for (i = 0; i < ncports; i++) {
		struct pb_net_port np = { .allowed_access = NET_CONNECT_TCP, .port = cports[i] };
		if (syscall(__NR_landlock_add_rule, rsfd, LL_RULE_NET_PORT, &np, 0) < 0)
			die("the kernel refused the TCP connect rule for port %u: %s", cports[i], strerror(errno));
	}
	for (i = 0; i < nbports; i++) {
		struct pb_net_port np = { .allowed_access = NET_BIND_TCP, .port = bports[i] };
		if (syscall(__NR_landlock_add_rule, rsfd, LL_RULE_NET_PORT, &np, 0) < 0)
			die("the kernel refused the TCP bind rule for port %u: %s", bports[i], strerror(errno));
	}
}

static void print_ports(const char *what, bool declared, const uint16_t *l, int n)
{
	int i;
	fprintf(stderr, "  %s: ", what);
	if (!declared) {
		fputs("not restricted\n", stderr);
		return;
	}
	if (!n)
		fputs("none", stderr);
	for (i = 0; i < n; i++)
		fprintf(stderr, "%s%u", i ? " " : "", l[i]);
	fputc('\n', stderr);
}

/* ---- the environment of the program ---- */
static const char *const env_default[] = {
	"PATH", "HOME", "USER", "LOGNAME", "LANG", "LANGUAGE", "LC_*", "TERM", "COLORTERM", "TZ", "XDG_RUNTIME_DIR",
	"XDG_SESSION_TYPE", "XDG_CURRENT_DESKTOP", "XDG_SESSION_DESKTOP", "XDG_CONFIG_HOME", "XDG_DATA_HOME",
	"XDG_CACHE_HOME", "XDG_STATE_HOME", "XDG_DATA_DIRS", "XDG_CONFIG_DIRS", "WAYLAND_DISPLAY", "XCURSOR_THEME",
	"XCURSOR_SIZE",
};

static bool env_match(const char *pat, const char *name, size_t nl)
{
	size_t pl = strlen(pat);
	if (pl && pat[pl - 1] == '*')
		return nl >= pl - 1 && !strncmp(pat, name, pl - 1);
	return nl == pl && !strncmp(pat, name, nl);
}

/* Anything else in the environment (tokens, agent sockets, LD_PRELOAD, the session bus address ...) is not passed on. */
static void clean_environment(void)
{
	extern char **environ;
	char **keep = xmalloc(sizeof *keep * 1024);
	size_t n = 0, i, k;
	char **e;
	for (e = environ; e && *e && n < 1023; e++) {
		const char *eq = strchr(*e, '=');
		size_t nl = eq ? (size_t)(eq - *e) : 0;
		bool ok = false;
		if (!eq || !nl)
			continue;
		for (k = 0; k < sizeof env_default / sizeof *env_default && !ok; k++)
			ok = env_match(env_default[k], *e, nl);
		for (i = 0; i < (size_t)nkeep_env && !ok; i++)
			ok = env_match(keep_env[i], *e, nl);
		if (ok)
			keep[n++] = xstrdup(*e);
	}
	clearenv();
	for (i = 0; i < n; i++)
		putenv(keep[i]);
	free(keep);
}

/* ---- command line ---- */
static void usage(FILE *f)
{
	fputs(
"Usage: privos-box [OPTIONS] -- PROGRAM [ARGS...]\n"
"       privos-box info | check PROFILE... | explain PROFILE...\n"
"       privos-box apps [--json] | set APP PROFILE|none|default | profiles [--json] | wrap-desktop PROFILE FILE...\n"
"\n"
"Runs PROGRAM so that it (and everything it starts) can only touch what the profiles and options allow.\n"
"Everything else is denied: files, device ioctls, UNIX sockets by path, abstract UNIX sockets, signals to\n"
"other processes, and TCP ports when asked. no_new_privs is always set. Not a virtual machine: see docs/BOX.md.\n"
"\n"
"  --profile NAME      read /etc/privos/box/NAME.conf (+ NAME.d/*.conf, then ~/.config/privos/box/NAME.conf);\n"
"                      a NAME with a / is the path of a profile file; repeatable\n"
"  --ro PATH           read files and list directories below PATH\n"
"  --rw PATH           read, write, create, delete below PATH\n"
"  --exec PATH         start programs below PATH (and read them); the program itself, its #! interpreter and its\n"
"                      ELF loader are always allowed\n"
"  --dev PATH          open device files below PATH read-write with ioctl (/dev/null, /dev/dri/renderD128 ...)\n"
"  --socket PATH       connect to the UNIX socket PATH (or to the sockets below the directory PATH)\n"
"  --connect-port N    outgoing TCP only to port N (repeatable; \"none\" = no connection at all); default: any\n"
"  --bind-port N       bind TCP only to port N (repeatable; \"none\"); default: any\n"
"  --allow WHAT        abstract-unix | signals: leave this scope open (default: closed)\n"
"  --mkdir PATH        create the directory (mode 0700) first; only below your home or the runtime directory\n"
"  --tmpdir NAME       a private temporary directory for the program (TMPDIR points to it)\n"
"  --args ro|rw        files and directories named in the program's arguments become readable / writable\n"
"  --clean-env         pass only a short list of environment variables on (--keep-env NAME adds one; NAME* a prefix)\n"
"  --require           refuse to start when the kernel cannot enforce everything asked for (default)\n"
"  --best-effort       enforce what the kernel can, warn loudly about the rest, start anyway\n"
"  --keep-fds          keep inherited file descriptors above 2 (default: they are closed)\n"
"  --audit             ask the kernel to log the program's denials (kernel started with audit=1; Landlock ABI 7)\n"
"  --dry-run           check and show what would be applied; start nothing\n"
"  -v                  show what is applied (twice: also what is skipped)\n"
"  --assume-abi N      pretend the kernel only knows Landlock ABI N (testing)\n"
"  --assume-errata M   pretend the kernel has fixed only the errata in the bit mask M (testing)\n"
"  -h, --help          this text         --version\n"
"\n"
"Exit status: the program's own; 125 privos-box failed (nothing was started), 126 the program cannot be\n"
"executed, 127 not found. Letters in the plan: r read, l list, w write, t truncate, c create, d delete,\n"
"m move between directories, x execute, i device ioctl, s connect to a UNIX socket.\n", f);
}

static const char *optval(int argc, char **argv, int *i, const char *opt)
{
	size_t n = strlen(opt);
	const char *a = argv[*i];
	if (a[n] == '=')
		return a + n + 1;
	if (a[n] != 0)
		return NULL;
	if (*i + 1 >= argc)
		die("%s needs a value (see privos-box --help)", opt);
	return argv[++(*i)];
}

static bool is_opt(const char *a, const char *opt)
{
	size_t n = strlen(opt);
	return !strncmp(a, opt, n) && (a[n] == 0 || a[n] == '=');
}

static void cli_directive(const char *name, const char *value)
{
	char *t[2] = { (char *)name, (char *)value };
	directive("command line", 0, t, 2);
}

static void cli_directive_noarg(const char *name)
{
	char *t[1] = { (char *)name };
	directive("command line", 0, t, 1);
}

static void delegate(int argc, char **argv)
{
	const char *py = getenv("PRIVOS_BOX_PYTHON"), *helper = getenv("PRIVOS_BOX_HELPER");
	char self[PATH_MAX + 1];
	ssize_t n = readlink("/proc/self/exe", self, PATH_MAX);
	char **av = xmalloc((size_t)(argc + 4) * sizeof *av);
	int i, k = 0;
	if (n > 0) {
		self[n] = 0;
		setenv("PRIVOS_BOX_BIN", self, 1);
	}
	av[k++] = (char *)"python3";
	av[k++] = (char *)"-I";
	av[k++] = (char *)(helper && *helper ? helper : "/usr/lib/privos/box/box.py");
	for (i = 1; i < argc; i++)
		av[k++] = argv[i];
	av[k] = NULL;
	execv(py && *py ? py : "/usr/bin/python3", av);
	die("cannot start the helper %s: %s", av[2], strerror(errno));
}

/* Is the TCP Fast Open client switched on (net.ipv4.tcp_fastopen, bit 0)? On a kernel without erratum 4 it connects past the TCP port rules.
 * PRIVOS_BOX_TFO_SYSCTL: another file instead of /proc/sys/net/ipv4/tcp_fastopen (tests). If it cannot be read, assume it is on. */
static bool tfo_client_enabled(void)
{
	const char *p = getenv("PRIVOS_BOX_TFO_SYSCTL");
	char buf[32] = "";
	FILE *f = fopen(p && *p ? p : "/proc/sys/net/ipv4/tcp_fastopen", "r");
	if (!f)
		return true;
	if (!fgets(buf, sizeof buf, f)) {
		fclose(f);
		return true;
	}
	fclose(f);
	return (atoi(buf) & 1) != 0;
}

static void do_info(void)
{
	int errata = 0, abi = ll_abi(&errata);
	struct utsname u;
	if (assume_errata >= 0)
		errata &= assume_errata;
	char lsm[256] = "";
	FILE *f;
	if (assume_abi >= 0 && assume_abi < abi)
		abi = assume_abi;
	if (uname(&u) == 0)
		printf("kernel: %s\n", u.release);
	if ((f = fopen("/sys/kernel/security/lsm", "r"))) {
		if (fgets(lsm, sizeof lsm, f))
			lsm[strcspn(lsm, "\n")] = 0;
		fclose(f);
	}
	printf("lsm: %s\n", lsm[0] ? lsm : "unknown");
	if (abi < 0) {
		printf("landlock: %s\n", abi == -ENOSYS ? "not in this kernel" : abi == -EOPNOTSUPP ? "disabled at boot" : strerror(-abi));
		abi = 0;
	} else {
		printf("landlock: enabled\n");
	}
	printf("landlock-abi: %d\n", abi);
	printf("landlock-errata: 0x%x\n", errata);
	printf("fs-basic: %s\n", abi >= 1 ? "yes" : "no");
	printf("fs-refer: %s\n", abi >= 2 ? "yes" : "no");
	printf("fs-truncate: %s\n", abi >= 3 ? "yes" : "no");
	printf("net-tcp: %s\n", abi >= 4 ? "yes" : "no");
	printf("fs-ioctl-dev: %s\n", abi >= 5 ? "yes" : "no");
	printf("scope-abstract-unix: %s\n", abi >= 6 ? "yes" : "no");
	printf("scope-signal: %s\n", abi >= 6 ? "yes" : "no");
	printf("audit-flags: %s\n", abi >= 7 ? "yes" : "no");
	printf("fs-resolve-unix: %s\n", abi >= 9 ? "yes" : "no");
	printf("net-udp: %s\n", abi >= 10 ? "yes (kernel; not used by privos-box)" : "no");
	printf("tcp-fastopen: %s\n", errata & ERRATUM_TFO ? "covered by the TCP rules (erratum 4 is fixed)" :
	       tfo_client_enabled() ? "NOT covered by the TCP rules and switched ON (net.ipv4.tcp_fastopen): TCP connect rules can be bypassed" :
	       "not covered by the TCP rules, but the client is switched off (net.ipv4.tcp_fastopen): no way around the rules");
	printf("privos-box: %s\n", abi >= ABI_FULL ? "full protection available" : abi >= 1 ? "degraded (--require refuses to start, --best-effort warns)" : "no protection (--require refuses to start)");
}

/* name of the program for exec: PATH search like a shell, done before the restriction */
static char *find_prog(const char *name)
{
	const char *path = getenv("PATH");
	char *copy, *dir, *save = NULL, *found = NULL;
	if (strchr(name, '/'))
		return xstrdup(name);
	copy = xstrdup(path && *path ? path : "/usr/local/bin:/usr/bin:/bin");
	for (dir = strtok_r(copy, ":", &save); dir; dir = strtok_r(NULL, ":", &save)) {
		struct stat st;
		char *cand = xfmt("%s/%s", *dir ? dir : ".", name);
		if (stat(cand, &st) == 0 && S_ISREG(st.st_mode) && access(cand, X_OK) == 0) {
			found = cand;
			break;
		}
		free(cand);
	}
	free(copy);
	return found;
}

/* "file:///a/b%20c" -> "/a/b c"; NULL when it is not a local file URL */
static char *file_url_path(const char *u)
{
	const char *p;
	char *out, *w;
	if (strncmp(u, "file://", 7))
		return NULL;
	p = u + 7;
	if (!strncmp(p, "localhost/", 10))
		p += 9;
	if (*p != '/')
		return NULL;
	w = out = xmalloc(strlen(p) + 1);
	while (*p) {
		if (*p == '%' && isxdigit((unsigned char)p[1]) && isxdigit((unsigned char)p[2])) {
			char h[3] = { p[1], p[2], 0 };
			long c = strtol(h, NULL, 16);
			if (c == 0) {
				free(out);
				return NULL;
			}
			*w++ = (char)c;
			p += 3;
		} else {
			*w++ = *p++;
		}
	}
	*w = 0;
	return out;
}

static void rules_from_args(char **cmd)
{
	int i;
	enum kind k = args_mode == 'w' ? K_RW : K_RO;
	for (i = 1; cmd[i]; i++) {
		char *url = file_url_path(cmd[i]);
		const char *p = url ? url : cmd[i];
		char *abs, cwd[PATH_MAX];
		struct stat st;
		if (p[0] == '-' || !p[0] || stat(p, &st) < 0)
			goto next;
		if (p[0] == '/') {
			abs = xstrdup(p);
		} else {
			if (!getcwd(cwd, sizeof cwd))
				goto next;
			abs = xfmt("%s/%s", cwd, p);
		}
		{
			const char *err = "";
			if (strlen(abs) < PATH_MAX && norm_path(abs, &err) == 0 && nrules < MAXRULES)
				add_rule_literal(k, abs, "argument", i);
		}
		free(abs);
next:
		free(url);
	}
}

/* The program that is started, the interpreter of a script (#!) and the loader of an ELF program are what the kernel opens
 * to start it: they must be executable, or nothing could start at all. Everything else needs an exec rule. */
static const char *base_name(const char *p)
{
	const char *s = strrchr(p, '/');
	return s ? s + 1 : p;
}

static void exec_chain(const char *path, int level, const char *why)
{
	unsigned char hdr[256];
	char *real = realpath(path, NULL), *w;
	int fd, i;
	ssize_t n;
	if (!real || level > 4)
		return;
	add_rule_literal(K_EXEC, real, why, 0);
	fd = open(real, O_RDONLY | O_CLOEXEC | O_NOCTTY);
	if (fd < 0)
		goto out;
	n = read(fd, hdr, sizeof hdr - 1);
	if (n >= 64 && !memcmp(hdr, "\177ELF", 4) && hdr[4] == 2 && hdr[5] == 1) {
		uint64_t phoff;
		uint16_t phentsize, phnum;
		memcpy(&phoff, hdr + 32, 8);
		memcpy(&phentsize, hdr + 54, 2);
		memcpy(&phnum, hdr + 56, 2);
		for (i = 0; i < phnum && i < 64 && phentsize >= 56; i++) {
			unsigned char ph[56];
			uint32_t type;
			uint64_t off, filesz;
			if (pread(fd, ph, sizeof ph, (off_t)(phoff + (uint64_t)i * phentsize)) != (ssize_t)sizeof ph)
				break;
			memcpy(&type, ph, 4);
			memcpy(&off, ph + 8, 8);
			memcpy(&filesz, ph + 32, 8);
			if (type == 3 && filesz > 1 && filesz < PATH_MAX) {        /* PT_INTERP */
				char interp[PATH_MAX];
				if (pread(fd, interp, (size_t)filesz, (off_t)off) == (ssize_t)filesz) {
					interp[filesz - 1] = 0;
					exec_chain(interp, level + 1, "loader of the program");
				}
				break;
			}
		}
	} else if (n >= 3 && hdr[0] == '#' && hdr[1] == '!') {
		char *interp, *arg = NULL;
		hdr[n] = 0;
		for (w = (char *)hdr + 2; *w == ' ' || *w == '\t'; w++)
			;
		interp = w;
		while (*w && *w != ' ' && *w != '\t' && *w != '\n' && *w != '\r')
			w++;
		if (*w == ' ' || *w == '\t') {
			*w++ = 0;
			while (*w == ' ' || *w == '\t')
				w++;
			arg = w;
			while (*w && *w != '\n' && *w != '\r')
				w++;
		}
		*w = 0;
		if (*interp == '/') {
			exec_chain(interp, level + 1, "interpreter of the program");
			if (!strcmp(base_name(interp), "env") && arg) {        /* #!/usr/bin/env [-S] NAME: the program env starts */
				char *save = NULL, *word;
				for (word = strtok_r(arg, " \t", &save); word; word = strtok_r(NULL, " \t", &save)) {
					char *found;
					if (word[0] == '-' || strchr(word, '='))
						continue;
					found = find_prog(word);
					if (found)
						exec_chain(found, level + 1, "interpreter of the program");
					free(found);
					break;
				}
			}
		}
	}
	close(fd);
out:
	free(real);
}

static void close_fds(void)
{
	long max;
	int fd;
	if (syscall(__NR_close_range, 3U, ~0U, 0U) == 0)
		return;
	max = sysconf(_SC_OPEN_MAX);
	if (max < 0 || max > 65536)
		max = 65536;
	for (fd = 3; fd < max; fd++)
		close(fd);
}

int main(int argc, char **argv)
{
	int i, cmdi = -1;
	char **cmd;
	const char *sub = NULL;
	char *prog;
	const char *bad_exec_hint;
	char *deg[16];
	int ndeg = 0;

	if (argc >= 2 && argv[1][0] != '-') {
		sub = argv[1];
		if (!strcmp(sub, "apps") || !strcmp(sub, "set") || !strcmp(sub, "profiles") || !strcmp(sub, "wrap-desktop"))
			delegate(argc, argv);
		if (!strcmp(sub, "info")) {
			for (i = 2; i < argc; i++) {
				if (is_opt(argv[i], "--assume-abi")) {
					const char *v = optval(argc, argv, &i, "--assume-abi");
					assume_abi = v ? atoi(v) : 0;
				} else if (is_opt(argv[i], "--assume-errata")) {
					const char *v = optval(argc, argv, &i, "--assume-errata");
					assume_errata = v ? (int)strtol(v, NULL, 0) : 0;
				} else {
					die("info: unknown option %s", argv[i]);
				}
			}
			do_info();
			return 0;
		}
		if (!strcmp(sub, "check") || !strcmp(sub, "explain")) {
			if (argc < 3)
				die("%s needs at least one profile name or file", sub);
			dryrun = true;
			verbose = !strcmp(sub, "explain") ? 2 : 1;
			for (i = 2; i < argc; i++) {
				if (!strcmp(argv[i], "--best-effort"))
					best_effort = true;
				else if (is_opt(argv[i], "--assume-abi")) {
					const char *v = optval(argc, argv, &i, "--assume-abi");
					assume_abi = v ? atoi(v) : 0;
				} else if (is_opt(argv[i], "--assume-errata")) {
					const char *v = optval(argc, argv, &i, "--assume-errata");
					assume_errata = v ? (int)strtol(v, NULL, 0) : 0;
				} else
					add_profile_arg(argv[i]);
			}
			cmdi = argc;       /* no program */
			goto policy_ready;
		}
		if (!strcmp(sub, "help")) {
			usage(stdout);
			return 0;
		}
		die("unknown command \"%s\" (the program to run comes after --; see privos-box --help)", sub);
	}

	for (i = 1; i < argc; i++) {
		const char *a = argv[i], *v;
		if (!strcmp(a, "--")) {
			cmdi = i + 1;
			break;
		}
		if (!strcmp(a, "-h") || !strcmp(a, "--help")) {
			usage(stdout);
			return 0;
		}
		if (!strcmp(a, "--version")) {
			puts("privos-box " VERSION);
			return 0;
		}
		if (!strcmp(a, "-v")) {
			verbose++;
		} else if (!strcmp(a, "-vv")) {
			verbose += 2;
		} else if (!strcmp(a, "--require")) {
			best_effort = false;
		} else if (!strcmp(a, "--best-effort")) {
			best_effort = true;
		} else if (!strcmp(a, "--keep-fds")) {
			keep_fds = true;
		} else if (!strcmp(a, "--audit")) {
			want_audit = true;
		} else if (!strcmp(a, "--dry-run")) {
			dryrun = true;
		} else if (is_opt(a, "--profile")) {
			v = optval(argc, argv, &i, "--profile");
			if (!v || !*v)
				die("--profile needs a name");
			add_profile_arg(v);
		} else if (is_opt(a, "--ro") || is_opt(a, "--rw") || is_opt(a, "--exec") || is_opt(a, "--dev") || is_opt(a, "--socket")) {
			const char *name = is_opt(a, "--ro") ? "--ro" : is_opt(a, "--rw") ? "--rw" : is_opt(a, "--exec") ? "--exec" : is_opt(a, "--dev") ? "--dev" : "--socket";
			v = optval(argc, argv, &i, name);
			cli_directive(name + 2, v ? v : "");
		} else if (is_opt(a, "--connect-port")) {
			v = optval(argc, argv, &i, "--connect-port");
			cli_directive("connect-tcp", v ? v : "");
		} else if (is_opt(a, "--bind-port")) {
			v = optval(argc, argv, &i, "--bind-port");
			cli_directive("bind-tcp", v ? v : "");
		} else if (is_opt(a, "--allow")) {
			v = optval(argc, argv, &i, "--allow");
			cli_directive("allow", v ? v : "");
		} else if (is_opt(a, "--mkdir")) {
			v = optval(argc, argv, &i, "--mkdir");
			cli_directive("mkdir", v ? v : "");
		} else if (is_opt(a, "--tmpdir")) {
			v = optval(argc, argv, &i, "--tmpdir");
			cli_directive("tmpdir", v ? v : "");
		} else if (!strcmp(a, "--clean-env")) {
			cli_directive_noarg("clean-env");
		} else if (is_opt(a, "--keep-env")) {
			v = optval(argc, argv, &i, "--keep-env");
			cli_directive("keep-env", v ? v : "");
		} else if (is_opt(a, "--args")) {
			v = optval(argc, argv, &i, "--args");
			cli_directive("args", v ? v : "");
		} else if (is_opt(a, "--assume-abi")) {
			v = optval(argc, argv, &i, "--assume-abi");
			assume_abi = v ? atoi(v) : 0;
		} else if (is_opt(a, "--assume-errata")) {
			v = optval(argc, argv, &i, "--assume-errata");
			assume_errata = v ? (int)strtol(v, NULL, 0) : 0;
		} else {
			die("unknown option %s (the program to run comes after --; see privos-box --help)", a);
		}
	}
	if (cmdi < 0 || (!dryrun && cmdi >= argc))
		die("no program given: privos-box [OPTIONS] -- PROGRAM [ARGS...]");

policy_ready:
	cmd = (cmdi >= 0 && cmdi < argc) ? argv + cmdi : NULL;
	prog = NULL;
	if (cmd) {
		prog = find_prog(cmd[0]);
		if (!prog) {
			fprintf(stderr, "privos-box: %s: not found\n", cmd[0]);
			return EX_NOTFOUND;
		}
		exec_chain(prog, 0, "program");
	}
	if (cmd && args_mode)
		rules_from_args(cmd);

	/* what does this kernel offer */
	abi_real = ll_abi(&errata_eff);
	if (abi_real < 0)
		abi_real = 0;
	if (assume_errata >= 0)
		errata_eff &= assume_errata;
	abi_eff = abi_real;
	if (assume_abi >= 0 && assume_abi < abi_eff)
		abi_eff = assume_abi;

	/* what the policy needs */
	handled_fs = abi_eff >= 1 ? FS_ABI1 : 0;
	if (abi_eff >= 2)
		handled_fs |= FS_REFER;
	if (abi_eff >= 3)
		handled_fs |= FS_TRUNCATE;
	if (abi_eff >= 5)
		handled_fs |= FS_IOCTL_DEV;
	if (abi_eff >= 9)
		handled_fs |= FS_RESOLVE_UNIX;
	handled_net = 0;
	if (abi_eff >= 4) {
		if (c_declared)
			handled_net |= NET_CONNECT_TCP;
		if (b_declared)
			handled_net |= NET_BIND_TCP;
	}
	scoped_set = 0;
	if (abi_eff >= 6) {
		if (!allow_abstract)
			scoped_set |= SCOPE_ABSTRACT_UNIX;
		if (!allow_signals)
			scoped_set |= SCOPE_SIGNAL;
	}
	if (abi_eff < 1)
		deg[ndeg++] = xstrdup("ALL file access restrictions (Landlock is not available)");
	else {
		if (abi_eff < 3)
			deg[ndeg++] = xfmt("truncating files (needs Landlock ABI 3, have %d)", abi_eff);
		if (abi_eff < 5)
			deg[ndeg++] = xfmt("ioctl on devices (needs Landlock ABI 5, have %d)", abi_eff);
		if (abi_eff < 9)
			deg[ndeg++] = xfmt("connecting to UNIX sockets by path (needs Landlock ABI 9, have %d): the program can reach every socket its user can, such as the compositor's control socket and the root helpers", abi_eff);
	}
	if (abi_eff < 4 && (c_declared || b_declared))
		deg[ndeg++] = xfmt("the TCP port rules (needs Landlock ABI 4, have %d)", abi_eff);
	if (abi_eff >= 4 && c_declared && !(errata_eff & ERRATUM_TFO) && tfo_client_enabled())
		deg[ndeg++] = xstrdup("the TCP connect rules do not cover TCP Fast Open on this kernel (Landlock erratum 4 is not fixed) and net.ipv4.tcp_fastopen is on: "
				      "the program can connect to any port with sendto(MSG_FASTOPEN). Set net.ipv4.tcp_fastopen to 0, or use a newer kernel");
	if (abi_eff < 6 && !allow_abstract)
		deg[ndeg++] = xfmt("abstract UNIX socket scoping (needs Landlock ABI 6, have %d): the program can talk to the session bus and every other abstract socket", abi_eff);
	if (abi_eff < 6 && !allow_signals)
		deg[ndeg++] = xfmt("signal scoping (needs Landlock ABI 6, have %d): the program can signal all other processes of your user", abi_eff);

	if (ndeg && !best_effort) {
		fprintf(stderr, "privos-box: this kernel cannot enforce everything asked for (Landlock %s), refusing to start:\n",
			abi_eff ? xfmt("ABI %d", abi_eff) : "not available");
		for (i = 0; i < ndeg; i++)
			fprintf(stderr, "privos-box:   - %s\n", deg[i]);
		fputs("privos-box: --best-effort starts the program anyway, with less protection.\n", stderr);
		return EX_FAIL;
	}
	if (ndeg) {
		loud("WARNING: best-effort mode, this program runs with LESS protection than the profile asks for. Not enforced:");
		for (i = 0; i < ndeg; i++)
			loud("WARNING:   - %s", deg[i]);
	}

	if (dryrun || verbose)
		fprintf(stderr, "privos-box: Landlock ABI %d%s%s, profiles: %s\n", abi_eff, abi_eff != abi_real ? " (assumed)" : "",
			ndeg ? ", DEGRADED" : "", profile_names ? profile_names : "none (command line only)");

	/* directories the program needs, and its private temporary directory */
	if (!dryrun) {
		for (i = 0; i < nmkdirs; i++)
			mkdir_p(mkdirs[i]);
	} else {
		for (i = 0; i < nmkdirs; i++)
			fprintf(stderr, "  mkdir    %s\n", mkdirs[i]);
	}
	if (tmpdir_name) {
		if (dryrun) {
			fprintf(stderr, "  tmpdir   %s/privos-box/%s/tmp (TMPDIR)\n", v_runtime(), tmpdir_name);
		} else {
			tmp_path = make_tmpdir(tmpdir_name);
			add_rule_literal(K_RW, tmp_path, "tmpdir", 0);
		}
	}

	/* the ruleset */
	if (abi_eff >= 1 && !dryrun) {
		struct pb_ruleset_attr attr = { .handled_access_fs = handled_fs, .handled_access_net = handled_net, .scoped = scoped_set };
		rsfd = (int)syscall(__NR_landlock_create_ruleset, &attr, sizeof attr, 0U);
		if (rsfd < 0)
			die("landlock_create_ruleset failed: %s", strerror(errno));
	}
	for (i = 0; i < nrules; i++)
		apply_one(rules[i].kind, rules[i].path, rules[i].src, rules[i].line, rules[i].undef);
	apply_net();
	if (dryrun || verbose) {
		print_ports("TCP connect", handled_net & NET_CONNECT_TCP, cports, ncports);
		print_ports("TCP bind", handled_net & NET_BIND_TCP, bports, nbports);
		fprintf(stderr, "  abstract UNIX sockets: %s; signals: %s\n", (scoped_set & SCOPE_ABSTRACT_UNIX) ? "own processes only" : "not restricted",
			(scoped_set & SCOPE_SIGNAL) ? "own processes only" : "not restricted");
		fprintf(stderr, "  %d rule(s) applied, %d skipped; everything else is denied\n", nplan, nskipped);
	}
	if (dryrun) {
		if (sub && !strcmp(sub, "check"))
			printf("ok: %s\n", profile_names ? profile_names : "");
		return 0;
	}

	/* from here on there is no way back */
	if (prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0)
		die("cannot set no_new_privs: %s", strerror(errno));
	if (rsfd >= 0) {
		unsigned flags = (want_audit && abi_eff >= 7) ? LL_RESTRICT_SELF_LOG_NEW_EXEC_ON : 0;
		if (syscall(__NR_landlock_restrict_self, rsfd, flags) != 0) {
			if (errno == E2BIG)
				die("too many nested Landlock restrictions (the kernel allows 16 layers)");
			die("landlock_restrict_self failed: %s", strerror(errno));
		}
		close(rsfd);
	}
	if (!keep_fds)
		close_fds();

	/* the program */
	if (clean_env)
		clean_environment();
	if (tmp_path)
		setenv("TMPDIR", tmp_path, 1);
	setenv("PRIVOS_BOX", profile_names ? profile_names : "-", 1);
	bad_exec_hint = access(prog, X_OK) == 0 ? "denied by the sandbox: the profile has no exec rule for this program or for its loader or interpreter (see privos-box --dry-run -v)" : NULL;
	execv(prog, cmd);
	{
		int e = errno;
		if (e == EACCES && bad_exec_hint)
			fprintf(stderr, "privos-box: cannot execute %s: %s\n", prog, bad_exec_hint);
		else
			fprintf(stderr, "privos-box: cannot execute %s: %s\n", prog, strerror(e));
		return e == ENOENT ? EX_NOTFOUND : EX_NOEXEC;
	}
}
