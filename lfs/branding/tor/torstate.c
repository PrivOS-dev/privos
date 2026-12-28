/* torstate: tells the desktop whether Tor is connected.
 *
 * The bar and Settings run as the desktop user, and that user must not reach Tor's control socket: whoever can talk to it can ask Tor for
 * the real address or switch it off. This program can. It runs as the user "tor" (privos-torstate.service), asks Tor four harmless
 * questions and writes the answer as one line into a file that everybody may read:
 *
 *     connecting N    Tor is building its connection, N percent (100: it knows the network but has no circuit yet, or the computer has
 *                     just come into a network and nothing has been heard in it so far)
 *     ready 100       Tor has a circuit: programs can reach the network
 *     offline N       nothing gets through: the computer has no network (the cable is out, the Wi-Fi is gone), or nobody answers any more
 *
 * For the last one Tor alone is a poor witness: many minutes after the cable is out it still believes in the connections it has. The
 * kernel knows better. So this process sleeps until one of three things happens: Tor says that something changed; the kernel says that
 * something changed in the network (then it looks whether there is still a way out, a default route); or ten seconds are over. Then it
 * looks at the kernel's list of connections: does anybody still confirm what Tor sends? Only if not, it asks Tor whether anything has
 * come in at all, because one dead relay among living ones means nothing.
 *
 * When Tor ends this process ends too, and systemd removes the folder with the file. No file: no Tor.
 *
 *     torstate SOCKET FILE [TABLE SECONDS]        (the last two are for the tests: instead of /proc/net/tcp and 10)
 */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/netlink.h>
#include <linux/rtnetlink.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>

static const char HELLO[] = "AUTHENTICATE\r\nSETEVENTS STATUS_CLIENT NETWORK_LIVENESS\r\n";
static const char ASK[] = "GETINFO status/bootstrap-phase status/circuit-established network-liveness traffic/read\r\n";

struct tor {                                /* what Tor said last */
    int percent, circuit, live;
    long long read;                         /* bytes that came in since it started */
    int asked, changed, part, answers;      /* a question is out; something changed since; half an answer is here; whole answers so far */
};

static int say(int fd, const char *text)
{
    size_t left = strlen(text);
    while (left > 0) {
        ssize_t n = send(fd, text, left, MSG_NOSIGNAL);
        if (n < 0 && errno == EINTR)
            continue;
        if (n <= 0)
            return -1;
        text += n;
        left -= (size_t)n;
    }
    return 0;
}

/* Tor makes its socket a moment after it starts: try twice a second */
static int dial(const char *path, int tries)
{
    struct sockaddr_un a = { .sun_family = AF_UNIX };
    if (strlen(path) >= sizeof a.sun_path) {
        errno = ENAMETOOLONG;
        return -1;
    }
    memcpy(a.sun_path, path, strlen(path) + 1);
    for (;;) {
        int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
        if (fd < 0)
            return -1;
        if (connect(fd, (struct sockaddr *)&a, sizeof a) == 0)
            return fd;
        int e = errno;
        close(fd);
        errno = e;
        if (--tries <= 0)
            return -1;
        nanosleep(&(struct timespec){ .tv_nsec = 500000000L }, NULL);
    }
}

/* the whole line or the old one, never half of it: a new file takes the place of the old */
static int publish(const char *file, const char *word, int percent)
{
    static char last[48];
    char line[48], tmp[4096];
    int n = snprintf(line, sizeof line, "%s %d\n", word, percent);
    if (strcmp(line, last) == 0)
        return 0;
    if (snprintf(tmp, sizeof tmp, "%s.new", file) >= (int)sizeof tmp)
        return -1;
    int fd = open(tmp, O_WRONLY | O_CREAT | O_TRUNC | O_NOFOLLOW | O_CLOEXEC, 0644);
    if (fd < 0)
        return -1;
    int bad = write(fd, line, (size_t)n) != n || fchmod(fd, 0644) != 0;
    if (close(fd) != 0 || bad || rename(tmp, file) != 0) {
        unlink(tmp);
        return -1;
    }
    memcpy(last, line, sizeof last);
    return 0;
}

