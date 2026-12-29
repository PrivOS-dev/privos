/* privos-session - runs the desktop (Hyprland) and looks after it. It takes the place of Hyprland's own starter, start-hyprland, which knows nothing
 * of graphics drivers that fail and comes back after a crash with a bare desktop without the PrivOS shell.
 *
 *     privos-session [HYPRLAND [ARGUMENT ...]]        privos-desktop starts it; default: Hyprland
 *     privos-session --apart PROGRAM [ARGUMENT ...]   starts a program without the text console that it was called from, and waits for its end
 *
 * 1. It asks who draws: the graphics card or the processor. The root side, privos-graphics, has tried the card at the start of the computer and
 *    remembers when its driver failed (docs/HARDWARE.md). Without an answer everything is left to Mesa.
 * 2. It starts Hyprland and listens to what it says about itself (--watchdog-fd): "vax" it is up, "end" it ends on purpose, "lock" and "unlock".
 * 3. The desktop does not come up although the card is to draw, or dies within seconds: at once a second time, and the processor draws.
 * 4. The desktop dies later (a graphics driver that loses its card takes the desktop along): it is started again at once, and locked if it was
 *    locked. When that happens twice in ten minutes, the processor draws from then on. After five times it gives up.
 *
 * The new desktop finds out why it was started again in $XDG_RUNTIME_DIR/privos-again (one line of JSON; the shell reads it, locks the screen if it
 * was locked, says what happened, and removes the file). Exit status: 0 it ended on purpose, 1 there is no desktop.
 *
 * --apart: a program belongs to the text console of its session, and may switch the keyboard of this console on again (the desktop has switched it off). From then on it
 * would read there everything that is typed in any window, also the password of the lock screen. An app in a sandbox could do that as well: /dev/tty is in every sandbox.
 * So nothing of the desktop belongs to a console. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/signalfd.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#define MOST 5              /* so many times it may die ... */
static double within = 600, /* ... in so many seconds */
    up_card = 60,           /* seconds until it has to be up; the first start with a new driver builds its programs for the card */
    up_cpu = 120,
    early = 15;             /* a desktop that dies so soon has not really come up */

enum who { AUTO, CARD, SOFT };          /* AUTO: nobody told, or the card has nothing to draw with: Mesa decides, as ever */

static const char *sock;
static int conn = -1, sigs = -1;
static char devices[1024];
static enum who draw = AUTO;

static double now(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (double)t.tv_sec + (double)t.tv_nsec / 1e9;
}

/* ------------------------------------------------------------------------------------------------------------------------- the root side */
static bool dial(void) {
    struct sockaddr_un a = {.sun_family = AF_UNIX};
    if (conn >= 0)
        close(conn);
    conn = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (conn < 0 || strlen(sock) >= sizeof a.sun_path)
        return false;
    memcpy(a.sun_path, sock, strlen(sock) + 1);
    if (connect(conn, (struct sockaddr *)&a, sizeof a) == 0)
        return true;
    close(conn);
    conn = -1;
    return false;
}

/* The other side goes home when it has seen enough of a driver. What went wrong it has to know all the same: then with a new connection. */
static void tell(const char *word, bool must) {
    char line[32];
    int n = snprintf(line, sizeof line, "%s\n", word);
    if (!(conn >= 0 && send(conn, line, (size_t)n, MSG_NOSIGNAL) == n) && must && dial())
        (void)!send(conn, line, (size_t)n, MSG_NOSIGNAL);
}

/* the answer: "card [DEVICES]", "soft" or "auto"; it may take a while when somebody is very quick to log in */
static void ask(void) {
    char line[1024];
    size_t have = 0;
    double end = now() + 30;
    if (!dial())
        return;
    tell("begin", false);
    while (conn >= 0 && have < sizeof line - 1) {
        struct pollfd p = {.fd = conn, .events = POLLIN};
        double rest = end - now();
        if (rest <= 0 || poll(&p, 1, (int)(rest * 1000) + 1) < 1)
            return;
        ssize_t n = recv(conn, line + have, sizeof line - 1 - have, 0);
        if (n <= 0)
            return;
        have += (size_t)n;
        line[have] = 0;
        char *nl = strchr(line, '\n');
        if (!nl)
            continue;
        *nl = 0;
        if (!strncmp(line, "card", 4) && (!line[4] || line[4] == ' ')) {
            draw = CARD;
            if (line[4])
                snprintf(devices, sizeof devices, "%s", line + 5);
        } else if (!strcmp(line, "soft"))
            draw = SOFT;
        return;
    }
}

/* -------------------------------------------------------------------------------------------------------------------------- the desktop */
struct run {
    bool up, over, locked;      /* it was up; it said that it ends; it was locked at last */
    double since;               /* when it came up */
    int status;
};

