/* privos-unlock - opens the encrypted disk of PrivOS: with the key stick, the passphrase, the chip of the computer or the emergency code (docs/INSTALL.md, "The key stick")
 *
 *   privos-unlock [--lang de] DEVICE NAME    asks on the terminal it is started on and looks at every disk that is plugged in meanwhile, until
 *                                            /dev/mapper/NAME is there
 *   privos-unlock --keymap FILE              gives the console a keyboard layout (a table made by `loadkeys -u -b`)
 *
 * The initramfs uses both. The header of the disk says which way of opening belongs to which slot, as tokens
 * {"type": "privos-key", "keyslots": ["0"], "kind": "stick"}:
 *   stick   the 64 random bytes of a key stick                both     these bytes with a passphrase behind them
 *   code    the emergency code, exactly as it is shown        phrase   a passphrase
 *   chip    64 random bytes that the chip of this computer (TPM) gives out for the passphrase, with the passphrase behind them; "blob" in the token is
 *           for the chip. The chip is asked by a program of its own, privos-tpm
 * A disk without such tokens is opened with a passphrase.
 *
 * On the stick a key is 96 bytes that look like noise, at the start of a block of 4 KiB: 16 bytes by which it is found (made of the number of the disk
 * that it opens), the key, 16 bytes that say that it is undamaged. The blocks are where no file system has anything, before the first partition:
 * 64 of them from 512 KiB on, and the same again from 768 KiB on. branding/keystick/stick.py writes them.
 *
 * (tests: --root DIR looks for the sticks in DIR/sys/block and DIR/dev, --try does not open anything and says on the way out what would have) */
#define _GNU_SOURCE
#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <json-c/json.h>
#include <libcryptsetup.h>
#include <sys/wait.h>
#include <linux/kd.h>
#include <linux/keyboard.h>
#include <openssl/evp.h>
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>

enum { BLOCK = 4096, BLOCKS = 64, FIRST = 512 * 1024, SECOND = 768 * 1024, TAG = 16, KEY = 64, RECORD = TAG + KEY + 16, TYPED = 512, CODE = 24 };
enum { STICK, BOTH, PHRASE, CHIP, EMERGENCY, KINDS };
static const char *const kinds[KINDS] = { "stick", "both", "phrase", "chip", "code" };
static const char letters[] = "23456789bcdefghjknprstvx";       /* of the code: nothing that looks alike, nothing that keyboards have in different places */

enum { YES, TROUBLE, NONE, CHANGED, REFUSED, LOCKED, OTHER };    /* what privos-tpm says: its exit codes */

enum { LOOK, PLUG, NOSTICK, PASS, FOUND, ORCODE, WAIT, WRONG, OLD, DAMAGED, OPEN, TAB, ONLYCODE, RENEW, NOCHIP, STARTS, CLEARED, PAUSE, TEXTS };
static const char *const says[2][TEXTS] = {
    { "Looking for the key stick ...", "Plug in the key stick.", "No stick? Type the emergency code:", "Passphrase of the disk:", "Key stick found. Passphrase:",
      "or the emergency code", "One moment ...", "That does not open the disk.", "This stick does not open the disk any more.", "The key on this stick is damaged.",
      "PrivOS starts ...", "Tab: show what you type", "Type the emergency code:", "After that, renew the key of the chip in the settings.",
      "The chip of this computer does not answer.", "This computer starts differently than when its chip was set up.", "This is another chip, or it was cleared.",
      "Too many wrong tries: the chip takes a break. The emergency code works." },
    { "Suche den Schlüssel-Stick ...", "Steck den Schlüssel-Stick ein.", "Kein Stick? Tippe den Notfall-Code:", "Passphrase der Festplatte:", "Schlüssel-Stick gefunden. Passphrase:",
      "oder der Notfall-Code", "Einen Moment ...", "Damit geht die Festplatte nicht auf.", "Dieser Stick öffnet die Festplatte nicht mehr.", "Der Schlüssel auf diesem Stick ist beschädigt.",
      "PrivOS startet ...", "Tab: zeigen, was du tippst", "Tippe den Notfall-Code:", "Danach in den Einstellungen den Schlüssel des Chips erneuern.",
      "Der Chip dieses Computers antwortet nicht.", "Dieser Computer startet anders als beim Einrichten des Chips.", "Das ist ein anderer Chip, oder er wurde gelöscht.",
      "Zu oft falsch: Der Chip macht eine Pause. Der Notfall-Code geht." },
};

