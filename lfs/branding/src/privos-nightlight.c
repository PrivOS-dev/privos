/* privos-nightlight: warmer colours on every screen (Settings > Displays > Night light).
 *
 *     privos-nightlight              started by the shell (NightLight.qml); it reads lines from its standard input:
 *                                        KELVIN [MS]     go to this colour temperature, within MS milliseconds (default 1500)
 *                                    6500 is neutral. When the input ends, the program ends, and Hyprland puts the colours back by itself.
 *     privos-nightlight --table K    print the three factors for red, green and blue and exit (for the tests)
 *
 * The colours are changed by the graphics card (its gamma table), through the Wayland protocol wlr-gamma-control. That costs nothing while
 * nothing changes, and a screenshot keeps its real colours. After every change in the list of screens it prints
 *     screens WORKING FAILED
 * so that the shell can take another way where the card cannot do it (a virtual machine, for instance).
 */
#define _GNU_SOURCE
#include <errno.h>
#include <math.h>
#include <poll.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
#include <wayland-client.h>
#include "wlr-gamma-control-unstable-v1-client-protocol.h"

#define COLD 6500
#define WARM 1700

struct screen {
    struct wl_list link;
    uint32_t name;
    struct wl_output *output;
    struct zwlr_gamma_control_v1 *gamma;
    uint32_t size;                  /* entries of the card's table for one colour; 0: not known yet */
    bool failed;
};

static struct wl_list screens;
static struct zwlr_gamma_control_manager_v1 *manager;
static double now[3] = {1, 1, 1}, from[3] = {1, 1, 1}, to[3] = {1, 1, 1};
static int64_t begun, lasts;        /* the movement from `from` to `to`: when it began (ms), how long it takes (0: at rest) */
static int told_ok = -1, told_bad = -1;

