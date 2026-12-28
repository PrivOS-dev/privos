/* hwlook - asks the hardware the way a program does it that does not trust the system: the processor itself (CPUID), and OpenGL and Vulkan for the card
 *
 *   hwlook [NODE]      NODE: the card (/dev/dri/renderD128); without it only the processor is asked
 *
 * One line of JSON. What is not there is left out:
 *   {"cpu": "AMD Ryzen 7 ...", "family": 25, "model": 33, "stepping": 2, "l3": 98304, "l3all": 98304, "ram": 32505856,
 *    "gl": "AMD Radeon RX ...", "glvendor": "AMD", "vk": ["AMD Radeon RX ... (RADV NAVI31)"]}          (sizes in KiB)
 * For Settings > Hardware Spoof ("Check") and /usr/lib/privos/spoof. It has no special rights and needs none. */
#define _GNU_SOURCE
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <GLES3/gl3.h>
#include <cpuid.h>
#include <dlfcn.h>
#include <fcntl.h>
#include <gbm.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/sysinfo.h>
#include <unistd.h>

static void text(const char *name, const char *s)
{
    if (name) printf(", \"%s\": ", name);
    putchar('"');
    for (; *s; ++s) if (*s >= ' ' && *s < 127 && *s != '"' && *s != '\\') putchar(*s);
    putchar('"');
}

static void processor(void)
{
    unsigned r[12], a, b, c, d, most = __get_cpuid_max(0x80000000, NULL), low = __get_cpuid_max(0, NULL);
    char name[49], out[49];
    int n = 0, amd;

    __cpuid(0, a, b, c, d);
    amd = b == signature_AMD_ebx;
    if (most >= 0x80000004) {
        for (unsigned i = 0; i < 3; ++i) __cpuid(0x80000002 + i, r[i * 4], r[i * 4 + 1], r[i * 4 + 2], r[i * 4 + 3]);
        memcpy(name, r, 48);
        name[48] = 0;
        for (const char *p = name; *p; ++p)                     /* (the way the kernel writes it: no spaces at the ends, never two of them) */
            if (*p != ' ' || (n && out[n - 1] != ' ')) out[n++] = *p;
        while (n && out[n - 1] == ' ') --n;
        out[n] = 0;
        printf("\"cpu\": ");
        text(NULL, out);
    } else printf("\"cpu\": \"\"");
    __cpuid(1, a, b, c, d);
    unsigned family = (a >> 8) & 15, model = (a >> 4) & 15;
    if (family == 6 || family == 15) model |= ((a >> 16) & 15) << 4;
    if (family == 15) family += (a >> 20) & 255;
    printf(", \"family\": %u, \"model\": %u, \"stepping\": %u", family, model, a & 15);
    unsigned leaf = amd ? 0x8000001d : 4;
    if (leaf <= (amd ? most : low))
        for (unsigned i = 0; i < 16; ++i) {
            __cpuid_count(leaf, i, a, b, c, d);
            if (!(a & 31)) break;
            if (((a >> 5) & 7) == 3) { printf(", \"l3\": %llu", ((b & 0xfff) + 1ull) * (((b >> 12) & 0x3ff) + 1) * (((b >> 22) & 0x3ff) + 1) * (c + 1ull) / 1024); break; }
        }
    if (amd && most >= 0x80000006) {
        __cpuid(0x80000006, a, b, c, d);
        if (d >> 18) printf(", \"l3all\": %u", (d >> 18) * 512);
    }
}

static void opengl(int fd)
{
    struct gbm_device *gbm = gbm_create_device(fd);
    EGLDisplay dpy = gbm ? eglGetPlatformDisplay(EGL_PLATFORM_GBM_KHR, gbm, NULL) : EGL_NO_DISPLAY;
    static const EGLint cfg[] = { EGL_SURFACE_TYPE, EGL_WINDOW_BIT, EGL_RENDERABLE_TYPE, EGL_OPENGL_ES2_BIT, EGL_NONE }, ctx[] = { EGL_CONTEXT_CLIENT_VERSION, 2, EGL_NONE };
    EGLConfig config;
    EGLint n = 0;

    if (dpy == EGL_NO_DISPLAY || !eglInitialize(dpy, NULL, NULL)) return;
    eglBindAPI(EGL_OPENGL_ES_API);
    if (!eglChooseConfig(dpy, cfg, &config, 1, &n) || !n) return;
    EGLContext c = eglCreateContext(dpy, config, EGL_NO_CONTEXT, ctx);
    if (c == EGL_NO_CONTEXT || !eglMakeCurrent(dpy, EGL_NO_SURFACE, EGL_NO_SURFACE, c)) return;
    const char *r = (const char *)glGetString(GL_RENDERER), *v = (const char *)glGetString(GL_VENDOR);
    if (r) text("gl", r);
    if (v) text("glvendor", v);
}

/* the few things of Vulkan that are needed (vulkan.h is not there where this is built) */
typedef struct { int type; const void *next; const char *app; uint32_t appv; const char *engine; uint32_t enginev, api; } AppInfo;
typedef struct { int type; const void *next; uint32_t flags; const AppInfo *app; uint32_t layers; const char *const *layer; uint32_t exts; const char *const *ext; } InstanceInfo;

static void vulkan(void)
{
    void *lib = dlopen("libvulkan.so.1", RTLD_NOW | RTLD_LOCAL), *inst = NULL, *dev[8];
    if (!lib) return;
    int (*create)(const InstanceInfo *, const void *, void **) = (int (*)(const InstanceInfo *, const void *, void **))dlsym(lib, "vkCreateInstance");
    int (*list)(void *, uint32_t *, void **) = (int (*)(void *, uint32_t *, void **))dlsym(lib, "vkEnumeratePhysicalDevices");
    void (*props)(void *, void *) = (void (*)(void *, void *))dlsym(lib, "vkGetPhysicalDeviceProperties");
    AppInfo app = { 0, NULL, "hwlook", 1, NULL, 0, 1u << 22 };
    InstanceInfo info = { 1, NULL, 0, &app, 0, NULL, 0, NULL };
    uint32_t n = 8;
    int out = 0;

    if (!create || !list || !props || create(&info, NULL, &inst) || !inst || list(inst, &n, dev) < 0) return;
    for (uint32_t i = 0; i < n; ++i) {
        union { uint32_t w[1024]; char c[4096]; } p;                /* VkPhysicalDeviceProperties: type at 16, name at 20 (256 letters) */
        memset(&p, 0, sizeof p);
        props(dev[i], &p);
        if (p.w[4] == 4) continue;                              /* (the processor that plays a card) */
        p.c[20 + 255] = 0;
        printf(out++ ? ", " : ", \"vk\": [");
        text(NULL, p.c + 20);
    }
    if (out) putchar(']');
}

int main(int argc, char **argv)
{
    struct sysinfo si;
    if (argc > 2 || (argc == 2 && strncmp(argv[1], "/dev/dri/", 9))) { fputs("usage: hwlook [/dev/dri/NODE]\n", stderr); return 64; }
    alarm(15);
    putchar('{');
    processor();
    if (!sysinfo(&si)) printf(", \"ram\": %llu", (unsigned long long)si.totalram * si.mem_unit / 1024);
    fflush(stdout);                                             /* (a driver that dies takes only its own part with it) */
    if (argc == 2) {
        int fd = open(argv[1], O_RDWR | O_CLOEXEC);
        if (fd >= 0) opengl(fd);
        fflush(stdout);
        vulkan();
    }
    puts("}");
    return 0;
}