static const char *after(const char *line, const char *start)
{
    size_t n = strlen(start);
    return strncmp(line, start, n) == 0 ? line + n : NULL;
}

/* one line from Tor; -1: it refuses */
static int take(struct tor *tor, const char *l)
{
    const char *v;
    if ((v = after(l, "250-status/bootstrap-phase="))) {
        const char *p = strstr(v, "PROGRESS=");
        long n = p ? strtol(p + 9, NULL, 10) : 0;
        tor->percent = n < 0 ? 0 : n > 100 ? 100 : (int)n;
        tor->part = 1;
    } else if ((v = after(l, "250-status/circuit-established="))) {
        tor->circuit = *v == '1';
        tor->part = 1;
    } else if ((v = after(l, "250-network-liveness="))) {
        tor->live = strncmp(v, "up", 2) == 0;
        tor->part = 1;
    } else if ((v = after(l, "250-traffic/read="))) {
        tor->read = strtoll(v, NULL, 10);
        tor->part = 1;
    } else if (after(l, "250 ") && tor->part) {
        tor->part = tor->asked = 0;
        tor->answers++;
    } else if (after(l, "650")) {
        tor->changed = 1;
    } else if (*l == '4' || *l == '5') {
        fprintf(stderr, "torstate: Tor refused: %s\n", l);
        return -1;
    }
    return 0;
}

/* everything that is there from Tor, line by line; -1: Tor is gone, or it refuses */
static int hear(struct tor *tor, int fd)
{
    static char in[1024];
    static size_t have;
    static int rest;                        /* what comes is the rest of a line that was too long: nobody needs it */
    ssize_t n = read(fd, in + have, sizeof in - 1 - have);
    if (n < 0 && errno == EINTR)
        return 0;
    if (n <= 0)
        return -1;
    have += (size_t)n;
    char *l = in, *stop = in + have;
    while (l < stop) {
        char *end = memchr(l, '\n', (size_t)(stop - l));
        if (!end && (l > in || have < sizeof in - 1))
            break;                          /* the end of this line is still on its way */
        *(end ? end : stop) = '\0';
        if (!rest && take(tor, l))
            return -1;
        rest = !end;
        l = end ? end + 1 : stop;
    }
    have = (size_t)(stop - l);
    memmove(in, l, have);
    return 0;
}

static double now(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (double)t.tv_sec + (double)t.tv_nsec / 1e9;
}

/* the kernel's news about cards, addresses and routes */
static int watch_network(void)
{
    struct sockaddr_nl a = { .nl_family = AF_NETLINK, .nl_groups = RTMGRP_LINK | RTMGRP_IPV4_IFADDR | RTMGRP_IPV4_ROUTE };
    int fd = socket(AF_NETLINK, SOCK_RAW | SOCK_CLOEXEC | SOCK_NONBLOCK, NETLINK_ROUTE);
    if (fd >= 0 && bind(fd, (struct sockaddr *)&a, sizeof a) != 0) {
        close(fd);
        fd = -1;
    }
    return fd;
}

/* is there a way out of this computer? (IPv4: this Tor uses nothing else) */
static int way_out(void)
{
    FILE *f = fopen("/proc/net/route", "re");
    char l[512];
    int out = 0;
    if (!f)
        return 1;                           /* nobody knows: believe Tor */
    while (fgets(l, sizeof l, f)) {
        unsigned to, flags, mask;
        if (sscanf(l, "%*s %x %*x %x %*d %*d %*d %x", &to, &flags, &mask) == 3 && to == 0 && mask == 0 && (flags & 0x201) == 1)
            out = 1;                        /* 1: in use, 0x200: a route that says "no" */
    }
    fclose(f);
    return out;
}

