/* privos-run - starts an app of the desktop in a control group of its own
 *
 *   privos-run ID COMMAND [ARGUMENT ...]          ID: the name of its launcher entry, without ".desktop"
 *
 * Whatever belongs to one app is then in /sys/fs/cgroup/privosapps.slice/app-<ID>-<number>.scope: the firewall knows from that which app a packet
 * comes from (Tor, the VPN or nothing: privos-net), the net watcher counts per app, and the app lock knows whose window it is.
 * The group is made by a root helper (apps-handler, /run/privos/apps.sock), because a program of the user must not be able to leave it.
 * This program has no special rights. It is static and asks before it reads anything: the helper checks that it really is this program that asks.
 *
 * Without the helper (a rescue system) an ordinary app starts all the same and goes through Tor like everything else. An app that is listed in
 * /etc/privos/apps.conf (VPN or blocked) does not: it could otherwise go where it should not. The Private session may not talk to the helper: the
 * list belongs to the normal desktop, and there everything goes through Tor.
 * The app finds its ID in PRIVOS_APP (starters like `zen` see from it that they are in the group already) and its way in PRIVOS_NET: tor or vpn. */
#define _GNU_SOURCE
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <sys/un.h>
#include <unistd.h>

#define SOCKET "/run/privos/apps.sock"
#define LIST "/etc/privos/apps.conf"

extern char **environ;

/* what an app that may use the VPN gets from the environment: nothing that makes a program load other code (LD_PRELOAD, PYTHONPATH, BASH_ENV ...) */
static const char *const ENV_OK[] = {
    "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LANGUAGE", "LC_", "TZ", "TERM", "TMPDIR", "WAYLAND_DISPLAY", "DISPLAY", "DBUS_SESSION_BUS_ADDRESS",
    "XDG_RUNTIME_DIR", "XDG_SESSION_TYPE", "XDG_CURRENT_DESKTOP", "XDG_SESSION_DESKTOP", "XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME",
    "XDG_DATA_DIRS", "XDG_CONFIG_DIRS", "XCURSOR_THEME", "XCURSOR_SIZE", "HYPRLAND_INSTANCE_SIGNATURE", "PRIVOS_CPUS", "PRIVOS_DRAW",
    "XDG_ACTIVATION_TOKEN", "ELECTRON_OZONE_PLATFORM_HINT", "LIBGL_ALWAYS_SOFTWARE", "MESA_SHADER_CACHE_MAX_SIZE", NULL };

static void clean_environment(void)
{
    char **out = environ;
    for (char **e = environ; *e; ++e) {
        const char *eq = strchr(*e, '=');
        size_t n = eq ? (size_t)(eq - *e) : 0;
        for (int i = 0; n && ENV_OK[i]; ++i) {
            size_t l = strlen(ENV_OK[i]);
            if ((l == n || (ENV_OK[i][l - 1] == '_' && l < n)) && !strncmp(*e, ENV_OK[i], l)) { *out++ = *e; break; }
        }
    }
    *out = NULL;
    setenv("PATH", "/usr/local/bin:/usr/bin:/usr/sbin", 1);
}

static int listed(const char *id)
{
    char line[512];
    size_t n = strlen(id);
    FILE *f = fopen(LIST, "r");
    if (!f) return 0;
    while (fgets(line, sizeof line, f))
        if (!strncmp(line, id, n) && (line[n] == ' ' || line[n] == '\t')) { fclose(f); return 1; }
    fclose(f);
    return 0;
}

/* -> 0 and the answer of the helper ("ok tor", "ok vpn", "no REASON", ...), 1 when this user may not ask, -1 when nobody answers */
static int ask(const char *id, char *answer, size_t size)
{
    struct sockaddr_un a = { .sun_family = AF_UNIX, .sun_path = SOCKET };
    struct timeval t = { .tv_sec = 15 };
    char line[160];
    size_t got = 0;
    int s = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (s < 0) return -1;
    setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, &t, sizeof t);
    int n = snprintf(line, sizeof line, "start %s\n", id);
    if (connect(s, (struct sockaddr *)&a, sizeof a)) { int may_not = errno == EACCES; close(s); return may_not ? 1 : -1; }
    if (send(s, line, n, MSG_NOSIGNAL) != n) { close(s); return -1; }
    while (got < size - 1) {
        ssize_t r = recv(s, answer + got, size - 1 - got, 0);
        if (r < 0 && errno == EINTR) continue;
        if (r <= 0) break;
        got += r;
        if (memchr(answer, '\n', got)) break;
    }
    close(s);
    answer[got] = 0;
    answer[strcspn(answer, "\n")] = 0;
    return got ? 0 : -1;
}

/* a sentence for the person, as a notification of the desktop (in a process of its own: the app does not wait for it) */
static void say(const char *what, const char *id)
{
    if (fork() == 0) {
        execl("/usr/bin/privos-net", "privos-net", "say", what, id, (char *)NULL);
        _exit(127);
    }
}

int main(int argc, char **argv)
{
    char answer[200] = "";
    if (argc > 2 && !strcmp(argv[2], "--")) { memmove(argv + 2, argv + 3, (argc - 2) * sizeof *argv); --argc; }
    if (argc < 3 || !argv[1][0] || strlen(argv[1]) > 100 || strspn(argv[1], "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._-") != strlen(argv[1])) {
        fprintf(stderr, "usage: privos-run ID COMMAND [ARGUMENT ...]\n");
        return 2;
    }
    int asked = ask(argv[1], answer, sizeof answer);
    if (asked) {
        if (asked < 0 && listed(argv[1])) { say("no-service", argv[1]); fprintf(stderr, "privos-run: the service for apps does not answer, and %s is on its list\n", argv[1]); return 1; }
    } else if (!strncmp(answer, "no ", 3)) {
        say(answer + 3, argv[1]);
        fprintf(stderr, "privos-run: %s: %s\n", argv[1], answer + 3);
        return 1;
    } else if (!strncmp(answer, "ok vpn", 6)) {
        clean_environment();
        if (!strcmp(answer, "ok vpn-off")) say("vpn-off", argv[1]);
    }
    setenv("PRIVOS_APP", argv[1], 1);
    if (asked) unsetenv("PRIVOS_NET"); else setenv("PRIVOS_NET", strncmp(answer, "ok vpn", 6) ? "tor" : "vpn", 1);
    execvp(argv[2], argv + 2);
    say("not-found", argv[1]);
    fprintf(stderr, "privos-run: %s: %s\n", argv[2], strerror(errno));
    return 127;
}