static int64_t ms(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (int64_t)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

/* the white of a black body (Kim et al. 2002) and of daylight (CIE), as x and y of the CIE 1931 diagram */
static void of_body(double t, double *x, double *y) {
    *x = -0.2661239e9 / (t * t * t) - 0.2343589e6 / (t * t) + 0.8776956e3 / t + 0.179910;
    if (t < 2222) *y = -1.1063814 * pow(*x, 3) - 1.34811020 * *x * *x + 2.18555832 * *x - 0.20219683;
    else *y = -0.9549476 * pow(*x, 3) - 1.37418593 * *x * *x + 2.09137015 * *x - 0.16748867;
}
static void of_day(double t, double *x, double *y) {
    *x = 0.244063 + 0.09911e3 / t + 2.9678e6 / (t * t) - 4.6070e9 / (t * t * t);
    *y = -3 * *x * *x + 2.870 * *x - 0.275;
}

/* how much of red, green and blue is left at this colour temperature (0 .. 1, the largest is 1) */
static void factors(int kelvin, double c[3]) {
    c[0] = c[1] = c[2] = 1;
    if (kelvin >= COLD) return;
    double t = kelvin < WARM ? WARM : kelvin, x, y;
    if (t >= 4000) of_day(t, &x, &y);
    else if (t <= 2500) of_body(t, &x, &y);
    else {                                          /* from one curve to the other without a jump */
        double bx, by, k = (t - 2500) / 1500;
        of_day(t, &x, &y);
        of_body(t, &bx, &by);
        x = k * x + (1 - k) * bx;
        y = k * y + (1 - k) * by;
    }
    double X = x / y, Z = (1 - x - y) / y;
    double l[3] = {3.2404542 * X - 1.5371385 - 0.4985314 * Z, -0.9692660 * X + 1.8760108 + 0.0415560 * Z, 0.0556434 * X - 0.2040259 + 1.0572252 * Z};
    double top = fmax(l[0], fmax(l[1], l[2]));
    for (int i = 0; i < 3; ++i) {
        double v = fmin(1, fmax(0, l[i] / top));
        c[i] = v <= 0.0031308 ? 12.92 * v : 1.055 * pow(v, 1 / 2.4) - 0.055;        /* the screen's own curve (sRGB) */
    }
}

static void paint(struct screen *s) {
    if (!s->gamma || s->failed || s->size < 2) return;
    size_t bytes = (size_t)s->size * 3 * sizeof(uint16_t);
    int fd = memfd_create("privos-nightlight", MFD_CLOEXEC);
    if (fd < 0) return;
    uint16_t *table = malloc(bytes);
    if (table) {
        for (int c = 0; c < 3; ++c)
            for (uint32_t i = 0; i < s->size; ++i)
                table[(size_t)c * s->size + i] = (uint16_t)lround(65535.0 * i / (s->size - 1) * now[c]);
        if (write(fd, table, bytes) == (ssize_t)bytes && lseek(fd, 0, SEEK_SET) == 0) zwlr_gamma_control_v1_set_gamma(s->gamma, fd);
        free(table);
    }
    close(fd);
}
static void paint_all(void) {
    struct screen *s;
    wl_list_for_each(s, &screens, link) paint(s);
}

static void tell(void) {
    struct screen *s;
    int ok = 0, bad = 0;
    wl_list_for_each(s, &screens, link) {
        if (s->failed) ++bad;
        else if (s->size > 1) ++ok;
        else return;                                /* one has not answered yet */
    }
    if (ok == told_ok && bad == told_bad) return;
    told_ok = ok;
    told_bad = bad;
    printf("screens %d %d\n", ok, bad);
    fflush(stdout);
}

static void on_size(void *data, struct zwlr_gamma_control_v1 *g, uint32_t size) {
    (void)g;
    struct screen *s = data;
    s->size = size;
    paint(s);
    tell();
}
static void on_failed(void *data, struct zwlr_gamma_control_v1 *g) {
    struct screen *s = data;
    s->failed = true;
    s->gamma = NULL;
    zwlr_gamma_control_v1_destroy(g);
    tell();
}
static const struct zwlr_gamma_control_v1_listener gamma_events = {.gamma_size = on_size, .failed = on_failed};

static void take(struct screen *s) {
    if (!manager || s->gamma || s->failed) return;
    s->gamma = zwlr_gamma_control_manager_v1_get_gamma_control(manager, s->output);
    zwlr_gamma_control_v1_add_listener(s->gamma, &gamma_events, s);
}

static void on_global(void *data, struct wl_registry *reg, uint32_t name, const char *interface, uint32_t version) {
    (void)data;
    (void)version;
    struct screen *s;
    if (strcmp(interface, wl_output_interface.name) == 0) {
        if (!(s = calloc(1, sizeof *s))) return;
        s->name = name;
        s->output = wl_registry_bind(reg, name, &wl_output_interface, 1);
        wl_list_insert(&screens, &s->link);
        take(s);
    } else if (strcmp(interface, zwlr_gamma_control_manager_v1_interface.name) == 0) {
        manager = wl_registry_bind(reg, name, &zwlr_gamma_control_manager_v1_interface, 1);
        wl_list_for_each(s, &screens, link) take(s);
    }
}
static void on_remove(void *data, struct wl_registry *reg, uint32_t name) {
    (void)data;
    (void)reg;
    struct screen *s, *next;
    wl_list_for_each_safe(s, next, &screens, link) {
        if (s->name != name) continue;
        if (s->gamma) zwlr_gamma_control_v1_destroy(s->gamma);
        wl_output_destroy(s->output);
        wl_list_remove(&s->link);
        free(s);
        tell();
        return;
    }
}
static const struct wl_registry_listener registry_events = {.global = on_global, .global_remove = on_remove};

/* one line of the input. Anything that is not "KELVIN [MS]" is left out */
static void command(const char *line) {
    int kelvin, time = 1500;
    if (sscanf(line, "%d %d", &kelvin, &time) < 1 || kelvin < 1000 || kelvin > 10000) return;
    memcpy(from, now, sizeof from);
    factors(kelvin, to);
    lasts = time < 0 ? 0 : time > 60000 ? 60000 : time;
    begun = ms();
    if (lasts == 0) {
        memcpy(now, to, sizeof now);
        paint_all();
    }
}

/* the next step of a movement; how long the program may sleep then (-1: until something happens) */
static int step(void) {
    if (lasts == 0) return -1;
    double k = (double)(ms() - begun) / (double)lasts;
    if (k >= 1) {
        k = 1;
        lasts = 0;
    }
    k = k * k * (3 - 2 * k);
    for (int i = 0; i < 3; ++i) now[i] = from[i] + (to[i] - from[i]) * k;
    paint_all();
    return lasts ? 40 : -1;
}

int main(int argc, char **argv) {
    if (argc == 3 && strcmp(argv[1], "--table") == 0) {
        double c[3];
        factors(atoi(argv[2]), c);
        printf("%.4f %.4f %.4f\n", c[0], c[1], c[2]);
        return 0;
    }
    if (argc != 1) {
        fprintf(stderr, "usage: privos-nightlight    (lines on the input: KELVIN [MS])\n       privos-nightlight --table KELVIN\n");
        return 2;
    }
    wl_list_init(&screens);
    struct wl_display *display = wl_display_connect(NULL);
    if (!display) {
        fprintf(stderr, "privos-nightlight: no Wayland session\n");
        return 1;
    }
    wl_registry_add_listener(wl_display_get_registry(display), &registry_events, NULL);
    if (wl_display_roundtrip(display) < 0 || wl_display_roundtrip(display) < 0) return 1;
    if (!manager) {
        printf("screens 0 %d\n", wl_list_length(&screens));
        fflush(stdout);
        return 1;
    }

    char line[128];
    size_t have = 0;
    for (;;) {
        int wait = step();
        while (wl_display_prepare_read(display) != 0) wl_display_dispatch_pending(display);
        wl_display_flush(display);
        struct pollfd p[2] = {{.fd = wl_display_get_fd(display), .events = POLLIN}, {.fd = STDIN_FILENO, .events = POLLIN}};
        int n = poll(p, 2, wait);
        if (n < 0 && errno != EINTR) return 1;
        if (n > 0 && p[0].revents & POLLIN) wl_display_read_events(display);
        else wl_display_cancel_read(display);
        if (n > 0 && p[0].revents & (POLLHUP | POLLERR)) return 0;              /* the session ends */
        if (wl_display_dispatch_pending(display) < 0) return 1;
        if (n > 0 && p[1].revents) {
            char c[256];
            ssize_t got = read(STDIN_FILENO, c, sizeof c);
            if (got == 0 || (got < 0 && errno != EINTR && errno != EAGAIN)) return 0;
            for (ssize_t i = 0; i < got; ++i) {
                if (c[i] == '\n') {
                    line[have] = 0;
                    command(line);
                    have = 0;
                } else if (have < sizeof line - 1) line[have++] = c[i];
            }
        }
    }
}
