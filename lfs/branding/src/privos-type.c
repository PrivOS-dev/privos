/* privos-type: types what it reads from its standard input, as if somebody pressed the keys. The helper of the vault starts it when you choose a
 * login (Super+P): the name and the password go from the helper through a pipe into this program and to the window in front, and nowhere else.
 *
 *     privos-type            UTF-8 text, at most 4096 bytes; a tab is the Tab key, a line break is Return. No other control characters
 *     privos-type --keymap   print the keyboard it would use for that text and exit (for the tests)
 *
 * It is a keyboard of its own for the desktop (Wayland protocol virtual-keyboard), and brings its own layout: every character of the text gets a
 * key, so it types the same whatever layout your real keyboard has. The caller sees to it that the right window is in front.
 * Exit codes: 0 typed, 1 the text is not usable, 2 no desktop, 3 the desktop does not let a program type.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
#include <wayland-client.h>
#include "virtual-keyboard-unstable-v1-client-protocol.h"

#define MAX 4096
#define TAB 15
#define RETURN 28
#define PAUSE 6                       /* ms between two events: fast enough to look at once, slow enough for every program */

/* the keys that may carry a character: those that carry one on every keyboard (numbers of the kernel, input-event-codes.h). Programs treat other
 * keys (Escape, F1, "back") as what they are, whatever the layout says */
static const char *const US = "\0\0" "1234567890-=" "\0\0" "qwertyuiop[]" "\0\0" "asdfghjkl;'`" "\0" "\\zxcvbnm,./" "\0\0\0" " ";
#define LAST 57
static bool carries(int k) { return k > 1 && k <= LAST && US[k] != 0; }

static struct wl_seat *seat;
static struct zwp_virtual_keyboard_manager_v1 *manager;
static uint32_t text[MAX];
static size_t length;
static uint32_t on[LAST + 1];         /* which character a key has now (0: none) */

static void on_global(void *data, struct wl_registry *reg, uint32_t name, const char *interface, uint32_t version) {
    (void)data;
    (void)version;
    if (strcmp(interface, wl_seat_interface.name) == 0 && !seat) seat = wl_registry_bind(reg, name, &wl_seat_interface, 1);
    else if (strcmp(interface, zwp_virtual_keyboard_manager_v1_interface.name) == 0)
        manager = wl_registry_bind(reg, name, &zwp_virtual_keyboard_manager_v1_interface, 1);
}
static void on_remove(void *data, struct wl_registry *reg, uint32_t name) {
    (void)data;
    (void)reg;
    (void)name;
}
static const struct wl_registry_listener registry_events = {.global = on_global, .global_remove = on_remove};

static void rest(int ms) {
    struct timespec t = {ms / 1000, (long)(ms % 1000) * 1000000};
    while (nanosleep(&t, &t) != 0 && errno == EINTR) continue;
}

/* the text as numbers of characters; false: it is not UTF-8, or has a character that no key can be */
static bool read_text(void) {
    unsigned char raw[MAX + 1];
    size_t n = 0, i = 0;
    for (ssize_t r; n < sizeof raw && (r = read(0, raw + n, sizeof raw - n)) != 0;) {
        if (r < 0 && errno == EINTR) continue;
        if (r < 0) return false;
        n += (size_t)r;
    }
    bool good = n <= MAX;
    while (good && i < n) {
        uint32_t c = raw[i++];
        int more = c < 0x80 ? 0 : c >= 0xc2 && c < 0xe0 ? 1 : c >= 0xe0 && c < 0xf0 ? 2 : c >= 0xf0 && c < 0xf5 ? 3 : -1;
        if (more < 0) good = false;
        if (more > 0) c &= 0x3f >> more;
        for (int k = 0; good && k < more; ++k) {
            if (i >= n || (raw[i] & 0xc0) != 0x80) good = false;
            else c = c << 6 | (raw[i++] & 0x3f);
        }
        if ((more == 2 && c < 0x800) || (more == 3 && c < 0x10000) || (c >= 0xd800 && c < 0xe000) || c > 0x10ffff) good = false;
        if ((c < 0x20 && c != '\t' && c != '\n') || (c >= 0x7f && c < 0xa0)) good = false;
        if (good) text[length++] = c;
    }
    explicit_bzero(raw, sizeof raw);
    return good;
}

static int key_of(uint32_t c) {
    if (c == '\t') return TAB;
    if (c == '\n') return RETURN;
    for (int k = 0; k <= LAST; ++k)
        if (on[k] == c) return k;
    return 0;
}

