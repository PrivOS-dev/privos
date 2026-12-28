/* gfx-try - can this graphics card draw?
 *
 *     gfx-try [--any] [--spoil] /dev/dri/renderD128
 *
 * Draws one picture in the way the desktop (Hyprland) does it, reads it back and compares every pixel with what has to come out: a buffer of the
 * card (GBM) is handed over as a dma-buf and drawn into with OpenGL ES (a texture, a half transparent shape on top), then a second pass reads that
 * buffer and mixes neighbours, as every effect does. Nothing is shown anywhere, and nothing of this needs the screen.
 *
 * One line of JSON says what came out. Exit status: 0 the card draws, and right; 2 there is no driver for this card (the processor would draw);
 * 3 the picture is wrong; 1 it failed on the way. A driver that crashes or hangs ends the program with a signal (SIGALRM after 12 seconds).
 * privos-graphics runs it at every start, as a user without rights, before anybody logs in (docs/HARDWARE.md).
 * --any: a driver that lets the processor draw is fine, too; --spoil: a small spot is drawn wrong on purpose (for the tests). */
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <GLES3/gl3.h>
#include <GLES2/gl2ext.h>
#include <fcntl.h>
#include <gbm.h>
#include <poll.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define W 1280
#define H 720
#define XR24 0x34325258u /* DRM_FORMAT_XRGB8888 */
#define NO_MOD 0x00ffffffffffffffull
#define SOFT(s) (strstr(s, "llvmpipe") || strstr(s, "softpipe") || strstr(s, "swrast") || strstr(s, "Software"))

static char driver[64] = "", renderer[128] = "", version[128] = "";
static struct timespec begin;
static EGLDisplay dpy = EGL_NO_DISPLAY;

static void word(const char *s) { /* a string for JSON: only harmless characters */
    putchar('"');
    for (; *s; s++)
        putchar(*s >= ' ' && *s < 127 && *s != '"' && *s != '\\' ? *s : ' ');
    putchar('"');
}

static void end(int status, const char *fmt, ...) {
    char what[256];
    struct timespec now;
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(what, sizeof what, fmt, ap);
    va_end(ap);
    clock_gettime(CLOCK_MONOTONIC, &now);
    printf("{\"ok\": %s, \"what\": ", status ? "false" : "true");
    word(what);
    printf(", \"driver\": ");
    word(driver);
    printf(", \"renderer\": ");
    word(renderer);
    printf(", \"version\": ");
    word(version);
    printf(", \"ms\": %ld}\n", (long)(now.tv_sec - begin.tv_sec) * 1000 + (now.tv_nsec - begin.tv_nsec) / 1000000);
    fflush(stdout);
    _exit(status); /* (no tidying up: a driver that is in trouble could hang in it) */
}

static bool has(const char *list, const char *name) {
    size_t n = strlen(name);
    for (const char *p = list; p && (p = strstr(p, name)); p += n)
        if ((p == list || p[-1] == ' ') && (p[n] == ' ' || !p[n]))
            return true;
    return false;
}

static void gl(const char *where) {
    GLenum e = glGetError();
    if (e != GL_NO_ERROR)
        end(1, "%s: OpenGL error 0x%x", where, e);
}

