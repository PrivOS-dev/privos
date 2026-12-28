/* privos-memguard - ends the program that has eaten the memory, before the whole computer stands still.
 *
 * When the memory is full, Linux throws away whatever it can read again from the disk, the programs that are running too, and reads it again at once, and
 * again. For minutes nothing answers any more (measured without this program: more than four), and only then the kernel ends something. So this one looks
 * earlier. It costs nothing while there is room: it sleeps until the kernel says that programs wait for memory (/proc/pressure/memory), and then it measures
 * ten times a second, until that is over.
 *
 * What counts is the room that is really left: what is free or can be freed, and what swapping would bring. The swap space of PrivOS is compressed memory
 * (zram), so that is worth as much as the data can be made smaller: a lot for most programs, nothing at all for films, pictures and keys.
 *
 * It ends the program with the most memory, kindly first and after 0.7 seconds for good. Programs may say which of their processes shall go first
 * (/proc/PID/oom_score_adj: browsers do that for the tabs in the background), and that counts, so it is a tab and not the browser. The parts of the desktop get
 * a head start. What it has done stands for a minute in /run/privos/memory.json, for the user of that program
 * only: the desktop shows a notice.
 *
 *     privos-memguard            the service (privos-memguard.service, as root, with the rights to do just this)
 *     privos-memguard --look     says once what it sees, and whom it would end; does nothing */
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

#define NOTE "/run/privos/memory.json"
#define STEPS 32                        /* measurements that are kept, 100 ms from one to the next */

struct now {
    double at;                          /* seconds */
    long total, avail, swap, swap_free; /* kB */
    double some, full;                  /* seconds that programs have waited for memory: at least one of them, all of them */
    double orig, used;                  /* zram: what lies in there, and what it takes, in kB */
};
static struct now seen[STEPS];
static int count;                       /* how many of them are filled, seen[0] is the newest */
static int f_mem = -1, f_psi = -1, f_zram = -1;

static double clock_s(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (double)t.tv_sec + (double)t.tv_nsec / 1e9;
}

static void nap(int ms) {
    struct timespec t = {ms / 1000, (ms % 1000) * 1000000L};
    nanosleep(&t, NULL);
}

/* the files stay open: opening one takes memory, and there may be none */
static const char *text(int fd) {
    static char buf[8192];
    ssize_t n = fd < 0 ? -1 : pread(fd, buf, sizeof buf - 1, 0);
    buf[n > 0 ? n : 0] = 0;
    return buf;
}

static double after(const char *s, const char *word) {
    const char *p = strstr(s, word);
    return p ? strtod(p + strlen(word), NULL) : 0;
}

static void measure(void) {
    memmove(seen + 1, seen, sizeof seen - sizeof *seen);
    if (count < STEPS)
        count++;
    struct now *n = seen;
    memset(n, 0, sizeof *n);
    n->at = clock_s();
    const char *s = text(f_mem);
    n->total = (long)after(s, "MemTotal:");
    n->avail = (long)after(s, "MemAvailable:");
    n->swap = (long)after(s, "SwapTotal:");
    n->swap_free = (long)after(s, "SwapFree:");
    s = text(f_psi);
    const char *full = strstr(s, "full ");
    n->some = after(s, "total=") / 1e6;
    n->full = full ? after(full, "total=") / 1e6 : 0;
    double orig = 0, small = 0, used = 0;
    if (sscanf(text(f_zram), "%lf %lf %lf", &orig, &small, &used) == 3)
        n->orig = orig / 1024, n->used = used / 1024;
}

/* the measurement from (about) so many seconds ago, or NULL when there is none yet */
static const struct now *before(double s) {
    for (int i = 1; i < count; i++)
        if (seen[0].at - seen[i].at >= s - 0.05)
            return seen + i;
    return NULL;
}

static long least(long a, long b) { return a < b ? a : b; }

/* what a program could still get, in kB */
static double room(void) {
    const struct now *n = seen, *b = before(0.5);
    double part = 0.4;                  /* what a page takes after it was made smaller, of what it took before: a guess as long as there is nothing to go by */
    if (n->orig > 65536)
        part = n->used / n->orig;
    if (b && n->orig - b->orig > 16384) {               /* what goes in there right now says more than what lies in there */
        double p = (n->used - b->used) / (n->orig - b->orig);
        if (p > part)
            part = p;
    }
    if (part > 1)
        part = 1;
    double most = (double)(n->total - n->avail);        /* (no more than there is can be swapped) */
    double swap = (double)n->swap_free < most ? (double)n->swap_free : most;
    return (double)n->avail + swap * (1 - part);
}

/* is it time? -> why, or NULL. A program that swaps a lot and still gets on is left alone: then everything waits for memory for half of the time perhaps, and the
 * computer still answers at once (measured). When it stands still, that is nearly all of the time. */
static const char *why(void) {
    const struct now *n = seen, *b = before(3);
    if (n->total <= 0 || n->avail <= 0)
        return NULL;
    if (n->avail < least(n->total / 20, 400 << 10) && room() < (double)least(n->total * 2 / 25, 640 << 10))
        return "nothing is left";
    if (b && n->avail < least(n->total / 10, 1 << 20) && n->full - b->full > 0.85 * (n->at - b->at))
        return "everything waits";
    return NULL;
}