static struct crypt_device *cd;
static const char *name, *root = "";
static int lang, only_try, opened = -1;
static unsigned slots[KINDS];                                   /* a bit for every slot that is opened this way */
static char *blobs[32];                                         /* for the chip: what belongs to the slot */
static int chip = NONE;                                         /* would it open the disk? */
static double patience;                                         /* until then its driver may still be on the way */
static uint8_t tags[2][TAG];
static char error[200];                                         /* what the library has said last */

static struct { int kind; uint8_t key[KEY]; char disk[64], seq[32]; } stick = { .kind = -1 };
static struct { char disk[64], seq[32]; int tries; } seen[64];  /* disks that were looked at */
static int nseen;

static char typed[TYPED + 1];
static size_t len;
static int show, deaf;                                          /* deaf: nobody can type here (no terminal); a stick still opens the disk */
static const char *note = "";

static double now(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec / 1e9;
}

/* ---------------------------------------------------------------------------------------------- the disk */
static void library_says(int level, const char *msg, void *usr)
{
    (void)usr;
    if (level != CRYPT_LOG_ERROR) return;
    snprintf(error, sizeof error, "%s", msg);
    error[strcspn(error, "\n")] = 0;
}

static void read_tokens(void)
{
    for (int i = 0; i < crypt_token_max(CRYPT_LUKS2); ++i) {
        const char *text;
        struct json_object *o, *type, *kind, *list, *blob;
        if (crypt_token_json_get(cd, i, &text) < 0 || !(o = json_tokener_parse(text))) continue;
        if (json_object_object_get_ex(o, "type", &type) && json_object_is_type(type, json_type_string) && !strcmp(json_object_get_string(type), "privos-key") &&
            json_object_object_get_ex(o, "kind", &kind) && json_object_is_type(kind, json_type_string) &&
            json_object_object_get_ex(o, "keyslots", &list) && json_object_is_type(list, json_type_array))
            for (int k = 0; k < KINDS; ++k)
                if (!strcmp(json_object_get_string(kind), kinds[k]))
                    for (size_t j = 0; j < json_object_array_length(list); ++j) {
                        int s = json_object_get_int(json_object_array_get_idx(list, j));
                        if (s < 0 || s >= 32) continue;
                        if (k == CHIP) {
                            if (!json_object_object_get_ex(o, "blob", &blob) || !json_object_is_type(blob, json_type_string) || blobs[s]) continue;
                            blobs[s] = strdup(json_object_get_string(blob));
                        }
                        slots[k] |= 1u << s;
                    }
        json_object_put(o);
    }
}

/* -> 1: open, 0: not with this, -1: something else is wrong (the library has said what) */
static int try_key(int slot, const char *key, size_t n)
{
    *error = 0;
    int r = crypt_activate_by_passphrase(cd, only_try ? NULL : name, slot, key, n, only_try ? 0 : CRYPT_ACTIVATE_ALLOW_DISCARDS);
    if (r >= 0) opened = r;
    return r >= 0 ? 1 : r == -EPERM || r == -ENOENT ? 0 : -1;
}

static int try_kind(int kind, const char *key, size_t n)
{
    int r = 0;
    for (int s = 0; s < 32 && r < 1; ++s)
        if (slots[kind] & 1u << s) {
            int now_r = try_key(s, key, n);
            if (now_r) r = now_r;
        }
    return r;
}

/* the code as it was shown, whatever is between the letters now, or "" when this is no code */
static const char *as_code(void)
{
    static char out[CODE + CODE / 4 + 1];
    size_t n = 0, w = 0;
    for (size_t i = 0; i < len; ++i) {
        char c = (char)tolower((unsigned char)typed[i]);
        if (c == '-' || c == ' ') continue;
        if (!strchr(letters, c) || n == CODE) return "";
        if (n && n % 4 == 0) out[w++] = '-';
        out[w++] = c;
        ++n;
    }
    out[w] = 0;
    return n == CODE ? out : "";
}