/* How many of Tor's connections get no answer? What nobody confirms the kernel sends again, after 0.2, 0.4, 0.8 ... seconds: six times is
 * about 15 seconds of silence. For a connection that is being made it is 1, 2, 4 ... seconds: three times is 7 seconds. */
static int unanswered(const char *table)
{
    FILE *f = fopen(table, "re");
    char l[512];
    int n = 0;
    while (f && fgets(l, sizeof l, f)) {
        unsigned to, state, again, uid;
        if (sscanf(l, "%*d: %*x:%*x %x:%*x %x %*x:%*x %*x:%*x %x %u", &to, &state, &again, &uid) == 4 && uid == getuid()
            && ntohl(to) >> 24 != 127 && ((state == 1 && again >= 6) || (state == 2 && again >= 3)))
            n++;
    }
    if (f)
        fclose(f);
    return n;
}

int main(int argc, char **argv)
{
    if (argc != 3 && argc != 5) {
        fputs("usage: torstate SOCKET FILE\n", stderr);
        return 2;
    }
    const char *table = argc == 5 ? argv[3] : "/proc/net/tcp";
    const double pause = argc == 5 ? strtod(argv[4], NULL) : 10;
    int net = watch_network();
    int fd = dial(argv[1], 60);
    if (fd < 0 || say(fd, HELLO) || say(fd, ASK)) {
        fprintf(stderr, "torstate: Tor's control socket: %s\n", strerror(errno));
        return 1;
    }
    struct tor tor = { .asked = 1 };
    int route = way_out(), answers = 0;
    int stuck = 0, silent = 0, fresh = 0;   /* connections without an answer; nothing at all comes in; a network that is new */
    long long heard = -1;                   /* what had come in when that was last looked at (-1: no reason to look), and when it last grew */
    double since = 0, next = now() + pause;
    for (;;) {
        struct pollfd p[2] = { { .fd = fd, .events = POLLIN }, { .fd = net, .events = POLLIN } };
        double t = now();
        if (poll(p, 2, next > t ? (int)((next - t) * 1000) + 1 : 0) < 0 && errno != EINTR)
            return 1;
        t = now();
        if (p[0].revents && hear(&tor, fd))
            return 1;
        if (p[1].revents) {
            char news[8192];
            while (recv(net, news, sizeof news, 0) > 0)
                ;                           /* what exactly changed does not matter */
        }
        if (p[1].revents || t >= next) {
            int out = way_out();
            if (out != route) {             /* gone, or back: perhaps in another network, where Tor's old connections lead nowhere */
                route = fresh = out;
                stuck = silent = 0;
                heard = -1;
                next = t;
            }
        }
        if (t >= next) {
            stuck = route && unanswered(table) > 0;
            next = t + (silent || fresh ? pause / 5 : pause);
            if (stuck || silent || fresh)
                tor.changed = 1;
        }
        if (!stuck && !silent && !fresh) {
            heard = -1;
        } else if (tor.answers != answers) {
            if (heard < 0) {
                heard = tor.read;
                since = t;
            } else if (tor.read != heard) { /* somebody is there */
                heard = tor.read;
                since = t;
                silent = fresh = 0;
            } else if (stuck && t - since >= 2 * pause) {
                silent = 1;
                fresh = 0;
            } else if (!stuck && t - since >= 3 * pause) {
                fresh = 0;                  /* nothing came in, but nothing was sent in vain either: believe Tor */
                heard = -1;
            }
        }
        answers = tor.answers;
        if (answers > 0 && !tor.part) {
            const char *word = !route || silent ? "offline" : tor.percent < 100 ? "connecting" : !tor.live ? "offline"
                             : tor.circuit && !fresh ? "ready" : "connecting";
            if (publish(argv[2], word, tor.percent)) {
                fprintf(stderr, "torstate: %s: %s\n", argv[2], strerror(errno));
                return 1;
            }
        }
        if (tor.changed && !tor.asked) {
            tor.changed = 0;
            tor.asked = 1;
            if (say(fd, ASK))
                return 1;
        }
    }
}