/* ------------------------------------------------------------------------------------------------------------------------- whom */
struct one {
    pid_t pid;
    long score;                         /* thousandths of the whole memory that ending it would free, and a bit more or less for what it says of itself */
    uid_t uid;
    long mb;
    char name[17];
    bool tab;                           /* a page of a browser */
};

static bool word_in(const char *w, const char *const *list) {
    for (; *list; list++)
        if (!strcmp(w, *list))
            return true;
    return false;
}

static bool proc(pid_t pid, const char *file, char *buf, size_t size) {
    char path[64];
    snprintf(path, sizeof path, "/proc/%d/%s", (int)pid, file);
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    ssize_t n = fd < 0 ? -1 : read(fd, buf, size - 1);
    if (fd >= 0)
        close(fd);
    buf[n > 0 ? n : 0] = 0;
    return n > 0;
}

/* the name of a process and its parent (from /proc/PID/stat: "12 (na me) S 1 ...") */
static pid_t parent(pid_t pid, char name[17]) {
    char s[512];
    name[0] = 0;
    if (!proc(pid, "stat", s, sizeof s))
        return 0;
    char *a = strchr(s, '('), *b = strrchr(s, ')');
    if (!a || !b || b < a)
        return 0;
    *b = 0;
    snprintf(name, 17, "%.16s", a + 1);
    return (pid_t)strtol(b + 4, NULL, 10);
}

static bool choose(struct one *best) {
    static const char *const desktop[] = {"Hyprland", "privos-session", "quickshell", "privos-desktop", "Xwayland", "dbus-daemon", "dbus-broker", "pipewire", "wireplumber",
                                          "pipewire-pulse", "seatd", "tor", "systemd", "systemd-journal", "systemd-udevd", "systemd-network", "systemd-logind", NULL};
    static const char *const tabs[] = {"Isolated Web Co", "Web Content", "Isolated Servic", "WebExtensions", "Privileged Cont", "Web COOP+COEP C", "file:// Content", "Preallocated Co", NULL};
    static const char *const between[] = {"forkserver", "Socket Process", "Utility Process", NULL};
    char s[4096];
    DIR *d = opendir("/proc");
    if (!d)
        return false;
    memset(best, 0, sizeof *best);
    for (struct dirent *e; (e = readdir(d));) {
        struct one o = {.pid = (pid_t)atoi(e->d_name)};
        if (o.pid <= 1 || o.pid == getpid() || !proc(o.pid, "status", s, sizeof s))
            continue;
        long kb = (long)(after(s, "\nRssAnon:") + after(s, "\nRssShmem:") + after(s, "\nVmSwap:"));
        o.uid = (uid_t)after(s, "\nUid:");
        o.mb = kb >> 10;
        if (o.mb < 40 || !proc(o.pid, "oom_score_adj", s, sizeof s) || atoi(s) <= -1000)        /* (ending a small one brings nothing) */
            continue;
        o.score = kb * 1000 / (seen->total + seen->swap) + atoi(s) / 4;
        parent(o.pid, o.name);
        if (word_in(o.name, desktop))
            o.score -= 250;
        if (!best->pid || o.score > best->score)
            *best = o;
    }
    closedir(d);
    if (!best->pid)
        return false;
    if (!(best->tab = word_in(best->name, tabs)))
        return true;
    for (pid_t up = best->pid, i = 0; up > 1 && i < 8; i++) {       /* the name of the browser: that of the first one above it that is no part of one */
        char name[17];
        up = parent(up, name);
        if (name[0] && !word_in(name, tabs) && !word_in(name, between)) {
            memcpy(best->name, name, sizeof name);
            break;
        }
    }
    return true;
}

/* ------------------------------------------------------------------------------------------------------------------------- what it does */
static void note(const struct one *o) {
    char name[64] = "", tmp[] = NOTE ".new";
    size_t k = 0;
    for (const char *p = o ? o->name : ""; *p && k < sizeof name - 1; p++)
        name[k++] = strchr("\"\\", *p) || (unsigned char)*p < 32 ? '_' : *p;
    unlink(tmp);
    int fd = open(tmp, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0400);
    if (fd < 0)
        return;
    if (o) {
        struct timespec t;
        clock_gettime(CLOCK_REALTIME, &t);
        dprintf(fd, "{\"at\": %lld, \"name\": \"%s\", \"tab\": %s, \"mb\": %ld}\n", (long long)t.tv_sec, name, o->tab ? "true" : "false", o->mb);
        if (fchown(fd, o->uid, 0))
            dprintf(2, "the notice: %s\n", strerror(errno));
    } else {
        dprintf(fd, "{}\n");
        fchmod(fd, 0444);
    }
    close(fd);
    rename(tmp, NOTE);
}

/* -> it is gone */
static bool gone(int fd, int ms) {
    struct pollfd p = {.fd = fd, .events = POLLIN};
    return poll(&p, 1, ms) > 0;
}