#define PROC(type, name)                                                                                                                               \
    type name = (type)(void (*)(void))eglGetProcAddress(#name);                                                                                         \
    if (!name)                                                                                                                                         \
    end(1, "%s is missing", #name)

/* ------------------------------------------------------------------------------------------------ what has to come out, computed by the processor */
static uint8_t clamp8(float v) { return v <= 0 ? 0 : v >= 255 ? 255 : (uint8_t)(v + 0.5f); }

static float shape(int x, int y) { /* how much of the half transparent shape is over this pixel: a rectangle with round corners */
    const float hx = W / 4.f, hy = H / 4.f, r = 40.f;
    float qx = x + 0.5f - W / 2.f, qy = y + 0.5f - H / 2.f, d;
    qx = (qx < 0 ? -qx : qx) - hx + r;
    qy = (qy < 0 ? -qy : qy) - hy + r;
    float ax = qx > 0 ? qx : 0, ay = qy > 0 ? qy : 0, in = qx > qy ? qx : qy, s = ax * ax + ay * ay, q = s > 1 ? s : 1;
    for (int i = 0; i < 20; i++)
        q = (q + s / q) / 2; /* (the root, without libm) */
    d = (s > 0 ? q : 0) + (in < 0 ? in : 0) - r;
    return 0.5f * (d <= -0.5f ? 1 : d >= 0.5f ? 0 : 0.5f - d);
}

static void first(int x, int y, uint8_t out[3]) {
    const float c[3] = {0.2f, 0.4f, 0.8f}, a = shape(x, y);
    const uint8_t t[3] = {(uint8_t)((x ^ y) & 255), (uint8_t)(y & 255), (uint8_t)(x & 255)};
    for (int i = 0; i < 3; i++)
        out[i] = clamp8(c[i] * a * 255 + t[i] * (1 - a));
}

/* ------------------------------------------------------------------------------------------------------------------------------------ drawing */
static const char *VERT = "#version 300 es\nvoid main() { vec2 p = vec2(float(gl_VertexID & 1), float(gl_VertexID >> 1)); gl_Position = vec4(p * 4.0 - 1.0, 0.0, 1.0); }\n";
static const char *TEXTURE = "#version 300 es\nprecision highp float; uniform sampler2D tex; out vec4 color;\n"
                             "void main() { color = vec4(texelFetch(tex, ivec2(gl_FragCoord.xy) & 255, 0).rgb, 1.0); }\n";
static const char *SHAPE = "#version 300 es\nprecision highp float; uniform vec2 size; uniform vec4 tint; out vec4 color;\n"
                           "void main() { vec2 q = abs(gl_FragCoord.xy - size / 2.0) - size / 4.0 + 40.0;\n"
                           "  float d = length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - 40.0, a = tint.a * clamp(0.5 - d, 0.0, 1.0);\n"
                           "  color = vec4(tint.rgb * a, a); }\n";
static const char *MIX = "#version 300 es\nprecision highp float; uniform sampler2D tex; uniform ivec2 off[9]; out vec4 color;\n"
                         "void main() { ivec2 last = textureSize(tex, 0) - 1; vec3 sum = vec3(0.0);\n"
                         "  for (int i = 0; i < 9; i++) sum += texelFetch(tex, clamp(ivec2(gl_FragCoord.xy) + off[i], ivec2(0), last), 0).rgb;\n"
                         "  color = vec4(sum / 9.0, 1.0); }\n";
static const GLint OFF[18] = {-7, -7, 0, -7, 7, -7, -7, 0, 0, 0, 7, 0, -7, 7, 0, 7, 7, 7};

static GLuint program(const char *name, const char *frag) {
    GLuint p = glCreateProgram();
    const char *src[2] = {VERT, frag};
    for (int i = 0; i < 2; i++) {
        GLuint s = glCreateShader(i ? GL_FRAGMENT_SHADER : GL_VERTEX_SHADER);
        glShaderSource(s, 1, &src[i], NULL);
        glCompileShader(s);
        glAttachShader(p, s);
    }
    glLinkProgram(p);
    GLint ok = 0;
    glGetProgramiv(p, GL_LINK_STATUS, &ok);
    if (!ok)
        end(1, "the driver cannot compile a program (%s)", name);
    glUseProgram(p);
    return p;
}

int main(int argc, char **argv) {
    bool any = false, spoil = false;
    const char *node = "";
    for (int i = 1; i < argc; i++)
        if (!strcmp(argv[i], "--any"))
            any = true;
        else if (!strcmp(argv[i], "--spoil"))
            spoil = true;
        else
            node = argv[i];
    if (node[0] != '/') {
        fprintf(stderr, "usage: gfx-try [--any] [--spoil] /dev/dri/renderD128\n");
        return 64;
    }
    clock_gettime(CLOCK_MONOTONIC, &begin);
    alarm(12);
    int fd = open(node, O_RDWR | O_CLOEXEC);
    if (fd < 0)
        end(1, "cannot open the card");
    struct gbm_device *gbm = gbm_create_device(fd);
    if (!gbm)
        end(2, "no driver");

    /* ---- the display: the card itself, as Hyprland asks for it; through GBM when EGL does not list it */
    const char *client = eglQueryString(EGL_NO_DISPLAY, EGL_EXTENSIONS);
    PROC(PFNEGLGETPLATFORMDISPLAYEXTPROC, eglGetPlatformDisplayEXT);
    if (has(client, "EGL_EXT_device_enumeration") && has(client, "EGL_EXT_platform_device")) {
        PROC(PFNEGLQUERYDEVICESEXTPROC, eglQueryDevicesEXT);
        PROC(PFNEGLQUERYDEVICESTRINGEXTPROC, eglQueryDeviceStringEXT);
        EGLDeviceEXT devs[32];
        EGLint n = 0;
        eglQueryDevicesEXT(32, devs, &n);
        for (int i = 0; i < n && dpy == EGL_NO_DISPLAY; i++) {
            const char *ext = eglQueryDeviceStringEXT(devs[i], EGL_EXTENSIONS), *name = NULL;
            if (has(ext, "EGL_EXT_device_drm_render_node"))
                name = eglQueryDeviceStringEXT(devs[i], EGL_DRM_RENDER_NODE_FILE_EXT);
            if (name && !strcmp(name, node))
                dpy = eglGetPlatformDisplayEXT(EGL_PLATFORM_DEVICE_EXT, devs[i], NULL);
        }
    }
    if (dpy == EGL_NO_DISPLAY)
        dpy = eglGetPlatformDisplayEXT(EGL_PLATFORM_GBM_KHR, gbm, NULL);
    if (dpy == EGL_NO_DISPLAY || !eglInitialize(dpy, NULL, NULL))
        end(2, "no driver");
    const char *ext = eglQueryString(dpy, EGL_EXTENSIONS);
    if (has(ext, "EGL_MESA_query_driver")) {
        PROC(PFNEGLGETDISPLAYDRIVERNAMEPROC, eglGetDisplayDriverName);
        const char *n = eglGetDisplayDriverName(dpy);
        snprintf(driver, sizeof driver, "%s", n ? n : "");
    }
    if (!any && (SOFT(driver) || strstr(driver, "kms_swrast")))
        end(2, "no driver");
    eglBindAPI(EGL_OPENGL_ES_API);
    EGLint attrs[] = {EGL_CONTEXT_MAJOR_VERSION, 3, EGL_CONTEXT_MINOR_VERSION, 2, EGL_NONE};
    EGLContext ctx = eglCreateContext(dpy, EGL_NO_CONFIG_KHR, EGL_NO_CONTEXT, attrs);
    if (ctx == EGL_NO_CONTEXT) {
        attrs[3] = 0;
        ctx = eglCreateContext(dpy, EGL_NO_CONFIG_KHR, EGL_NO_CONTEXT, attrs);
    }
    if (ctx == EGL_NO_CONTEXT)
        end(1, "the card is too old for the desktop (OpenGL ES 3.0 is needed)");
    if (!eglMakeCurrent(dpy, EGL_NO_SURFACE, EGL_NO_SURFACE, ctx))
        end(1, "eglMakeCurrent: 0x%x", eglGetError());
    const char *r = (const char *)glGetString(GL_RENDERER), *v = (const char *)glGetString(GL_VERSION), *glext = (const char *)glGetString(GL_EXTENSIONS);
    snprintf(renderer, sizeof renderer, "%s", r ? r : "");
    snprintf(version, sizeof version, "%s", v ? v : "");
    if (!any && SOFT(renderer))
        end(2, "no driver");
    if (!has(glext, "GL_EXT_texture_format_BGRA8888") || !has(glext, "GL_OES_EGL_image") || !has(ext, "EGL_EXT_image_dma_buf_import"))
        end(1, "the driver cannot do what the desktop needs");

    /* ---- the buffer: made like one for the screen, in a form that the driver can draw into, handed over as a dma-buf */
    uint64_t mods[256];
    EGLint count = 0;
    int good = 0;
    if (has(ext, "EGL_EXT_image_dma_buf_import_modifiers")) {
        PROC(PFNEGLQUERYDMABUFMODIFIERSEXTPROC, eglQueryDmaBufModifiersEXT);
        EGLBoolean only[256];
        if (eglQueryDmaBufModifiersEXT(dpy, XR24, 256, (EGLuint64KHR *)mods, only, &count))
            for (int i = 0; i < count; i++)
                if (!only[i] && mods[i] != NO_MOD)
                    mods[good++] = mods[i];
    }
    struct gbm_bo *bo = NULL;
    if (good)
        bo = gbm_bo_create_with_modifiers2(gbm, W, H, XR24, mods, good, GBM_BO_USE_RENDERING | GBM_BO_USE_SCANOUT);
    if (!bo && good)
        bo = gbm_bo_create_with_modifiers2(gbm, W, H, XR24, mods, good, GBM_BO_USE_RENDERING);
    if (!bo)
        bo = gbm_bo_create(gbm, W, H, XR24, GBM_BO_USE_RENDERING);
    if (!bo)
        end(1, "the card gives no buffer");
    uint64_t mod = gbm_bo_get_modifier(bo);
    static const EGLint PLANE[4][5] = {
        {EGL_DMA_BUF_PLANE0_FD_EXT, EGL_DMA_BUF_PLANE0_OFFSET_EXT, EGL_DMA_BUF_PLANE0_PITCH_EXT, EGL_DMA_BUF_PLANE0_MODIFIER_LO_EXT, EGL_DMA_BUF_PLANE0_MODIFIER_HI_EXT},
        {EGL_DMA_BUF_PLANE1_FD_EXT, EGL_DMA_BUF_PLANE1_OFFSET_EXT, EGL_DMA_BUF_PLANE1_PITCH_EXT, EGL_DMA_BUF_PLANE1_MODIFIER_LO_EXT, EGL_DMA_BUF_PLANE1_MODIFIER_HI_EXT},
        {EGL_DMA_BUF_PLANE2_FD_EXT, EGL_DMA_BUF_PLANE2_OFFSET_EXT, EGL_DMA_BUF_PLANE2_PITCH_EXT, EGL_DMA_BUF_PLANE2_MODIFIER_LO_EXT, EGL_DMA_BUF_PLANE2_MODIFIER_HI_EXT},
        {EGL_DMA_BUF_PLANE3_FD_EXT, EGL_DMA_BUF_PLANE3_OFFSET_EXT, EGL_DMA_BUF_PLANE3_PITCH_EXT, EGL_DMA_BUF_PLANE3_MODIFIER_LO_EXT, EGL_DMA_BUF_PLANE3_MODIFIER_HI_EXT}};
    EGLint at[64], k = 0;
    at[k++] = EGL_WIDTH, at[k++] = W, at[k++] = EGL_HEIGHT, at[k++] = H, at[k++] = EGL_LINUX_DRM_FOURCC_EXT, at[k++] = (EGLint)XR24;
    int planes = gbm_bo_get_plane_count(bo);
    for (int i = 0; i < planes && i < 4; i++) {
        int pfd = gbm_bo_get_fd_for_plane(bo, i);
        if (pfd < 0)
            end(1, "the card cannot hand its buffer over");
        at[k++] = PLANE[i][0], at[k++] = pfd, at[k++] = PLANE[i][1], at[k++] = (EGLint)gbm_bo_get_offset(bo, i);
        at[k++] = PLANE[i][2], at[k++] = (EGLint)gbm_bo_get_stride_for_plane(bo, i);
        if (mod != NO_MOD && good)
            at[k++] = PLANE[i][3], at[k++] = (EGLint)(mod & 0xffffffff), at[k++] = PLANE[i][4], at[k++] = (EGLint)(mod >> 32);
    }
    at[k] = EGL_NONE;
    PROC(PFNEGLCREATEIMAGEKHRPROC, eglCreateImageKHR);
    PROC(PFNGLEGLIMAGETARGETRENDERBUFFERSTORAGEOESPROC, glEGLImageTargetRenderbufferStorageOES);
    PROC(PFNGLEGLIMAGETARGETTEXTURE2DOESPROC, glEGLImageTargetTexture2DOES);
    EGLImageKHR image = eglCreateImageKHR(dpy, EGL_NO_CONTEXT, EGL_LINUX_DMA_BUF_EXT, NULL, at);
    if (image == EGL_NO_IMAGE_KHR)
        end(1, "the driver does not take the buffer: 0x%x", eglGetError());

    GLuint fbo[2], rb, tex[3], vao;
    glGenVertexArrays(1, &vao);
    glBindVertexArray(vao);
    glGenFramebuffers(2, fbo);
    glGenRenderbuffers(1, &rb);
    glGenTextures(3, tex);
    glBindFramebuffer(GL_FRAMEBUFFER, fbo[0]);
    glBindRenderbuffer(GL_RENDERBUFFER, rb);
    glEGLImageTargetRenderbufferStorageOES(GL_RENDERBUFFER, image);
    glFramebufferRenderbuffer(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_RENDERBUFFER, rb);
    if (glCheckFramebufferStatus(GL_FRAMEBUFFER) != GL_FRAMEBUFFER_COMPLETE)
        end(1, "the driver cannot draw into the buffer");
    gl("buffer");

    /* ---- first pass: a texture, and a half transparent shape on top */
    static uint8_t pattern[256][256][4];
    for (int y = 0; y < 256; y++)
        for (int x = 0; x < 256; x++)
            pattern[y][x][0] = (uint8_t)x, pattern[y][x][1] = (uint8_t)y, pattern[y][x][2] = (uint8_t)(x ^ y), pattern[y][x][3] = 255;
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D, tex[0]);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_BGRA_EXT, 256, 256, 0, GL_BGRA_EXT, GL_UNSIGNED_BYTE, pattern);
    glViewport(0, 0, W, H);
    glClearColor(1, 0, 1, 1);
    glClear(GL_COLOR_BUFFER_BIT);
    program("texture", TEXTURE);
    glDrawArrays(GL_TRIANGLE_STRIP, 0, 3);
    GLuint p = program("shape", SHAPE);
    glUniform2f(glGetUniformLocation(p, "size"), W, H);
    glUniform4f(glGetUniformLocation(p, "tint"), 0.2f, 0.4f, 0.8f, 0.5f);
    glEnable(GL_BLEND);
    glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA);
    glDrawArrays(GL_TRIANGLE_STRIP, 0, 3);
    glDisable(GL_BLEND);
    if (spoil) {
        glEnable(GL_SCISSOR_TEST);
        glScissor(900, 500, 8, 8);
        glClear(GL_COLOR_BUFFER_BIT);
        glDisable(GL_SCISSOR_TEST);
    }
    gl("first pass");

    /* ---- the picture is ready when its fence says so (that is what the screen waits for) */
    if (has(ext, "EGL_ANDROID_native_fence_sync")) {
        PROC(PFNEGLCREATESYNCKHRPROC, eglCreateSyncKHR);
        PROC(PFNEGLDUPNATIVEFENCEFDANDROIDPROC, eglDupNativeFenceFDANDROID);
        EGLSyncKHR sync = eglCreateSyncKHR(dpy, EGL_SYNC_NATIVE_FENCE_ANDROID, NULL);
        glFlush();
        int ffd = sync == EGL_NO_SYNC_KHR ? -1 : eglDupNativeFenceFDANDROID(dpy, sync);
        struct pollfd pf = {.fd = ffd, .events = POLLIN};
        if (ffd >= 0 && poll(&pf, 1, 8000) != 1)
            end(1, "the card does not come to an end");
    }

    /* ---- second pass: reads the buffer as a texture and mixes neighbours */
    glBindTexture(GL_TEXTURE_2D, tex[1]);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, W, H, 0, GL_RGBA, GL_UNSIGNED_BYTE, NULL);
    glBindFramebuffer(GL_FRAMEBUFFER, fbo[1]);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, tex[1], 0);
    if (glCheckFramebufferStatus(GL_FRAMEBUFFER) != GL_FRAMEBUFFER_COMPLETE)
        end(1, "the driver cannot draw into a texture");
    glBindTexture(GL_TEXTURE_2D, tex[2]);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    glEGLImageTargetTexture2DOES(GL_TEXTURE_2D, image);
    gl("the buffer as a texture");
    p = program("mix", MIX);
    glUniform2iv(glGetUniformLocation(p, "off"), 9, OFF);
    glDrawArrays(GL_TRIANGLE_STRIP, 0, 3);
    uint8_t *got = malloc(W * H * 4), *want = malloc(W * H * 3), *mix = malloc(W * H * 3);
    if (!got || !want || !mix)
        end(1, "no memory");
    glPixelStorei(GL_PACK_ALIGNMENT, 1);
    glReadPixels(0, 0, W, H, GL_RGBA, GL_UNSIGNED_BYTE, got);
    gl("second pass");
    if (has(glext, "GL_EXT_robustness") || has(glext, "GL_KHR_robustness")) {
        GLenum (*status)(void) = (GLenum(*)(void))eglGetProcAddress(has(glext, "GL_KHR_robustness") ? "glGetGraphicsResetStatusKHR" : "glGetGraphicsResetStatusEXT");
        if (status && status() != GL_NO_ERROR)
            end(1, "the card was reset while it drew");
    }

    /* ---- is it right? */
    for (int y = 0; y < H; y++)
        for (int x = 0; x < W; x++)
            first(x, y, want + (y * W + x) * 3);
    long wrong = 0;
    int bx = 0, by = 0;
    for (int y = 0; y < H; y++)
        for (int x = 0; x < W; x++) {
            int sum[3] = {0, 0, 0};
            for (int i = 0; i < 9; i++) {
                int sx = x + OFF[2 * i], sy = y + OFF[2 * i + 1];
                sx = sx < 0 ? 0 : sx >= W ? W - 1 : sx, sy = sy < 0 ? 0 : sy >= H ? H - 1 : sy;
                for (int c = 0; c < 3; c++)
                    sum[c] += want[(sy * W + sx) * 3 + c];
            }
            for (int c = 0; c < 3; c++) {
                int d = got[(y * W + x) * 4 + c] - (sum[c] + 4) / 9;
                if (d > 4 || d < -4) {
                    if (!wrong++)
                        bx = x, by = y;
                    break;
                }
            }
        }
    if (wrong) {
        const uint8_t *g = got + (by * W + bx) * 4;
        end(3, "%ld of %d pixels are wrong, the first one at %d,%d (%d %d %d)", wrong, W * H, bx, by, g[0], g[1], g[2]);
    }
    end(0, "modifier 0x%llx, %d plane%s", (unsigned long long)mod, planes, planes == 1 ? "" : "s");
}