/* ---------------------------------------------------------------------------------------------- the chip */
/* privos-tpm check|open: out gets the secret, `error` what went wrong */
static int ask_chip(const char *what, int slot, uint8_t out[KEY])
{
    int in[2], back[2], why[2], status = 0;
    size_t got = 0;
    ssize_t n;
    *error = 0;
    if (!blobs[slot] || pipe2(in, O_CLOEXEC)) return TROUBLE;
    if (pipe2(back, O_CLOEXEC)) { close(in[0]); close(in[1]); return TROUBLE; }
    if (pipe2(why, O_CLOEXEC)) { close(in[0]); close(in[1]); close(back[0]); close(back[1]); return TROUBLE; }
    pid_t p = fork();
    if (!p) {
        if (dup2(in[0], 0) < 0 || dup2(back[1], 1) < 0 || dup2(why[1], 2) < 0) _exit(TROUBLE);
        execlp("privos-tpm", "privos-tpm", what, blobs[slot], (char *)NULL);
        _exit(TROUBLE);
    }
    close(in[0]);
    close(back[1]);
    close(why[1]);
    if (p > 0 && out) {
        if (write(in[1], typed, len) != (ssize_t)len) got = KEY + 1;        /* (it fits into the pipe) */
        close(in[1]);
        while (got < KEY && (n = read(back[0], out + got, KEY - got)) > 0) got += (size_t)n;
    } else close(in[1]);
    n = p > 0 ? read(why[0], error, sizeof error - 1) : 0;
    error[n > 0 ? n : 0] = 0;
    error[strcspn(error, "\n")] = 0;
    close(back[0]);
    close(why[0]);
    if (p < 0 || waitpid(p, &status, 0) != p || !WIFEXITED(status)) return TROUBLE;
    status = WEXITSTATUS(status);
    return status > OTHER || (!status && out && got != KEY) ? TROUBLE : status;
}

/* would one of its keys open the disk? */
static void look_at_chip(void)
{
    chip = NONE;
    for (int s = 0; s < 32; ++s)
        if (slots[CHIP] & 1u << s) {
            int r = ask_chip("check", s, NULL);
            if (r == YES || chip == NONE) chip = r;
            if (r == YES) break;
        }
}

static int try_chip(void)
{
    char both[KEY + TYPED];
    int r = 0, said = NONE;
    for (int s = 0; s < 32 && r < 1; ++s)
        if (slots[CHIP] & 1u << s) {
            int c;
            while ((c = ask_chip("open", s, (uint8_t *)both)) == NONE && now() < patience) usleep(250000);
            if (said == NONE || c == YES || c == REFUSED) said = c;
            if (c != YES) continue;
            memcpy(both + KEY, typed, len);
            r = try_key(s, both, KEY + len);
            explicit_bzero(both, sizeof both);
        }
    chip = said == REFUSED ? YES : said;
    return r;
}

static const char *of_chip(void)
{
    return chip == NONE ? says[lang][NOCHIP] : chip == CHANGED ? says[lang][STARTS] : chip == OTHER ? says[lang][CLEARED] : chip == LOCKED ? says[lang][PAUSE] : chip != TROUBLE ? "" :
           *error ? error : says[lang][NOCHIP];
}

/* does a passphrase open the disk (without a stick)? */
static int phrase_counts(void)
{
    return slots[PHRASE] || (slots[CHIP] && (chip == YES || chip == LOCKED)) || (!slots[STICK] && !slots[BOTH] && !slots[CHIP]);
}

static int try_typed(void)
{
    char both[KEY + TYPED];
    int r = 0, none = !slots[STICK] && !slots[BOTH] && !slots[PHRASE] && !slots[CHIP] && !slots[EMERGENCY];
    if (stick.kind == BOTH) {
        memcpy(both, stick.key, KEY);
        memcpy(both + KEY, typed, len);
        r = try_kind(BOTH, both, KEY + len);
        explicit_bzero(both, sizeof both);
    }
    if (r < 1 && *as_code() && slots[EMERGENCY]) r = try_kind(EMERGENCY, as_code(), strlen(as_code()));
    if (r < 1 && slots[PHRASE]) r = try_kind(PHRASE, typed, len);
    if (r < 1 && slots[CHIP]) r = try_chip();                   /* (as late as this: the chip counts wrong ones) */
    if (r < 1 && none) r = try_key(CRYPT_ANY_SLOT, typed, len);
    if (r < 1 && !none) {                                       /* a slot that somebody has added with another tool */
        unsigned known = slots[STICK] | slots[BOTH] | slots[PHRASE] | slots[CHIP] | slots[EMERGENCY];
        for (int s = 0; s < 32 && r < 1; ++s) {
            crypt_keyslot_info i = crypt_keyslot_status(cd, s);
            if (!(known & 1u << s) && (i == CRYPT_SLOT_ACTIVE || i == CRYPT_SLOT_ACTIVE_LAST)) r = try_key(s, typed, len);
        }
    }
    return r;
}