static bool end(const struct one *o, int patience) {
    int fd = (int)syscall(SYS_pidfd_open, o->pid, 0);
    if (fd < 0)
        return errno == ESRCH;
    bool done = syscall(SYS_pidfd_send_signal, fd, SIGTERM, NULL, 0) ? errno == ESRCH : gone(fd, patience);
    if (!done) {
        syscall(SYS_pidfd_send_signal, fd, SIGKILL, NULL, 0);
#ifdef SYS_process_mrelease
        syscall(SYS_process_mrelease, fd, 0);           /* (its memory comes back at once, even when the process itself is stuck) */
#endif
        done = gone(fd, 5000);
    }
    close(fd);
    return done;
}

int main(int argc, char **argv) {
    bool look = argc > 1 && !strcmp(argv[1], "--look");
    if (argc > 1 && !look) {
        dprintf(2, "usage: privos-memguard [--look]\n");
        return 2;
    }
    f_mem = open("/proc/meminfo", O_RDONLY | O_CLOEXEC);
    f_psi = open("/proc/pressure/memory", O_RDONLY | O_CLOEXEC);
    f_zram = open("/sys/block/zram0/mm_stat", O_RDONLY | O_CLOEXEC);
    struct one o;
    measure();
    if (look) {
        nap(500);
        measure();
        const char *w = why();
        printf("memory %ld MB, available %ld, swap space %ld, free %ld; real room %.0f MB; waited for memory: %.1f s, all at once %.1f s\n", seen->total >> 10, seen->avail >> 10, seen->swap >> 10,
               seen->swap_free >> 10, room() / 1024, seen->some, seen->full);
        printf("time to end something: %s\n", w ? w : "no");
        if (choose(&o))
            printf("the biggest: %s (%d), %ld MB, score %ld%s\n", o.name, (int)o.pid, o.mb, o.score, o.tab ? ", a tab of it" : "");
        return 0;
    }
    if (f_mem < 0 || seen->total <= 0) {
        dprintf(2, "there is no /proc/meminfo\n");
        return 1;
    }
    if (mlockall(MCL_CURRENT | MCL_FUTURE))             /* (this program must not wait for the disk itself) */
        dprintf(2, "mlockall: %s\n", strerror(errno));
    note(NULL);
    /* "wake me when programs have waited for memory for 50 ms within one second" */
    int wake = open("/proc/pressure/memory", O_RDWR | O_NONBLOCK | O_CLOEXEC);
    static const char want[] = "some 50000 1000000";
    if (wake >= 0 && write(wake, want, sizeof want) < 0) {
        dprintf(2, "no message from the kernel about full memory (%s): looking every 0.5 s\n", strerror(errno));
        close(wake);
        wake = -1;
    }
    double hot = 0,                                     /* until then it measures */
        noted = 0,                                      /* since then the notice is there */
        quiet = 0;                                      /* until then nothing is ended */
    int hits = 0;
    for (;;) {
        double t = clock_s();
        if (noted > 0 && t - noted > 60) {
            note(NULL);
            noted = 0;
        }
        if (t >= hot) {                                 /* there is room: sleep */
            struct pollfd p = {.fd = wake, .events = POLLPRI};
            int r = poll(&p, wake >= 0, wake < 0 ? 500 : noted > 0 ? (int)((noted + 60.1 - t) * 1000) : -1);
            if (wake >= 0 && r <= 0)
                continue;
            if (wake >= 0 && p.revents & (POLLERR | POLLNVAL)) {
                close(wake);
                wake = -1;
                continue;
            }
            hot = clock_s() + 3;
            count = hits = 0;                           /* (what was measured before the sleep says nothing now) */
        }
        measure();
        const struct now *b = before(1);
        if (seen->avail < seen->total / 8 && (wake < 0 || (b && seen->some - b->some > 0.02)))
            hot = clock_s() + 3;
        const char *w = seen->at < quiet ? NULL : why();
        bool now = w && room() < (double)seen->total / 40;      /* (twenty programs that all want more: there is no time to look twice, or to be kind for long) */
        hits = w ? hits + 1 : 0;
        if (hits < (now ? 1 : 2)) {
            nap(100);
            continue;
        }
        long avail = seen->avail, left = (long)(room() / 1024);
        t = clock_s();
        if (!choose(&o)) {
            dprintf(2, "the memory is full (%s), and no program has much of it\n", w);
            quiet = clock_s() + 10;
            continue;
        }
        bool done = end(&o, now ? 150 : 700);
        dprintf(2, "the memory was full (%s: %ld of %ld MB available, room for %ld MB): %s %s (%d), %ld MB, after %.1f s\n", w, avail >> 10, seen->total >> 10, left, done ? "ended" : "could not end",
                o.name, (int)o.pid, o.mb, clock_s() - t);
        if (done) {
            note(&o);
            noted = clock_s();
        }
        nap(now ? 30 : 200);
        count = hits = 0;
        quiet = clock_s() + (!done ? 3 : now ? 0 : 0.2);
        hot = clock_s() + 3;
    }
}