/* gives keys to the characters from `from` on, until there is no key left: returns where the next keyboard has to go on */
static size_t share_out(size_t from) {
    memset(on, 0, sizeof on);
    size_t i = from;
    for (; i < length; ++i) {
        uint32_t c = text[i];
        if (key_of(c)) continue;
        int k = 0;
        for (int own = 2; own <= LAST; ++own)                       /* the key where it is anyway, if that is free */
            if (carries(own) && !on[own] && (uint32_t)(unsigned char)US[own] == c) k = own;
        for (int any = LAST; !k && any > 1; --any)
            if (carries(any) && !on[any]) k = any;
        if (!k) break;
        on[k] = c;
    }
    return i;
}

static char *keymap(size_t *size) {
    char *out = NULL;
    FILE *f = open_memstream(&out, size);
    if (!f) return NULL;
    fputs("xkb_keymap {\nxkb_keycodes \"privos\" {\nminimum = 8;\nmaximum = 255;\n", f);
    fprintf(f, "<TAB> = %d;\n<RTRN> = %d;\n", TAB + 8, RETURN + 8);
    for (int k = 0; k <= LAST; ++k)
        if (on[k]) fprintf(f, "<K%d> = %d;\n", k, k + 8);
    fputs("};\nxkb_types \"privos\" { include \"complete\" };\nxkb_compatibility \"privos\" { include \"complete\" };\nxkb_symbols \"privos\" {\n"
          "name[group1] = \"PrivOS\";\nkey <TAB> { [ Tab ] };\nkey <RTRN> { [ Return ] };\n", f);
    for (int k = 0; k <= LAST; ++k)
        if (on[k]) fprintf(f, "key <K%d> { [ U%04X ] };\n", k, on[k]);
    fputs("};\n};\n", f);
    return fclose(f) == 0 ? out : NULL;
}

static bool send_keymap(struct zwp_virtual_keyboard_v1 *kb) {
    size_t size = 0;
    char *map = keymap(&size);
    if (!map) return false;
    int fd = memfd_create("privos-type", MFD_CLOEXEC);
    bool ok = fd >= 0 && write(fd, map, size + 1) == (ssize_t)(size + 1) && lseek(fd, 0, SEEK_SET) == 0;
    if (ok) zwp_virtual_keyboard_v1_keymap(kb, WL_KEYBOARD_KEYMAP_FORMAT_XKB_V1, fd, (uint32_t)size + 1);
    if (fd >= 0) close(fd);
    explicit_bzero(map, size);
    free(map);
    return ok;
}

int main(int argc, char **argv) {
    if (!read_text()) {
        fputs("privos-type: this text cannot be typed\n", stderr);
        return 1;
    }
    if (argc == 2 && strcmp(argv[1], "--keymap") == 0) {
        for (size_t at = 0; at < length;) {
            at = share_out(at);
            size_t size = 0;
            char *map = keymap(&size);
            if (!map) return 2;
            fwrite(map, 1, size, stdout);
            free(map);
        }
        return 0;
    }
    struct wl_display *d = wl_display_connect(NULL);
    if (!d) {
        fputs("privos-type: no desktop\n", stderr);
        return 2;
    }
    struct wl_registry *reg = wl_display_get_registry(d);
    wl_registry_add_listener(reg, &registry_events, NULL);
    if (wl_display_roundtrip(d) < 0 || !seat || !manager) {
        fputs("privos-type: the desktop does not let a program type\n", stderr);
        return 3;
    }
    struct zwp_virtual_keyboard_v1 *kb = zwp_virtual_keyboard_manager_v1_create_virtual_keyboard(manager, seat);
    uint32_t clock = 0;
    int code = 0;
    for (size_t i = 0; i < length && code == 0;) {
        size_t end = share_out(i);
        if (!send_keymap(kb)) code = 2;
        else zwp_virtual_keyboard_v1_modifiers(kb, 0, 0, 0, 0);
        if (wl_display_roundtrip(d) < 0) code = 3;
        rest(30);
        for (; i < end && code == 0; ++i) {
            uint32_t k = (uint32_t)key_of(text[i]);
            for (int down = 1; down >= 0; --down) {
                zwp_virtual_keyboard_v1_key(kb, clock += PAUSE, k, down ? WL_KEYBOARD_KEY_STATE_PRESSED : WL_KEYBOARD_KEY_STATE_RELEASED);
                if (wl_display_flush(d) < 0) code = 3;
                rest(PAUSE);
            }
            if (text[i] == '\t') rest(40);                          /* the next field gets ready */
        }
    }
    explicit_bzero(text, sizeof text);
    explicit_bzero(on, sizeof on);
    zwp_virtual_keyboard_v1_destroy(kb);
    if (wl_display_roundtrip(d) < 0 && code == 0) code = 3;
    if (code == 3) fputs("privos-type: the desktop ended the connection\n", stderr);
    wl_display_disconnect(d);
    return code;
}