/* ---------------------------------------------------------------------------------------------- the sticks */
static void digest(const void *data, size_t n, uint8_t out[32])
{
    unsigned got = 0;
    if (!EVP_Digest(data, n, out, &got, EVP_sha256(), NULL) || got != 32) { fputs("privos-unlock: no SHA-256\n", stderr); exit(3); }
}

static void make_tags(void)
{
    for (int k = STICK; k <= BOTH; ++k) {
        char text[128];
        uint8_t d[32];
        int n = snprintf(text, sizeof text, "privos-key-stick:%s:%s", kinds[k], crypt_get_uuid(cd));
        digest(text, (size_t)n, d);
        memcpy(tags[k], d, TAG);
    }
}

static int line_of(const char *disk, const char *what, char *out, size_t n)
{
    char path[PATH_MAX];
    snprintf(path, sizeof path, "%s/sys/block/%s/%s", root, disk, what);
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    ssize_t got = fd < 0 ? -1 : read(fd, out, n - 1);
    if (fd >= 0) close(fd);
    out[got > 0 ? got : 0] = 0;
    out[strcspn(out, "\n")] = 0;
    return got > 0;
}

/* -> 1: a key for this disk is on it, 0: none, -1: it cannot be read (yet) */
static int look_at(const char *disk, const char *seq)
{
    static uint8_t area[BLOCKS * BLOCK];
    char path[PATH_MAX];
    int result = 0;
    snprintf(path, sizeof path, "%s/dev/%s", root, disk);
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return -1;
    for (int copy = 0; copy < 2 && result != 1; ++copy) {
        ssize_t got = pread(fd, area, sizeof area, copy ? SECOND : FIRST);
        if (got != (ssize_t)sizeof area) { result = -1; continue; }
        for (int b = 0; b < BLOCKS && result != 1; ++b)
            for (int k = STICK; k <= BOTH; ++k) {
                const uint8_t *r = area + b * BLOCK;
                uint8_t d[32];
                if (memcmp(r, tags[k], TAG)) continue;
                digest(r, TAG + KEY, d);
                if (memcmp(d, r + TAG + KEY, RECORD - TAG - KEY)) { note = says[lang][DAMAGED]; continue; }
                stick.kind = k;
                memcpy(stick.key, r + TAG, KEY);
                snprintf(stick.disk, sizeof stick.disk, "%s", disk);
                snprintf(stick.seq, sizeof stick.seq, "%s", seq);
                result = 1;
                break;
            }
    }
    explicit_bzero(area, sizeof area);
    close(fd);
    return result;
}

static void lose_stick(void)
{
    explicit_bzero(&stick, sizeof stick);
    stick.kind = -1;
}