/* what Hyprland said: one word per line */
static void listen_to(struct run *r, char *buf, size_t *have, int fd) {
    ssize_t n = read(fd, buf + *have, 255 - *have);
    if (n > 0)
        *have += (size_t)n;
    buf[*have] = 0;
    char *line = buf, *nl;
    while ((nl = strchr(line, '\n'))) {
        *nl = 0;
        if (!strcmp(line, "vax")) {
            if (!r->up)
                tell("up", false);
            r->up = true;
            r->since = now();
        } else if (!strcmp(line, "end"))
            r->over = true;
        else if (!strcmp(line, "lock"))
            r->locked = true;
        else if (!strcmp(line, "unlock"))
            r->locked = false;
        line = nl + 1;
    }
    *have = strlen(line);
    if (*have > 100)            /* (that is no word) */
        *have = 0;
    memmove(buf, line, *have);
}

static struct run run_desktop(char **argv, int argc, bool locked) {
    struct run r = {.locked = locked};
    int p[2];
    if (pipe2(p, O_CLOEXEC) != 0) {
        perror("privos-session: pipe");
        exit(1);
    }
    pid_t me = getpid(), pid = fork();
    if (pid == 0) {
        sigset_t none;
        char fd[16];
        char **args = calloc((size_t)argc + 8, sizeof *args);
        int n = 0;
        prctl(PR_SET_PDEATHSIG, SIGKILL);
        if (getppid() != me || !args)
            _exit(127);
        sigemptyset(&none);
        sigprocmask(SIG_SETMASK, &none, NULL);
        fcntl(p[1], F_SETFD, 0);
        snprintf(fd, sizeof fd, "%d", p[1]);
        args[n++] = argv[0];
        args[n++] = "--watchdog-fd";
        args[n++] = fd;
        if (locked) {
            /* it is locked before the first picture; the shell takes the lock over (privos-again). With a command, even one that does nothing, it may. */
            args[n++] = "--locked-cmd";
            args[n++] = "true";
        }
        for (int i = 1; i < argc; i++)
            args[n++] = argv[i];
        if (draw == SOFT) {
            setenv("LIBGL_ALWAYS_SOFTWARE", "1", 1);
            setenv("GBM_ALWAYS_SOFTWARE", "1", 1);
        }
        if (draw == CARD && devices[0])
            setenv("AQ_DRM_DEVICES", devices, 0);
        setenv("PRIVOS_DRAW", draw == CARD ? "card" : "cpu", 1);
        execvp(args[0], args);
        fprintf(stderr, "privos-session: %s: %s\n", args[0], strerror(errno));
        _exit(127);
    }
    if (pid < 0) {
        perror("privos-session: fork");
        exit(1);
    }
    close(p[1]);

    char buf[256];
    size_t have = 0;
    bool gone = false, pipe_open = true, stopping = false;
    double by = now() + (draw == CARD ? up_card : up_cpu), kill_at = 0;
    while (!gone) {
        struct pollfd f[2] = {{.fd = sigs, .events = POLLIN}, {.fd = pipe_open ? p[0] : -1, .events = POLLIN}};
        double t = now(), next = kill_at ? kill_at : !r.up ? by : 0;
        int wait = next ? (next > t ? (int)((next - t) * 1000) + 1 : 0) : -1;
        if (poll(f, 2, wait) < 0 && errno != EINTR)
            break;
        if (f[1].revents & POLLIN)
            listen_to(&r, buf, &have, p[0]);
        else if (f[1].revents)
            pipe_open = false;
        if (f[0].revents & POLLIN) {
            struct signalfd_siginfo si;
            if (read(sigs, &si, sizeof si) == sizeof si && si.ssi_signo != SIGCHLD && !stopping) {
                stopping = r.over = true;               /* somebody wants the session to end */
                kill(pid, SIGTERM);
                kill_at = now() + 8;
            }
        }
        while (!gone) {
            pid_t got = waitpid(-1, &r.status, WNOHANG);
            if (got <= 0)
                break;
            gone = got == pid;
        }
        t = now();
        if (!gone && !r.up && !kill_at && t >= by) {
            fprintf(stderr, "privos-session: the desktop does not come up\n");
            kill(pid, SIGABRT);
            kill_at = t + 5;
        } else if (!gone && kill_at && t >= kill_at) {
            kill(pid, SIGKILL);
            kill_at = t + 3600;
        }
    }
    if (pipe_open) {                    /* what it said last */
        fcntl(p[0], F_SETFL, O_NONBLOCK);
        listen_to(&r, buf, &have, p[0]);
    }
    close(p[0]);
    if (stopping)
        r.over = true;
    return r;
}

