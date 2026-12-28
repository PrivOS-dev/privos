// The picture on the PrivOS desktop: a praying angel of stone in a foggy graveyard. Everything in it is made by this program: shapes as
// distance functions, light by path tracing under an overcast sky, trees drawn branch by branch. No photo, no foreign picture.
//   scene OUT.pgm WIDTH HEIGHT SAMPLES CUT.raw [seed]
// CUT.raw is what is cut into the pedestal: the bird (256x256 bytes) and the word above it (800x80 bytes). ../make-wallpaper.py makes
// that file, builds this program, runs it and turns the result into the PNG files.
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct { float x, y, z; } V;
static inline V v3(float x, float y, float z) { V r = {x, y, z}; return r; }
static inline V add(V a, V b) { return v3(a.x + b.x, a.y + b.y, a.z + b.z); }
static inline V sub(V a, V b) { return v3(a.x - b.x, a.y - b.y, a.z - b.z); }
static inline V mul(V a, float s) { return v3(a.x * s, a.y * s, a.z * s); }
static inline float dot(V a, V b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
static inline float len(V a) { return sqrtf(dot(a, a)); }
static inline V norm(V a) { return mul(a, 1.f / (len(a) + 1e-12f)); }
static inline V cross(V a, V b) { return v3(a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x); }
static inline float cl(float a, float lo, float hi) { return a < lo ? lo : a > hi ? hi : a; }
static inline float mix(float a, float b, float t) { return a + (b - a) * t; }
static inline float sst(float a, float b, float x) { float t = cl((x - a) / (b - a), 0, 1); return t * t * (3 - 2 * t); }
static inline float smin(float a, float b, float k) { float h = fmaxf(k - fabsf(a - b), 0) / k; return fminf(a, b) - h * h * k * 0.25f; }
static inline float smax(float a, float b, float k) { return -smin(-a, -b, k); }
#define PI 3.14159265f

// ---------------------------------------------------------------- random numbers and noise
static inline uint32_t rnd(uint32_t *s) { uint32_t x = *s; x ^= x << 13; x ^= x >> 17; x ^= x << 5; return *s = x; }
static inline float rf(uint32_t *s) { return (rnd(s) >> 8) * (1.f / 16777216.f); }
static uint32_t gs = 90210;
static float gr(void) { return rf(&gs); }
static float gg(void) { return (gr() + gr() + gr() + gr() - 2.f); }          // about a normal distribution, -2 .. 2

#define NS 64
static float N3[NS][NS][NS];
static float noise(V p) {                                                    // smooth, periodic, -1 .. 1
    float fx = floorf(p.x), fy = floorf(p.y), fz = floorf(p.z);
    int x = (int)fx & 63, y = (int)fy & 63, z = (int)fz & 63, X = (x + 1) & 63, Y = (y + 1) & 63, Z = (z + 1) & 63;
    float u = p.x - fx, v = p.y - fy, w = p.z - fz;
    u = u * u * (3 - 2 * u); v = v * v * (3 - 2 * v); w = w * w * (3 - 2 * w);
    return mix(mix(mix(N3[z][y][x], N3[z][y][X], u), mix(N3[z][Y][x], N3[z][Y][X], u), v),
               mix(mix(N3[Z][y][x], N3[Z][y][X], u), mix(N3[Z][Y][x], N3[Z][Y][X], u), v), w);
}
static float fbm(V p, int n) { float a = 0.5f, s = 0; for (int i = 0; i < n; i++) { s += a * noise(p); p = v3(p.x * 2.03f + 11.3f, p.y * 2.01f + 5.7f, p.z * 2.07f + 3.1f); a *= 0.5f; } return s; }

// ---------------------------------------------------------------- shapes
static inline float ell(V p, V c, V r) { V q = sub(p, c); V a = v3(q.x / r.x, q.y / r.y, q.z / r.z), b = v3(a.x / r.x, a.y / r.y, a.z / r.z); float k = len(a); return k < 1e-3f ? -fminf(r.x, fminf(r.y, r.z)) : k * (k - 1) / len(b); }
static inline float cone(V p, V a, V b, float ra, float rb) { V d = sub(b, a), q = sub(p, a); float t = cl(dot(q, d) / dot(d, d), 0, 1); return len(sub(q, mul(d, t))) - mix(ra, rb, t); }
static inline float box(V p, V c, V h, float r) { V q = v3(fabsf(p.x - c.x) - h.x + r, fabsf(p.y - c.y) - h.y + r, fabsf(p.z - c.z) - h.z + r); return len(v3(fmaxf(q.x, 0), fmaxf(q.y, 0), fmaxf(q.z, 0))) + fminf(fmaxf(q.x, fmaxf(q.y, q.z)), 0) - r; }
static inline V rotx(V p, float a) { float c = cosf(a), s = sinf(a); return v3(p.x, c * p.y - s * p.z, s * p.y + c * p.z); }

// ---- the wings: two maps at 1 mm: distance to the outline, relief of the feathers
#define WU 960
#define WV 1800
static float wD[WV][WU], wF[WV][WU];
typedef struct { float ax, ay, bx, by, w, lift, bend; } Fe;
static void arc(float t, float *x, float *y) {                               // the upper edge of the wing, from its outer end (0) over the top to the shoulder (1)
    static const float P[4][2] = {{0.655f, 1.36f}, {0.60f, 1.98f}, {0.16f, 1.86f}, {0.03f, 1.10f}}; float u = 1 - t;
    float a = u * u * u, b = 3 * u * u * t, c = 3 * u * t * t, d = t * t * t; *x = a * P[0][0] + b * P[1][0] + c * P[2][0] + d * P[3][0]; *y = a * P[0][1] + b * P[1][1] + c * P[2][1] + d * P[3][1];
}
static void wing_maps(void) {
    static Fe f[600]; int n = 0; float x, y;
    // outer long feathers, then the inner ones, then rows of short ones on top
    for (int i = 0; i < 13; i++) { float t = i / 12.f; arc(0.02f + 0.36f * t, &x, &y); f[n++] = (Fe){x, y - .05f, mix(0.79f, 0.40f, powf(t, 0.90f)), mix(0.70f, 0.10f, powf(t, 0.84f)), 0.050f, 0.024f + 0.0016f * i, 0.050f * (1 - t) + .012f}; }
    for (int i = 0; i < 13; i++) { float t = i / 12.f; arc(0.40f + 0.55f * t, &x, &y); f[n++] = (Fe){x, y - .04f, mix(0.375f, 0.08f, t), mix(0.13f, 0.50f, t * t), 0.040f, 0.044f + 0.0022f * i, 0.012f}; }
    for (int row = 0; row < 5; row++) {
        int m = (int[]){24, 28, 33, 39, 46}[row]; float L = (float[]){0.70f, 0.49f, 0.335f, 0.215f, 0.125f}[row], w = (float[]){0.036f, 0.031f, 0.0265f, 0.022f, 0.018f}[row];
        for (int i = 0; i < m; i++) {
            float t = cl(i / (float)(m - 1) + .25f / m * gg(), 0, 1), dx, dy = -1; arc(t, &x, &y);
            dx = mix(0.34f, 0.0f, sst(0, 0.8f, t)); float k = 1 / sqrtf(dx * dx + 1), l = L * mix(0.70f, 1.f, sst(0, .35f, t)) * mix(1.f, 0.62f, sst(.45f, 1, t)) * (1 + .05f * gg());
            f[n++] = (Fe){x, y + 0.005f, x + dx * k * l, y + dy * k * l, w, 0.076f + 0.013f * row + 0.0040f * ((i * 7) % 5) / 5.f + .0002f * i, 0.018f * (1 - t)};
        }
    }
    for (int i = 0; i < n; i++) { f[i].bx += 0.008f * gg(); f[i].by += 0.012f * gg(); f[i].w *= 1 + 0.06f * gg(); }
#pragma omp parallel for schedule(dynamic, 16)
    for (int y = 0; y < WV; y++) for (int x = 0; x < WU; x++) {
        float px = x * 0.001f, py = y * 0.001f, D = 9, F = 0;
        for (int i = 0; i < n; i++) {
            float dx = f[i].bx - f[i].ax, dy = f[i].by - f[i].ay, L = sqrtf(dx * dx + dy * dy); dx /= L; dy /= L;
            float qx = px - f[i].ax, qy = py - f[i].ay, t = (qx * dx + qy * dy) / L, s = qx * dy - qy * dx;
            float tt = cl(t, 0, 1); s -= f[i].bend * sinf(PI * tt);
            float hw = f[i].w * sqrtf(cl(tt / 0.12f, 0.25f, 1)) * powf(cl(1 - powf(tt, 7), 0, 1), 0.6f);
            float over = fmaxf(fmaxf(-t, t - 1), 0) * L, d = over > 0 ? sqrtf(over * over + fmaxf(fabsf(s) - hw, 0) * fmaxf(fabsf(s) - hw, 0)) : fabsf(s) - hw;
            if (d < D) D = d;
            if (d < 0) {
                float e = fabsf(s) / hw, barb = sinf((t * L * 420.f) + fabsf(s) * 300.f);
                float h = f[i].lift + 0.0125f * (1 - e * e) + 0.0030f * expf(-s * s / (0.003f * 0.003f)) + 0.0003f * barb * (e > 0.12f) - 0.007f * tt;
                if (h > F) F = h;
            }
        }
        wD[y][x] = D; wF[y][x] = F;
    }
}
static void soften(float m[WV][WU], int r) {                                   // (box filter, there and back: no hard steps for the light to flicker on)
    float *t = malloc(sizeof(float) * WV * WU);
#pragma omp parallel for
    for (int y = 0; y < WV; y++) for (int x = 0; x < WU; x++) { float c = 0; int n = 0; for (int i = -r; i <= r; i++) if (x + i >= 0 && x + i < WU) { c += m[y][x + i]; n++; } t[y * WU + x] = c / n; }
#pragma omp parallel for
    for (int y = 0; y < WV; y++) for (int x = 0; x < WU; x++) { float c = 0; int n = 0; for (int i = -r; i <= r; i++) if (y + i >= 0 && y + i < WV) { c += t[(y + i) * WU + x]; n++; } m[y][x] = c / n; }
    free(t);
}
static inline float samp(float m[WV][WU], float u, float v) {
    u = cl(u * 1000, 0, WU - 1.01f); v = cl(v * 1000, 0, WV - 1.01f); int x = (int)u, y = (int)v; float a = u - x, b = v - y;
    return mix(mix(m[y][x], m[y][x + 1], a), mix(m[y + 1][x], m[y + 1][x + 1], a), b);
}
static V ARM[7];
static float wing(V p) {                                                     // p in the statue's space; mirrored, a little uneven
    float u = fabsf(p.x), v = p.y; if (p.x < 0) { u *= 1.04f; v = v * 1.015f - 0.035f; } else { v += 0.01f; }
    float zc = 0.17f + 0.52f * u - 0.34f * u * u - 0.07f * (1.5f - v), out = fmaxf(fmaxf(-u, u - 0.95f), fmaxf(-v, v - 1.79f));
    float D = samp(wD, u, v) + fmaxf(out, 0), F = samp(wF, u, v), z = p.z - zc;
    float d = fmaxf(fmaxf(D, z - 0.018f), -z - F + 0.03f) * 0.42f;
    for (int i = 0; i < 6; i++) d = smin(d, cone(v3(u, v, z), ARM[i], ARM[i + 1], .040f - .0035f * i, .0365f - .0035f * i) * .8f, .03f);        // the rounded upper edge
    return d;
}

static uint8_t emb[256][256];
static float emblem(float x, float y) { x = (x * 0.5f + 0.5f) * 255; y = (0.5f - y * 0.5f) * 255; if (x < 0 || y < 0 || x > 254 || y > 254) return 0; int i = (int)x, j = (int)y; float a = x - i, b = y - j; return mix(mix(emb[j][i], emb[j][i + 1], a), mix(emb[j + 1][i], emb[j + 1][i + 1], a), b) / 255.f; }

static uint8_t wrd[80][800];                                                 // the word cut into the band under the statue
static float word(float x, float y) { x = (x * 0.5f + 0.5f) * 799; y = (0.5f - y * 0.5f) * 79; if (x < 0 || y < 0 || x > 798 || y > 78) return 0; int i = (int)x, j = (int)y; float a = x - i, b = y - j; return mix(mix(wrd[j][i], wrd[j][i + 1], a), mix(wrd[j + 1][i], wrd[j + 1][i + 1], a), b) / 255.f; }
static float YC, YS;                                                         // the statue is turned a little
static const float PED = 1.08f;                                              // height of the pedestal
static float statue(V w) {
    V p = v3(YC * w.x - YS * w.z, w.y - PED, YS * w.x + YC * w.z);
    float bound = len(v3(fmaxf(fabsf(p.x) - .8f, 0), fmaxf(fabsf(p.y - .9f) - .95f, 0), fmaxf(fabsf(p.z) - .55f, 0)));
    if (bound > 0.12f) return bound;
    float a = atan2f(p.x, -p.z), y = p.y;
    // the robe: folds that run down and open towards the ground
    float r = mix(0.335f, 0.165f, sst(-0.1f, 1.08f, y)) + 0.10f * expf(-fmaxf(y, 0) * 9) + 0.012f * sst(1.0f, 1.2f, y);
    float A = 0.043f * (1 - 0.76f * sst(0.05f, 1.15f, y)), w1 = 0.6f * noise(v3(a * 1.3f, y * 1.7f, 3.3f)), w2 = noise(v3(a * 2.1f, y * 1.1f, 9.1f));
    float fold = 0.66f * (1.7f * powf(fabsf(sinf(4.5f * a + 2.2f * w1 + 0.4f)) + .02f, 0.72f) - 1) + 0.38f * (1.7f * powf(fabsf(sinf(9.5f * a + 2.5f * w2 + 0.9f * y)) + .02f, 0.8f) - 1) + 0.14f * sinf(23 * a + 4 * w1);
    float rob = (sqrtf(p.x * p.x / 1.21f + p.z * p.z / 0.86f) - r - A * fold) * 0.62f;
    rob = smax(rob, fmaxf(-y, y - 1.26f), 0.05f);
    float d = smin(rob, ell(p, v3(0, 1.21f, 0.01f), v3(0.225f, 0.155f, 0.145f)), 0.07f);
    // a cape over shoulders and arms, open in front; the forearms come out of it, the hands are laid together
    float ax = fabsf(p.x), af = fabsf(a); V q = v3(ax, p.y, p.z);
    float hem = 0.875f + 0.115f * expf(-(af - .5f) * (af - .5f) * 3.2f) + 0.020f * sinf(7 * a + 1.1f), low = 1 - sst(hem, 1.26f, y);
    float cf = 0.60f * (1.7f * powf(fabsf(sinf(5.5f * a + 1.7f * w1 + 1.9f)) + .02f, 0.8f) - 1) + 0.40f * (1.7f * powf(fabsf(sinf(12.5f * a + 2.0f * w2)) + .02f, 0.85f) - 1);
    float cr = mix(0.300f, 0.165f, sst(0.80f, 1.30f, y)) + (0.006f + 0.026f * low) * cf, cd = (sqrtf(p.x * p.x / 1.17f + p.z * p.z / 0.90f) - cr) * 0.68f;
    float cape = fmaxf(fabsf(cd + 0.012f) - 0.012f, (hem - y) * .8f); cape = smax(cape, y - 1.33f, 0.05f);
    cape = smax(cape, (0.30f + 1.15f * sst(1.24f, 0.90f, y) * .55f - af) * 0.24f, 0.012f);
    d = smin(d, cape, 0.022f);
    float crease = 0.0055f * sinf(105 * p.x * (p.x < 0 ? -1 : 1) + 60 * p.y + 2.5f * w2);
    float arm = cone(q, v3(0.180f, 1.005f, -0.105f), v3(0.050f, 1.085f, -0.262f), 0.072f, 0.047f) + crease; arm = smin(arm, cone(q, v3(0.066f, 1.075f, -0.243f), v3(0.050f, 1.085f, -0.262f), 0.057f, 0.056f), 0.010f);
    d = smin(d, arm, 0.030f);
    V hq = rotx(sub(q, v3(0.0f, 1.155f, -0.300f)), 0.30f);
    float hand = smin(ell(hq, v3(0.017f, -0.030f, 0.004f), v3(0.0190f, 0.058f, 0.040f)), ell(hq, v3(0.0125f, 0.040f, -0.004f), v3(0.0135f, 0.072f, 0.032f)), 0.016f) + 0.0014f * sinf(hq.z * 330) * sst(-.02f, .02f, hq.y);
    hand = smin(hand, ell(hq, v3(0.021f, -0.004f, -0.036f), v3(0.0095f, 0.046f, 0.0105f)), 0.007f);
    d = fminf(d, hand);
    // the hood, the head bowed; the face lies in its shadow
    V h = add(rotx(sub(p, v3(0, 1.40f, 0.0f)), 0.44f), v3(0, 1.40f, 0.0f));
    h.x -= 0.10f * (h.y - 1.40f) * 0.35f;
    float cloth = 0.0075f * sinf(38 * h.y + 30 * h.z + 6 * w2) + 0.006f * sinf(26 * h.z - 31 * fabsf(h.x) + 4 * w1);
    float hood = smin(ell(h, v3(0, 1.575f, -0.015f), v3(0.126f, 0.156f, 0.168f)), cone(h, v3(0, 1.50f, 0.055f), v3(0, 1.28f, 0.035f), 0.105f, 0.155f), 0.09f) + cloth;
    hood = smax(hood, -ell(h, v3(0, 1.532f, -0.120f), v3(0.090f, 0.128f, 0.160f)), 0.018f);
    float ex = fabsf(h.x); V e = v3(ex, h.y, h.z);
    float face = smin(ell(h, v3(0, 1.560f, -0.028f), v3(0.073f, 0.092f, 0.094f)), ell(h, v3(0, 1.500f, -0.052f), v3(0.050f, 0.056f, 0.062f)), 0.045f);
    face = smax(face, -ell(e, v3(0.0315f, 1.553f, -0.135f), v3(0.026f, 0.014f, 0.022f)), 0.022f);                   // the hollows of the eyes
    face = smin(face, ell(e, v3(0.0305f, 1.5505f, -0.1055f), v3(0.0165f, 0.0105f, 0.0110f)), 0.006f);                // closed lids
    face = smin(face, cone(h, v3(0, 1.568f, -0.112f), v3(0, 1.522f, -0.137f), 0.0085f, 0.0125f), 0.014f);            // nose
    face = smin(face, ell(h, v3(0, 1.4965f, -0.1095f), v3(0.0205f, 0.0065f, 0.0105f)), 0.007f); face = smin(face, ell(h, v3(0, 1.4860f, -0.1080f), v3(0.0165f, 0.0065f, 0.0100f)), 0.0045f);
    face = smin(face, ell(h, v3(0, 1.4600f, -0.0930f), v3(0.0220f, 0.0170f, 0.0180f)), 0.022f);
    float neck = cone(p, v3(0, 1.42f, -0.02f), v3(0, 1.26f, 0), 0.06f, 0.08f);
    d = smin(d, hood, 0.05f); d = fminf(d, fminf(face, neck));
    // wings, and the arm of the wing along its upper edge
    float wg = wing(p);
    d = smin(d, wg, 0.012f);
    return d;
}

static float pedestal(V w) {
    V p = w; float d = box(p, v3(0, PED - 0.035f, 0), v3(0.43f, 0.035f, 0.43f), 0.012f);
    d = fminf(d, box(p, v3(0, PED - 0.12f, 0), v3(0.485f, 0.05f, 0.485f), 0.016f) + (p.z < -.44f ? 0.0075f * word(p.x / 0.40f, (p.y - PED + 0.12f) / 0.040f) : 0));
    d = fminf(d, box(p, v3(0, PED - 0.19f, 0), v3(0.445f, 0.025f, 0.445f), 0.012f));
    float b = box(p, v3(0, 0.55f, 0), v3(0.40f, 0.36f, 0.40f), 0.010f);
    if (p.z < -0.3f && b < 0.05f) {                                           // the panel on the front with the bird cut into it
        float in = fmaxf(fabsf(p.x) - 0.315f, fabsf(p.y - 0.555f) - 0.275f), cut = 0.018f * sst(0.004f, -0.006f, in);
        cut += 0.013f * emblem(p.x / 0.150f, (p.y - 0.662f) / 0.150f);
        b = fmaxf(b, -0.40f + cut - p.z) * 0.8f; b = fmaxf(b, -(p.z + 0.40f - cut) * 0.8f);
    }
    d = fminf(d, b);
    d = fminf(d, box(p, v3(0, 0.155f, 0), v3(0.47f, 0.05f, 0.47f), 0.016f));
    d = fminf(d, box(p, v3(0, 0.05f, 0), v3(0.56f, 0.075f, 0.56f), 0.014f));
    return d;
}

// ---- the graveyard behind it
enum { STONE, ROUND, OBELISK, CROSS, HOUSE };
typedef struct { int kind; float x, z, w, h, d, turn, lean, tone, R, c, s; } Ob;
static Ob ob[96]; static int nob;
static void put(int k, float x, float z, float w, float h, float d, float turn, float lean, float tone) {
    Ob o = {k, x, z, w, h, d, turn, lean, tone, sqrtf(w * w + d * d) + 0.35f, cosf(turn), sinf(turn)}; if (nob < 96) ob[nob++] = o;
}
static float hill(float x, float z) { return 0.35f * noise(v3(x * 0.13f, 1.5f, z * 0.13f)) * sst(2, 9, fabsf(z) + fabsf(x) * .5f) + 0.05f * noise(v3(x * 0.9f, 7.7f, z * 0.9f)) - 0.04f; }
static float object(const Ob *o, V w) {
    V p = v3(w.x - o->x, w.y - hill(o->x, o->z) + 0.05f, w.z - o->z);
    p = v3(o->c * p.x - o->s * p.z, p.y, o->s * p.x + o->c * p.z); p.x += o->lean * p.y;
    float W = o->w, H = o->h, D = o->d;
    switch (o->kind) {
    case STONE: return fminf(fminf(box(p, v3(0, H * .5f, 0), v3(W, H * .5f, D), 0.012f), box(p, v3(0, H, 0), v3(W + .055f, .045f, D + .055f), .014f)), fminf(box(p, v3(0, H - .085f, 0), v3(W + .025f, .025f, D + .025f), .010f), box(p, v3(0, 0.08f, 0), v3(W + .09f, 0.1f, D + .09f), 0.015f)));
    case ROUND: { float a = box(p, v3(0, (H - W) * .5f, 0), v3(W, (H - W) * .5f, D), 0.015f), b = fmaxf(sqrtf(p.x * p.x + (p.y - H + W) * (p.y - H + W)) - W, fabsf(p.z) - D); return fminf(fminf(a, b), box(p, v3(0, 0.07f, 0), v3(W + .08f, 0.09f, D + .08f), 0.012f)); }
    case OBELISK: { float t = cl(p.y / H, 0, 1), wd = mix(W, W * 0.66f, t), a = (fmaxf(fabsf(p.x), fabsf(p.z)) - wd), tip = (p.y - H) * 0.62f + (fmaxf(fabsf(p.x), fabsf(p.z)) - W * .66f) * 0.8f + 0.0f;
        a = fmaxf(a, p.y - H - W); a = fmaxf(a, p.y > H - .4f ? tip : -1); a = fmaxf(a * 0.9f, -p.y);
        return fminf(a, fminf(box(p, v3(0, .35f, 0), v3(W * 1.75f, .4f, W * 1.75f), .02f), fminf(box(p, v3(0, .95f, 0), v3(W * 1.4f, .25f, W * 1.4f), .02f), box(p, v3(0, 1.24f, 0), v3(W * 1.55f, .05f, W * 1.55f), .02f)))); }
    case CROSS: return fminf(fminf(box(p, v3(0, H * .5f, 0), v3(W * .32f, H * .5f, D), .015f), box(p, v3(0, H * .72f, 0), v3(W, W * .32f, D), .015f)), box(p, v3(0, .16f, 0), v3(W * .85f, .2f, D * 2.4f), .02f));
    default: { float a = box(p, v3(0, H * .5f, 0), v3(W, H * .5f, D), .02f), b = box(p, v3(0, H + .10f, 0), v3(W + .16f, .12f, D + .16f), .02f), c = fmaxf((p.y - H - .2f) * .9f + fabsf(p.x) * .42f - W * .46f, fmaxf(fabsf(p.z) - D - .1f, H + .15f - p.y));
        float door = box(p, v3(0, H * .36f, -D), v3(W * .30f, H * .38f, .18f), .01f), col = fminf(cone(v3(fabsf(p.x), p.y, p.z), v3(W * .52f, 0, -D - .05f), v3(W * .52f, H, -D - .05f), .13f, .11f), cone(v3(fabsf(p.x), p.y, p.z), v3(W * .86f, 0, -D - .05f), v3(W * .86f, H, -D - .05f), .13f, .11f));
        return fminf(fminf(fmaxf(a, -door), col), fminf(b, c)); }
    }
}

static float map(V p, int *id) {
    float d = pedestal(p), e = statue(p); int k = 1; if (e < d) { d = e; k = 0; }
    float g = (p.y - hill(p.x, p.z)); if (g < 0.4f) g -= 0.028f * fbm(v3(p.x * 9, 2.2f, p.z * 9), 3) + 0.02f * fabsf(noise(v3(p.x * 34, p.y * 6, p.z * 34)));
    g *= 0.75f; if (g < d) { d = g; k = 2; }
    for (int i = 0; i < nob; i++) {
        float dx = p.x - ob[i].x, dz = p.z - ob[i].z, b = sqrtf(dx * dx + dz * dz) - ob[i].R - (ob[i].kind == OBELISK ? ob[i].w : 0);
        if (b > d) continue;
        if (b > 0.5f) { if (b < d) { d = b; k = 3 + i; } continue; }
        float o = object(&ob[i], p); if (o < d) { d = o; k = 3 + i; }
    }
    if (id) *id = k; return d;
}
static V normal(V p, float e) {
    const V k[4] = {{1, -1, -1}, {-1, -1, 1}, {-1, 1, -1}, {1, 1, 1}}; V n = {0, 0, 0};
    for (int i = 0; i < 4; i++) n = add(n, mul(k[i], map(add(p, mul(k[i], e)), 0)));
    return norm(n);
}
static float march(V o, V d, float tmax, float eps, int steps, int *id) {
    float t = 0; for (int i = 0; i < steps; i++) { V p = add(o, mul(d, t)); if (d.y > 0 && p.y > 12) return -1; float m = map(p, id); if (m < eps * (1 + t * .25f)) return t; t += m; if (t > tmax) return -1; } return t > tmax * .5f ? -1 : t;
}

static V LD;                                                                  // where the sky is brighter: the weak sun behind the clouds
static float sky(V d) { float y = fmaxf(d.y, 0), k = fmaxf(dot(d, LD), 0); return 0.10f + 0.95f * powf(y, .8f) + 1.35f * k * k * k * k; }

static float albedo(V p, int id) {
    if (id == 2) return 0.10f + 0.07f * fbm(v3(p.x * 5, 1, p.z * 5), 4) + 0.05f * noise(v3(p.x * 60, 1, p.z * 60));
    float tone = id >= 3 ? ob[id - 3].tone : id == 0 ? 0.50f : 0.44f;
    float a = 1 + 0.42f * fbm(mul(p, 2.7f), 5) + 0.16f * noise(mul(p, 47)) + 0.10f * noise(mul(p, 110));
    float run = fbm(v3(p.x * 17, p.y * 1.1f, p.z * 17), 4) + 0.35f * fbm(mul(p, 2.2f), 3);                    // stains, and streaks where the rain runs down
    a *= 1 - 0.50f * sst(-0.05f, 0.55f, run); float moss = fbm(add(mul(p, 7.7f), v3(9, 9, 9)), 5) + 0.12f * noise(mul(p, 70)); a *= 1 - 0.30f * sst(0.05f, 0.42f, moss);
    if (id == 1 && p.z < -.34f) a *= 1 - .50f * fmaxf(p.y > PED - .17f ? word(p.x / .40f, (p.y - PED + .12f) / .040f) : 0, emblem(p.x / .150f, (p.y - .662f) / .150f));
    if (id == 0) { a = mix(1.05f, a, .62f); a = mix(1.15f, a, sst(.10f, .24f, fminf(len(sub(p, v3(-.03f, PED + 1.50f, -.17f))), len(sub(p, v3(-.12f, PED + 1.15f, -.28f)))))); }
    return cl(tone * a, 0.03f, 0.8f);
}

static V around(V n, uint32_t *s) {                                            // a direction for diffuse light
    float u = 2 * PI * rf(s), z = 1 - 2 * rf(s), r = sqrtf(fmaxf(1 - z * z, 0)); return norm(add(n, v3(r * cosf(u) * .999f, r * sinf(u) * .999f, z * .999f)));
}

// ---------------------------------------------------------------- trees: drawn into layers, branch by branch
typedef struct { float *a; float z; } Layer;
static int W, H; static float FOV, CX;
static void stroke(float *b, float x0, float y0, float x1, float y1, float r0, float r1, float k) {
    int X0 = (int)floorf(fminf(x0, x1) - fmaxf(r0, r1) - 1), X1 = (int)ceilf(fmaxf(x0, x1) + fmaxf(r0, r1) + 1), Y0 = (int)floorf(fminf(y0, y1) - fmaxf(r0, r1) - 1), Y1 = (int)ceilf(fmaxf(y0, y1) + fmaxf(r0, r1) + 1);
    float dx = x1 - x0, dy = y1 - y0, L = dx * dx + dy * dy + 1e-6f;
    for (int y = Y0 < 0 ? 0 : Y0; y <= Y1 && y < H; y++) for (int x = X0 < 0 ? 0 : X0; x <= X1 && x < W; x++) {
        float t = cl(((x - x0) * dx + (y - y0) * dy) / L, 0, 1), qx = x - x0 - dx * t, qy = y - y0 - dy * t, r = mix(r0, r1, t), c;
        c = cl(r + .5f - sqrtf(qx * qx + qy * qy), 0, 1); if (r < .5f) c *= r * 2; c *= k; float *q = &b[y * W + x]; *q = 1 - (1 - *q) * (1 - c);
    }
}
static void twig(float *b, float x, float y, float a, float l, float r, int n) {
    int seg = 5; float up = n > 7 ? 0.10f : n > 4 ? 0.03f : -0.015f, l0 = l, X[6], Y[6];
    for (int i = 0; i < seg; i++) {
        X[i] = x; Y[i] = y; a += (n > 9 ? 0.05f : 0.12f) * gg() + up * (PI / 2 - a); float nx = x + cosf(a) * l / seg, ny = y - sinf(a) * l / seg, nr = r * 0.955f;
        stroke(b, x, y, nx, ny, r, nr, 1); x = nx; y = ny; r = nr;
    }
    X[5] = x; Y[5] = y; if (n <= 0 || l0 < H * 0.0022f) return;
    float side = gr() < .5f ? -1 : 1, open = n > 9 ? 0.30f : 0.42f;
    twig(b, x, y, a + side * (0.10f + 0.22f * gr()), l * (0.74f + 0.16f * gr()), r * 0.80f, n - 1);
    twig(b, x, y, a - side * (open + 0.38f * gr()), l * (0.60f + 0.24f * gr()), r * 0.66f, n - 1);
    for (int i = 0; i < (n > 9 ? 1 : 2); i++) if (gr() < .72f) { int k = 1 + (int)(gr() * 4); twig(b, X[k], Y[k], a + (gr() < .5f ? 1 : -1) * (0.55f + .55f * gr()), l * (.42f + .22f * gr()), r * .45f, n - 2); }
}
static void fir(float *b, float x, float y0, float h, float w, float k) {     // a dark fir: many branches that hang down, dense inside
    stroke(b, x, y0, x, y0 - h, w * .04f, w * .004f, k);
    int n = (int)(h / (H * 0.0024f)); for (int i = 0; i < n; i++) {
        float t = powf(gr(), 0.80f), y = y0 - h * (0.02f + 0.97f * t), reach = w * powf(1 - t, 0.75f) * (0.30f + 0.80f * powf(gr(), .7f)), s = gr() < .5f ? -1 : 1, px = x, py = y, dip = .25f + .45f * gr(); int m = 8;
        for (int j = 1; j <= m; j++) { float q = j / (float)m, nx = x + s * reach * q, ny = y + reach * (dip * q - .42f * q * q) + H * .0012f * gg(); stroke(b, px, py, nx, ny, H * .0017f * (1.25f - q), H * .0013f * (1.15f - q), k);
            for (int l = 0; l < 6; l++) { float ox = mix(px, nx, gr()), oy = mix(py, ny, gr()), n2 = H * (.004f + .015f * gr()) * (1.3f - q); stroke(b, ox, oy, ox + s * n2 * (.1f + .7f * gr()), oy + n2 * (.35f + .6f * gr()), H * .0010f, H * .0004f, k * .8f); } px = nx; py = ny; }
    }
}
int main(int argc, char **argv) {
    if (argc < 6) return 2;
    W = atoi(argv[2]); H = atoi(argv[3]); int spp = atoi(argv[4]); FILE *f = fopen(argv[5], "rb"); if (!f || fread(emb, 1, sizeof emb, f) != sizeof emb || fread(wrd, 1, sizeof wrd, f) != sizeof wrd) return 3;
    fclose(f);
    if (argc > 6) gs = atoi(argv[6]) * 7919 + 1;
    uint32_t ns = 4711; for (int i = 0; i < NS * NS * NS; i++) (&N3[0][0][0])[i] = rf(&ns) * 2 - 1;
    for (int i = 0; i < 7; i++) { float t = 1 - (i + .15f) / 6.5f; arc(t, &ARM[i].x, &ARM[i].y); ARM[i].y -= .012f; ARM[i].z = -0.055f; }
    wing_maps(); soften(wF, 2); soften(wD, 1); YC = cosf(0.42f); YS = sinf(0.42f); LD = norm(v3(-0.62f, 0.62f, -0.50f));
    // the graves: big ones by hand, small ones scattered
    put(OBELISK, -1.62f, 8.6f, .37f, 6.4f, .37f, .25f, 0, .38f); put(HOUSE, -6.4f, 10.5f, 1.7f, 2.9f, 1.8f, -.35f, 0, .33f); put(STONE, -2.62f, 2.2f, .46f, 1.32f, .22f, .22f, .015f, .20f);
    put(CROSS, 2.35f, 4.2f, .40f, 1.9f, .10f, -.25f, -.02f, .33f); put(OBELISK, 4.3f, 9.5f, .30f, 4.1f, .30f, .5f, .01f, .34f); put(STONE, 2.95f, 1.5f, .50f, .98f, .30f, -.35f, 0, .19f);
    put(ROUND, -1.42f, 3.1f, .30f, .86f, .09f, .12f, .05f, .33f); put(HOUSE, 8.8f, 16, 1.9f, 3.1f, 1.8f, .4f, 0, .32f); put(CROSS, -4.2f, 7.2f, .45f, 2.3f, .11f, .2f, .03f, .34f);
    for (int i = 0; i < 46; i++) {
        float z = 4 + 30 * powf(gr(), 1.2f), x = (gr() - .5f) * (6 + z * 1.05f), w = .24f + .18f * gr(); int ok = 1;
        for (int j = 0; j < nob; j++) if (fabsf(ob[j].x - x) + fabsf(ob[j].z - z) < 1.15f + ob[j].w) ok = 0;
        int k = gr() < .55f ? ROUND : gr() < .5f ? STONE : gr() < .6f ? CROSS : OBELISK; if (k == OBELISK) w *= .55f;
        if (ok) put(k, x, z, w, k == OBELISK ? 2.1f + 1.2f * gr() : .6f + .75f * gr(), .07f + .06f * gr(), .2f * gg(), .035f * gg(), .27f + .12f * gr());
    }
    FOV = 20.6f * PI / 180; CX = -0.05f; V eye = v3(CX, 1.42f, -7.6f), at = v3(CX, 1.735f, 0), fw = norm(sub(at, eye)), rt = norm(cross(v3(0, 1, 0), fw)), up = cross(fw, rt); float th = tanf(FOV * .5f);

    float *col = calloc(W * H, 4), *dep = calloc(W * H, 4), *nrm = calloc(W * H * 3, 4), *alb = calloc(W * H, 4), *tmp = calloc(W * H, 4);
    int done = 0;
#pragma omp parallel for schedule(dynamic, 4)
    for (int y = 0; y < H; y++) {
        for (int x = 0; x < W; x++) {
            uint32_t s = (uint32_t)(y * 73856093u) ^ (uint32_t)(x * 19349663u) ^ 0x9e3779b9u; for (int i = 0; i < 4; i++) rnd(&s);
            float sum = 0, sa = 0, sd = 0, hits = 0; V sn = {0, 0, 0};
            for (int i = 0; i < spp; i++) {
                float px = ((x + rf(&s)) / W * 2 - 1) * th * W / H, py = (1 - (y + rf(&s)) / H * 2) * th; V o = eye, d = norm(add(fw, add(mul(rt, px), mul(up, py)))); float thr = 1, L = 0; int b;
                for (b = 0; b < 4; b++) {
                    int id = 0; float t = march(o, d, b ? 14 : 170, b ? .0016f : .00035f, b ? 72 : 220, &id);
                    if (t < 0) { if (b) L += fminf(thr * sky(d), 1.6f); break; }
                    V p = add(o, mul(d, t)), n = normal(p, b ? .002f : fmaxf(.0008f, t * .00016f)); if (dot(n, d) > 0) n = mul(n, -1);
                    if (!b && id != 2) { float k = 130; V g = v3(noise(mul(p, k)), noise(add(mul(p, k), v3(7, 3, 1))), noise(add(mul(p, k), v3(2, 9, 5)))); n = norm(add(n, mul(g, .16f))); }
                    float a = albedo(p, id); if (!b) { sa += a; sd += t; sn = add(sn, n); hits++; a = 1; }
                    thr *= a; o = add(p, mul(n, .003f)); d = around(n, &s);
                }
                sum += L;
            }
            int q = y * W + x; col[q] = sum / spp; alb[q] = hits ? sa / hits : 0; dep[q] = hits > spp * .5f ? sd / hits : 1e6f; tmp[q] = hits / spp; if (hits) sn = norm(sn); nrm[q * 3] = sn.x; nrm[q * 3 + 1] = sn.y; nrm[q * 3 + 2] = sn.z;
        }
#pragma omp atomic
        done++;
        if (done % (H / 10) == 0) { fprintf(stderr, "%d%% ", done * 100 / H); fflush(stderr); }
    }
    // ---- take the noise out of the light (not out of the stone: its colour was kept apart): a filter that stops at edges
    float *cov = malloc(W * H * 4); memcpy(cov, tmp, W * H * 4); float *A = col, *B = tmp;
    for (int it = 0; it < 4; it++) {
        int st = 1 << it; float sigma = 0.22f / (1 << it) * sqrtf(64.f / spp) + 0.02f;
#pragma omp parallel for
        for (int y = 0; y < H; y++) for (int x = 0; x < W; x++) {
            int q = y * W + x; if (dep[q] > 1e5f) { B[q] = A[q]; continue; }
            float w = 0, c = 0; for (int j = -2; j <= 2; j++) for (int i = -2; i <= 2; i++) {
                int X = x + i * st, Y = y + j * st; if (X < 0 || Y < 0 || X >= W || Y >= H) continue; int r = Y * W + X; if (dep[r] > 1e5f) continue;
                float kn = nrm[q * 3] * nrm[r * 3] + nrm[q * 3 + 1] * nrm[r * 3 + 1] + nrm[q * 3 + 2] * nrm[r * 3 + 2], g = (float[]){.375f, .25f, .0625f}[abs(i)] * (float[]){.375f, .25f, .0625f}[abs(j)];
                g *= powf(cl(kn, 0, 1), 48) * expf(-fabsf(dep[q] - dep[r]) / (0.012f * dep[q] * st * .3f + .004f)) * expf(-(A[q] - A[r]) * (A[q] - A[r]) / (sigma * sigma)); w += g; c += g * A[r]; }
            B[q] = w > 1e-5f ? c / w : A[q];
        }
        float *t = A; A = B; B = t;
    }
    // ---- trees behind the graves, three rows in the fog
    Layer la[4]; float zs[4] = {52, 30, 17, 11.5f}; for (int i = 0; i < 4; i++) { la[i].a = calloc(W * H, 4); la[i].z = zs[i]; }
    float gy = H * .5f + (1.42f + .10f - 1.80f) / (7.6f * th) * H * .5f; (void)gy; float ground = H * .80f;
    for (int i = 0; i < 11; i++) twig(la[0].a, W * (.01f + .098f * i + .03f * gg()), ground, PI / 2 + .06f * gg(), H * (.060f + .025f * gr()), H * .0042f, 9);
    twig(la[1].a, W * .235f, ground, PI / 2 + .05f, H * .125f, H * .0105f, 11); twig(la[1].a, W * .415f, ground, PI / 2 - .08f, H * .105f, H * .0085f, 11); twig(la[1].a, W * .655f, ground, PI / 2 + .04f, H * .110f, H * .0092f, 11);
    twig(la[2].a, W * .055f, ground, PI / 2 - .05f, H * .170f, H * .0190f, 12); twig(la[2].a, W * .735f, ground, PI / 2 - .06f, H * .150f, H * .0150f, 12);
    fir(la[1].a, W * .800f, ground, H * .56f, W * .085f, 1); fir(la[1].a, W * .335f, ground, H * .36f, W * .055f, 1); fir(la[2].a, W * .885f, ground, H * .84f, W * .125f, 1); fir(la[3].a, W * 1.01f, ground + H * .06f, H * 1.10f, W * .19f, 1);
    // ---- put it together: stone x light, fog by distance, sky
    float *out = malloc(W * H * 4);
#pragma omp parallel for
    for (int y = 0; y < H; y++) for (int x = 0; x < W; x++) {
        int q = y * W + x; float u = x / (float)H, v = y / (float)H, cloud = fbm(v3(u * 1.6f, v * 3.0f, 4.4f), 5), S = 0.60f + 0.13f * cloud + 0.10f * expf(-powf((u - .55f) / .55f, 2) - powf((v - .42f) / .42f, 2)) - 0.07f * (1 - v);
        float c = S; const float DEN = 0.024f, FC = 0.46f;
        for (int i = 0; i < 4; i++) { float fg = 1 - expf(-la[i].z * DEN * 1.05f), a = la[i].a[q]; c = mix(c, mix(0.018f, S * .92f, fg * .92f), a * sst(H * .86f, H * .70f, y) + 0 * a); }
        // mist over the ground, far away
        c = mix(c, FC * .92f, .35f * sst(.55f, .74f, v) * (1 - sst(.80f, .95f, v)));
        if (cov[q] > 0) { float t = dep[q] > 1e5f ? 20 : dep[q], fg = 1 - expf(-fmaxf(t - 7.2f, 0) * DEN * 1.35f), g = A[q] * (alb[q] > 0 ? alb[q] : .3f) * 1.28f; g = mix(g, FC * .95f, fg); c = mix(c, g, cov[q]); }
        out[q] = c;
    }
    // the lens: what lies far behind the angel is a little out of focus
    float *bl = malloc(W * H * 4);
#pragma omp parallel for schedule(dynamic, 8)
    for (int y = 0; y < H; y++) for (int x = 0; x < W; x++) {
        int q = y * W + x; float z = dep[q] > 1e5f ? 30 : dep[q], R = H * 0.0030f * fmaxf(1 - 9.4f / z, 0); if (R < .6f) { bl[q] = out[q]; continue; }
        float c = 0, w = 0; for (int i = 0; i < 40; i++) { float a = i * 2.39996f, ra = R * sqrtf((i + .5f) / 40); int X = x + (int)lrintf(cosf(a) * ra), Y = y + (int)lrintf(sinf(a) * ra); if (X < 0 || Y < 0 || X >= W || Y >= H) continue; int k = Y * W + X; if (dep[k] < 9.2f) continue; c += out[k]; w++; }
        bl[q] = w > 0 ? c / w : out[q];
    }
    f = fopen(argv[1], "wb"); fprintf(f, "P5\n%d %d\n65535\n", W, H);
    for (int i = 0; i < W * H; i++) { int k = (int)(cl(bl[i], 0, 1) * 65535); fputc(k >> 8, f); fputc(k & 255, f); } fclose(f);
    return 0;
}