/* looks at the disks that have come since the last time -> 1: a key stick is there now that was not there before */
static int look_for_stick(void)
{
    char path[PATH_MAX], seq[32], size[32];
    struct dirent *e;
    int found = 0;
    snprintf(path, sizeof path, "%s/sys/block", root);
    DIR *d = opendir(path);
    if (!d) return 0;
    while (!found && (e = readdir(d))) {
        static const char *const others[] = { ".", "loop", "ram", "zram", "dm-", "md", "sr", "fd", "nbd" };
        int skip = strlen(e->d_name) >= sizeof seen[0].disk, i;
        for (size_t k = 0; k < sizeof others / sizeof *others; ++k) skip |= !strncmp(e->d_name, others[k], strlen(others[k]));
        if (skip || !line_of(e->d_name, "size", size, sizeof size) || atoll(size) < 2048) continue;        /* (a card reader without a card: size 0) */
        line_of(e->d_name, "diskseq", seq, sizeof seq);
        for (i = 0; i < nseen && strcmp(seen[i].disk, e->d_name); ++i) ;
        if (i == nseen) {
            if (nseen == sizeof seen / sizeof *seen) continue;
            snprintf(seen[nseen++].disk, sizeof seen[0].disk, "%s", e->d_name);
            seen[i].tries = 0;
        } else if (strcmp(seen[i].seq, seq)) seen[i].tries = 0;                                            /* the same name, another disk */
        snprintf(seen[i].seq, sizeof seen[0].seq, "%s", seq);
        if (seen[i].tries >= 40) continue;
        int r = look_at(e->d_name, seq);
        if (r >= 0) seen[i].tries = 40; else ++seen[i].tries;                                              /* a slow stick: again in a moment */
        found = r == 1;
    }
    closedir(d);
    return found;
}

static int stick_is_gone(void)
{
    char seq[32], size[32];
    return !line_of(stick.disk, "size", size, sizeof size) || atoll(size) < 2048 || (line_of(stick.disk, "diskseq", seq, sizeof seq) && strcmp(seq, stick.seq));
}

/* ---------------------------------------------------------------------------------------------- the terminal */
static struct termios before;
static int raw;

static void restore(void)
{
    if (raw) tcsetattr(0, TCSANOW, &before);
    raw = 0;
}

static void go_raw(void)
{
    if (tcgetattr(0, &before)) return;
    struct termios t = before;
    t.c_iflag &= ~(tcflag_t)(IXON | ICRNL | INLCR | IGNCR | ISTRIP | BRKINT);
    t.c_lflag &= ~(tcflag_t)(ICANON | ECHO | ISIG | IEXTEN);
    t.c_cc[VMIN] = 0;
    t.c_cc[VTIME] = 0;
    raw = !tcsetattr(0, TCSAFLUSH, &t);
    atexit(restore);
}

static int width_of(const char *s)
{
    int n = 0;
    for (; *s; ++s) n += (*s & 0xc0) != 0x80;
    return n;
}

static void size_of_screen(int *rows, int *cols)
{
    struct winsize w;
    int ok = !ioctl(1, TIOCGWINSZ, &w) && w.ws_row >= 12 && w.ws_col >= 40;
    *rows = ok ? w.ws_row : 24;
    *cols = ok ? w.ws_col : 80;
}

/* a line in the middle; -> the column it begins in */
static int line(int row, const char *style, const char *s)
{
    int rows, cols;
    size_of_screen(&rows, &cols);
    int col = (cols - width_of(s)) / 2 + 1;
    if (col < 1) col = 1;
    printf("\033[%d;1H\033[2K\033[%d;%dH%s%s\033[0m", row, row, col, style, s);
    return col;
}

static int top(void)
{
    int rows, cols;
    size_of_screen(&rows, &cols);
    return rows / 2 - 4;
}

static int code_wanted(void) { return stick.kind < 0 && !phrase_counts(); }

static void draw_typed(void)
{
    char out[TYPED * 2 + 64] = "";
    size_t n = 0, w = 0;
    int plain = 1, col;
    for (size_t i = 0; i < len; ++i) {
        char c = (char)tolower((unsigned char)typed[i]);
        if (c == '-' || c == ' ') continue;
        plain &= !!strchr(letters, c);
        ++n;
    }
    if (code_wanted() && plain && n <= CODE) {                    /* the form for the code fills up while it is typed */
        size_t at = 0, end = 0;
        for (size_t i = 0; i < len; ++i) {
            char c = (char)tolower((unsigned char)typed[i]);
            if (c == '-' || c == ' ') continue;
            if (at && at % 4 == 0) out[w++] = '-';
            out[w++] = c;
            ++at;
        }
        end = w + (at && at % 4 == 0 && at < CODE);
        for (; at < CODE; ++at) {
            if (at && at % 4 == 0) out[w++] = '-';
            out[w++] = '_';
        }
        out[w] = 0;
        col = line(top() + 6, "\033[1m", out) + (int)end;
    } else {
        if (show || code_wanted()) snprintf(out, sizeof out, "%.*s", (int)len, typed);
        else {
            for (size_t i = 0; i < len; ++i) if ((typed[i] & 0xc0) != 0x80 && w < 60) out[w++] = '*';
            out[w] = 0;
        }
        col = line(top() + 6, "\033[1m", out) + width_of(out);
    }
    printf("\033[%d;%dH", top() + 6, col);
    fflush(stdout);
}

