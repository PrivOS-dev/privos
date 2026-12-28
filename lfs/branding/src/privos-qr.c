/* privos-qr: reads the QR codes in a picture (Super+C, and "From the screen" on the page of the 2FA codes).
 *
 *     grim -t ppm - | privos-qr          a picture in the format PPM (P6, 8 bits a colour) on the standard input
 *
 * One line of JSON for every code: {"text":"https://example.org","x":10,"y":20,"w":120,"h":120}. No line: there is none.
 * Codes in light on dark are read too, and small ones (the picture is tried again at twice the size). Reading itself is done by the library quirc.
 * Exit codes: 0 the picture was read, 1 this is no such picture, 2 not enough memory.
 */
#define _GNU_SOURCE
#include <ctype.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "quirc.h"

#define SIDE 16384                    /* no screen is larger */
#define TWICE (4096u * 2304u)         /* pictures up to this size are tried again at twice the size */

static char *seen[64];
static int found;

/* the next number of the head of the picture; -1: there is none */
static int number(void) {
    int c = getchar(), n = 0;
    while (c == '#' || isspace(c)) {
        if (c == '#')
            while (c != '\n' && c != EOF) c = getchar();
        c = getchar();
    }
    if (!isdigit(c)) return -1;
    for (; isdigit(c) && n < 1000000; c = getchar()) n = n * 10 + c - '0';
    return isspace(c) ? n : -1;                   /* (exactly one space comes before the pixels) */
}

static bool is_utf8(const uint8_t *s, int n) {
    for (int i = 0; i < n;) {
        uint32_t c = s[i++];
        int more = c < 0x80 ? 0 : c >= 0xc2 && c < 0xe0 ? 1 : c >= 0xe0 && c < 0xf0 ? 2 : c >= 0xf0 && c < 0xf5 ? 3 : -1;
        if (more < 0 || i + more > n) return false;
        if (more) c &= 0x3f >> more;
        for (int k = 0; k < more; ++k, ++i) {
            if ((s[i] & 0xc0) != 0x80) return false;
            c = c << 6 | (s[i] & 0x3f);
        }
        if ((more == 2 && c < 0x800) || (more == 3 && c < 0x10000) || (c >= 0xd800 && c < 0xe000) || c > 0x10ffff) return false;
    }
    return true;
}

static void say(const struct quirc_code *code, const struct quirc_data *d, int scale) {
    char *key = NULL;
    size_t size = 0;
    FILE *f = open_memstream(&key, &size);
    if (!f) return;
    bool utf8 = is_utf8(d->payload, d->payload_len);
    for (int i = 0; i < d->payload_len; ++i) {
        uint8_t c = d->payload[i];
        if (c == '"' || c == '\\') fprintf(f, "\\%c", c);
        else if (c < 0x20 || c == 0x7f) fprintf(f, "\\u%04x", c);
        else if (c < 0x80 || utf8) putc(c, f);
        else fprintf(f, "%c%c", 0xc0 | c >> 6, 0x80 | (c & 0x3f));          /* an old code: Latin-1 */
    }
    if (fclose(f) != 0) return;
    bool again = d->payload_len == 0 || found == (int)(sizeof seen / sizeof *seen);
    for (int i = 0; i < found && !again; ++i) again = strcmp(seen[i], key) == 0;
    if (again) {
        free(key);
        return;
    }
    seen[found++] = key;
    int x0 = SIDE * 2, y0 = SIDE * 2, x1 = 0, y1 = 0;
    for (int i = 0; i < 4; ++i) {
        int x = code->corners[i].x / scale, y = code->corners[i].y / scale;
        if (x < x0) x0 = x;
        if (x > x1) x1 = x;
        if (y < y0) y0 = y;
        if (y > y1) y1 = y;
    }
    printf("{\"text\":\"%s\",\"x\":%d,\"y\":%d,\"w\":%d,\"h\":%d}\n", key, x0, y0, x1 - x0, y1 - y0);
}

/* reads the grey picture, `scale` times as large, dark and light changed over if `invert`; false: not enough memory */
static bool read_codes(struct quirc *q, const uint8_t *grey, int w, int h, int scale, bool invert) {
    if (quirc_resize(q, w * scale, h * scale) < 0) return false;
    uint8_t *to = quirc_begin(q, NULL, NULL), flip = invert ? 0xff : 0;
    for (int y = 0; y < h * scale; ++y)
        for (int x = 0; x < w * scale; ++x) *to++ = grey[(size_t)(y / scale) * (size_t)w + (size_t)(x / scale)] ^ flip;
    quirc_end(q);
    for (int i = 0; i < quirc_count(q); ++i) {
        static struct quirc_code code;
        static struct quirc_data data;
        quirc_extract(q, i, &code);
        quirc_decode_error_t e = quirc_decode(&code, &data);
        if (e == QUIRC_ERROR_DATA_ECC) {                                     /* seen in a mirror? */
            quirc_flip(&code);
            e = quirc_decode(&code, &data);
        }
        if (e == QUIRC_SUCCESS) say(&code, &data, scale);
    }
    return true;
}

int main(void) {
    int w, h;
    if (getchar() != 'P' || getchar() != '6' || (w = number()) < 1 || (h = number()) < 1 || w > SIDE || h > SIDE || number() != 255) {
        fputs("privos-qr: not a picture in the format PPM\n", stderr);
        return 1;
    }
    uint8_t *grey = malloc((size_t)w * (size_t)h), *row = malloc((size_t)w * 3);
    struct quirc *q = quirc_new();
    if (!grey || !row || !q) {
        fputs("privos-qr: not enough memory\n", stderr);
        return 2;
    }
    for (int y = 0; y < h; ++y) {
        if (fread(row, 3, (size_t)w, stdin) != (size_t)w) {
            fputs("privos-qr: the picture is cut off\n", stderr);
            return 1;
        }
        for (int x = 0; x < w; ++x) grey[(size_t)y * (size_t)w + (size_t)x] = (uint8_t)((row[x * 3] * 77 + row[x * 3 + 1] * 151 + row[x * 3 + 2] * 28) >> 8);
    }
    for (int scale = 1; scale <= 2 && found == 0; ++scale) {
        if (scale == 2 && (size_t)w * (size_t)h > TWICE) break;
        for (int invert = 0; invert < 2; ++invert)
            if (!read_codes(q, grey, w, h, scale, invert)) return found ? 0 : 2;
    }
    quirc_destroy(q);
    free(grey);
    free(row);
    return 0;
}
