// The darkroom of the desktop picture: size, exposure, contrast, vignette, grain.
//   grade IN.pgm OUT.pgm WIDTH HEIGHT          (IN: 16 bit grey from scene; OUT: 8 bit grey)
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
static uint32_t s = 2463534242u;
static float rf(void) { s ^= s << 13; s ^= s >> 17; s ^= s << 5; return (s >> 8) / 16777216.f; }
static float cl(float a, float lo, float hi) { return a < lo ? lo : a > hi ? hi : a; }
int main(int c, char **v) {
    if (c < 5) return 2;
    FILE *f = fopen(v[1], "rb"); int W, H; if (!f || fscanf(f, "P5 %d %d 65535", &W, &H) != 2) return 3;
    fgetc(f);
    float *a = malloc(sizeof(float) * W * H); for (int i = 0; i < W * H; i++) { int h = fgetc(f), l = fgetc(f); a[i] = (h * 256 + l) / 65535.f; }
    fclose(f);
    int w = atoi(v[3]), h = atoi(v[4]); float *g = malloc(sizeof(float) * (w + 2) * (h + 2));
    for (int i = 0; i < (w + 2) * (h + 2); i++) g[i] = rf() + rf() + rf() - 1.5f;
    f = fopen(v[2], "wb"); fprintf(f, "P5\n%d %d\n255\n", w, h);
    for (int y = 0; y < h; y++) for (int x = 0; x < w; x++) {
        float X0 = x * (float)W / w, X1 = (x + 1) * (float)W / w, Y0 = y * (float)H / h, Y1 = (y + 1) * (float)H / h, m = 0, n = 0;       // area average
        for (int j = (int)Y0; j < H && j < Y1; j++) for (int i = (int)X0; i < W && i < X1; i++) { float k = (fminf(i + 1, X1) - fmaxf(i, X0)) * (fminf(j + 1, Y1) - fmaxf(j, Y0)); m += k * a[j * W + i]; n += k; }
        m /= n; float u = (x + .5f) / w * 2 - 1, q = (y + .5f) / h * 2 - 1, vig = 1 - .30f * cl(u * u * .62f + q * q * .50f, 0, 1.4f);
        m = powf(cl((m * vig - .030f) / .60f, 0, 1.2f), 1.85f) * .66f; m = m / (1 + .45f * m);                                                      // dark, and the sky is never white
        const float *k = g + y * (w + 2) + x; float gr = k[0] * .5f + (k[1] + k[w + 2]) * .25f; m += gr * .012f * (.25f + sqrtf(fmaxf(m, 0)));
        fputc((int)cl(m * 255 + rf(), 0, 255), f);                                                                                                    // (rf: no bands in the sky)
    }
    fclose(f); return 0;
}