static void draw(int main_line, int second)
{
    fputs("\033[2J", stdout);
    line(top(), "\033[1m", "PrivOS");
    if (main_line >= 0) line(top() + 3, "", says[lang][main_line]);
    if (second >= 0) line(top() + 4, "\033[90m", says[lang][second]);
    if (*note) line(top() + 8, "\033[33m", note);
    if (main_line == PASS || main_line == FOUND) line(top() + 10, "\033[90m", says[lang][TAB]);
    fflush(stdout);
}

/* what belongs on the screen now */
static void ask(int looking)
{
    if (stick.kind == BOTH) draw(FOUND, slots[EMERGENCY] ? ORCODE : -1);
    else if (!slots[STICK] && !slots[BOTH] && phrase_counts()) draw(PASS, slots[EMERGENCY] ? ORCODE : -1);
    else if (!slots[STICK] && !slots[BOTH]) draw(ONLYCODE, RENEW);
    else if (looking) { draw(LOOK, -1); return; }
    else if (phrase_counts()) draw(PASS, PLUG);
    else draw(PLUG, NOSTICK);
    draw_typed();
}

static void forget_typed(void)
{
    explicit_bzero(typed, sizeof typed);
    len = 0;
}

/* -> 1: Enter was pressed */
static int keys(void)
{
    unsigned char buf[64];
    ssize_t n = read(0, buf, sizeof buf);
    if (n <= 0) deaf = n == 0 || (errno != EAGAIN && errno != EINTR);
    for (ssize_t i = 0; i < n; ++i) {
        unsigned char c = buf[i];
        if (c == '\r' || c == '\n') { explicit_bzero(buf, sizeof buf); return 1; }
        if (c == 27) {                                          /* arrow keys and the like: nothing of them is typed */
            if (i + 1 < n && (buf[i + 1] == '[' || buf[i + 1] == 'O')) {
                for (i += 2; i < n && !(buf[i] >= 0x40 && buf[i] <= 0x7e); ++i) ;
                if (i < n && buf[i] == '[') ++i;                /* (F1 to F5 of the console: ESC [ [ A) */
            }
        } else if (c == 127 || c == 8) {
            while (len && (typed[len - 1] & 0xc0) == 0x80) typed[--len] = 0;
            if (len) typed[--len] = 0;
        } else if (c == 21) forget_typed();                     /* Ctrl+U */
        else if (c == 9) show = !show;
        else if (c >= 32 && len < TYPED) typed[len++] = (char)c;
    }
    explicit_bzero(buf, sizeof buf);
    if (n > 0) draw_typed();
    return 0;
}

static int done(const char *how)
{
    int rows, cols;
    note = "";
    draw(OPEN, -1);
    size_of_screen(&rows, &cols);
    printf("\033[%d;1H\n", rows);
    if (only_try) printf("OPEN %s %d\n", how, opened);
    fflush(stdout);
    forget_typed();
    lose_stick();
    crypt_free(cd);
    return 0;
}