/* why the desktop is started again, for the shell */
static void note(const struct run *r, const char *why) {
    char path[512], text[128];
    const char *dir = getenv("XDG_RUNTIME_DIR");
    if (!dir || snprintf(path, sizeof path, "%s/privos-again", dir) >= (int)sizeof path)
        return;
    int n = snprintf(text, sizeof text, "{\"locked\": %s, \"why\": \"%s\", \"draw\": \"%s\"}\n", r->locked ? "true" : "false", why, draw == CARD ? "card" : "cpu");
    unlink(path);
    int fd = open(path, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (fd < 0)
        return;
    if (write(fd, text, (size_t)n) != n)
        unlink(path);
    close(fd);
}

static int apart(char **argv) {
    sigset_t s, before;
    sigemptyset(&s);
    sigaddset(&s, SIGCHLD);
    sigaddset(&s, SIGTERM);
    sigaddset(&s, SIGINT);
    sigaddset(&s, SIGHUP);
    sigprocmask(SIG_BLOCK, &s, &before);
    prctl(PR_SET_NAME, "privos-desktop");               /* (it waits in the place of that script) */
    pid_t me = getpid(), pid = fork();
    if (pid == 0) {
        prctl(PR_SET_PDEATHSIG, SIGTERM);
        int fd = open("/dev/null", O_RDONLY);
        if (getppid() != me || setsid() < 0 || fd < 0 || dup2(fd, 0) < 0)
            _exit(127);
        if (fd > 0)
            close(fd);
        sigprocmask(SIG_SETMASK, &before, NULL);
        execvp(argv[0], argv);
        fprintf(stderr, "privos-session: %s: %s\n", argv[0], strerror(errno));
        _exit(127);
    }
    if (pid < 0) {
        perror("privos-session: fork");
        return 1;
    }
    for (;;) {
        int sig = sigwaitinfo(&s, NULL), status;
        /* the console is gone, or somebody ends the session: everybody there hears it, as if they still belonged to it */
        if (sig > 0 && sig != SIGCHLD && kill(-pid, sig) != 0)
            kill(pid, sig);
        if (waitpid(pid, &status, WNOHANG) == pid)
            return WIFEXITED(status) ? WEXITSTATUS(status) : 128 + WTERMSIG(status);
    }
}

int main(int argc, char **argv) {
    static char *usual[] = {"Hyprland", NULL};
    if (argc > 2 && !strcmp(argv[1], "--apart"))
        return apart(argv + 2);
    char **what = argc > 1 ? argv + 1 : usual;
    int count = argc > 1 ? argc - 1 : 1;
    sigset_t s;
    prctl(PR_SET_PDEATHSIG, SIGTERM);
    sigemptyset(&s);
    sigaddset(&s, SIGCHLD);
    sigaddset(&s, SIGTERM);
    sigaddset(&s, SIGINT);
    sigaddset(&s, SIGHUP);
    sigprocmask(SIG_BLOCK, &s, NULL);
    sigs = signalfd(-1, &s, SFD_CLOEXEC | SFD_NONBLOCK);
    if (sigs < 0) {
        perror("privos-session: signalfd");
        return 1;
    }
    sock = getenv("PRIVOS_GRAPHICS_SOCK");
    if (!sock)
        sock = "/run/privos/graphics.sock";
    if (getenv("PRIVOS_SESSION_TIMES"))         /* (tests) */
        sscanf(getenv("PRIVOS_SESSION_TIMES"), "%lf %lf %lf %lf", &within, &up_card, &up_cpu, &early);
    if (getenv("LIBGL_ALWAYS_SOFTWARE") && !strcmp(getenv("LIBGL_ALWAYS_SOFTWARE"), "1"))
        draw = SOFT;                    /* somebody has decided it already */
    else
        ask();

    double died[MOST];
    int deaths = 0;
    bool locked = false;
    for (;;) {
        struct run r = run_desktop(what, count, locked);
        if (r.over || (r.up && WIFEXITED(r.status) && WEXITSTATUS(r.status) == 0)) {
            tell("end", false);
            return 0;
        }
        bool at_once = !r.up || now() - r.since < early;
        const char *why = r.up ? "crash" : "start";
        fprintf(stderr, "privos-session: the desktop %s (%s %d)\n", r.up ? "has crashed" : "did not start", WIFSIGNALED(r.status) ? "signal" : "exit status",
                WIFSIGNALED(r.status) ? WTERMSIG(r.status) : WEXITSTATUS(r.status));
        double t = now();
        int kept = 0;                   /* the deaths of the last ten minutes */
        for (int i = 0; i < deaths; i++)
            if (t - died[i] < within)
                died[kept++] = died[i];
        deaths = kept;
        died[deaths++] = t;
        if (draw == CARD) {
            if (at_once || deaths > 1) {
                tell(r.up ? "crashed" : "failed", true);
                draw = SOFT;
            }
        } else if (!r.up && draw == AUTO)
            draw = SOFT;                /* nobody told who draws, and it does not start: the processor can always */
        else if (!r.up || deaths >= MOST)
            return 1;
        locked = r.locked;
        note(&r, why);
        fprintf(stderr, "privos-session: once more%s\n", draw == SOFT ? ", and the processor draws" : "");
    }
}