static int run(const char *device)
{
    int r = crypt_init(&cd, device);
    if (!r) {
        crypt_set_log_callback(cd, library_says, NULL);
        r = crypt_load(cd, CRYPT_LUKS, NULL);
    }
    if (r) { fprintf(stderr, "privos-unlock: %s: %s\n", device, *error ? error : strerror(-r)); return 1; }
    read_tokens();
    make_tags();
    signal(SIGPIPE, SIG_IGN);
    go_raw();
    double began = now();
    int sticks = slots[STICK] || slots[BOTH], looking, waiting = 0;
    if (slots[CHIP]) {
        patience = began + 10;
        look_at_chip();
        waiting = chip == NONE || chip == TROUBLE;
        if (waiting) chip = YES;                                                                           /* (nobody has to wait before typing) */
        else note = of_chip();
    }
    looking = sticks && !phrase_counts();
    ask(looking);
    for (;;) {
        if (deaf && !sticks) { fputs("privos-unlock: nobody can type a passphrase here\n", stderr); return 1; }
        struct pollfd p = { deaf ? -1 : 0, POLLIN, 0 };
        int got = poll(&p, 1, sticks || waiting ? 250 : -1);
        if (got > 0 && p.revents & (POLLHUP | POLLERR | POLLNVAL) && !(p.revents & POLLIN)) deaf = 1;
        if (deaf) got = 0;
        if (got > 0 && looking) { looking = 0; ask(0); }                                                   /* whoever types wants to see it */
        if (waiting) {
            look_at_chip();
            waiting = (chip == NONE || chip == TROUBLE) && now() < patience;
            if (waiting) chip = YES;
            else if (chip != YES) {
                note = of_chip();
                if (!phrase_counts()) forget_typed();                                                      /* (the code is shown while it is typed, a passphrase is not) */
                ask(looking);
            }
        }
        if (got > 0 && keys() && len) {
            int was = chip, code = !!*as_code();
            note = "";
            draw(WAIT, -1);
            r = try_typed();
            if (r == 1) return done(stick.kind == BOTH && slots[BOTH] & 1u << opened ? "both" : slots[EMERGENCY] & 1u << opened ? "code" : slots[CHIP] & 1u << opened ? "chip" : "phrase");
            forget_typed();
            note = r < 0 && *error ? error : slots[CHIP] && !code && (chip == LOCKED || chip != was) && *of_chip() ? of_chip() : says[lang][WRONG];
            waiting = 0;
            tcflush(0, TCIFLUSH);
            ask(0);
        }
        if (!sticks) continue;
        if (stick.kind >= 0 && stick_is_gone()) { lose_stick(); forget_typed(); ask(0); }
        if (stick.kind < 0 && look_for_stick()) {
            looking = 0;
            if (stick.kind == STICK) {
                r = try_kind(STICK, (const char *)stick.key, KEY);
                if (r == 1) return done("stick");
                note = r < 0 && *error ? error : says[lang][OLD];
                lose_stick();
            } else { note = ""; forget_typed(); }
            ask(0);
        }
        if (looking && now() - began > 6) { looking = 0; ask(0); }
    }
}

/* ---------------------------------------------------------------------------------------------- the keyboard layout */
static int keymap(const char *file)
{
    uint8_t head[7 + 256];
    uint16_t table[128];
    int fd = open(file, O_RDONLY | O_CLOEXEC), tty = open("/dev/tty0", O_RDWR | O_CLOEXEC | O_NOCTTY), bad = 0;
    if (tty < 0) tty = open("/dev/tty1", O_RDWR | O_CLOEXEC | O_NOCTTY);
    if (fd < 0 || tty < 0 || read(fd, head, sizeof head) != sizeof head || memcmp(head, "bkeymap", 7)) {
        fprintf(stderr, "privos-unlock: %s: no keyboard layout, or no console\n", file);
        return 1;
    }
    for (int t = 0; t < 256; ++t) {
        if (head[7 + t] != 1) continue;
        if (read(fd, table, sizeof table) != sizeof table) return 1;
        for (int k = 0; k < 128; ++k) {
            struct kbentry e = { (unsigned char)t, (unsigned char)k, table[k] };
            bad += ioctl(tty, KDSKBENT, &e) < 0;
        }
    }
    if (bad) fprintf(stderr, "privos-unlock: %d keys of the layout were not taken\n", bad);
    return 0;
}

int main(int argc, char **argv)
{
    int i = 1;
    for (; i < argc && argv[i][0] == '-'; ++i) {
        if (!strcmp(argv[i], "--keymap") && i + 1 < argc) return keymap(argv[i + 1]);
        else if (!strcmp(argv[i], "--lang") && i + 1 < argc) lang = !strcmp(argv[++i], "de");
        else if (!strcmp(argv[i], "--root") && i + 1 < argc) root = argv[++i];
        else if (!strcmp(argv[i], "--try")) only_try = 1;
        else break;
    }
    if (argc - i != 2) {
        fputs("usage: privos-unlock [--lang en|de] DEVICE NAME\n       privos-unlock --keymap FILE\n", stderr);
        return 64;
    }
    name = argv[i + 1];
    return run(argv[i]);
}
