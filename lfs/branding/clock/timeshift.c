/* timeshift.so - LD_PRELOAD shim for the throw-away Tor of the clock sync ("probe", see timesync.py).
 *
 * With PRIVOS_FAKE_TIME=<seconds since 1970> set, the wall clock a program sees (time, gettimeofday, clock_gettime with
 * CLOCK_REALTIME and CLOCK_REALTIME_COARSE) starts at that value when the library is loaded and then runs at the normal speed.
 * Monotonic clocks are left alone. Without the variable (or with a value that is not a positive number) nothing is changed.
 *
 * Why: the probe Tor has to see a time that is certainly not ahead of the real time (the "floor" of the sync), whatever the
 * system clock says; the system clock itself is never touched by it. Only the probe process is shifted, nothing else.
 *
 * Build (stage2/95-timesync.sh):  gcc -O2 -shared -fPIC -o timeshift.so timeshift.c -ldl
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdlib.h>
#include <time.h>
#include <sys/time.h>

static int (*real_clock_gettime)(clockid_t, struct timespec *);
static struct timespec t0;       /* CLOCK_MONOTONIC when the library was loaded */
static long long base;           /* the fake time (seconds) at that moment */
static int active;

static void init(void) __attribute__((constructor));
static void init(void)
{
    const char *e = getenv("PRIVOS_FAKE_TIME");
    real_clock_gettime = (int (*)(clockid_t, struct timespec *))dlsym(RTLD_NEXT, "clock_gettime");
    if (!real_clock_gettime || !e || !*e)
        return;
    char *end = NULL;
    long long v = strtoll(e, &end, 10);
    if (end == e || *end != '\0' || v <= 0)
        return;
    if (real_clock_gettime(CLOCK_MONOTONIC, &t0) != 0)
        return;
    base = v;
    active = 1;
}

static void fake_now(struct timespec *ts)
{
    struct timespec m;
    real_clock_gettime(CLOCK_MONOTONIC, &m);
    long long s = (long long)m.tv_sec - (long long)t0.tv_sec;
    long n = m.tv_nsec - t0.tv_nsec;
    if (n < 0) {
        s--;
        n += 1000000000L;
    }
    ts->tv_sec = (time_t)(base + s);
    ts->tv_nsec = n;
}

int clock_gettime(clockid_t id, struct timespec *ts)
{
    if (!real_clock_gettime)
        real_clock_gettime = (int (*)(clockid_t, struct timespec *))dlsym(RTLD_NEXT, "clock_gettime");
    if (active && ts && (id == CLOCK_REALTIME || id == CLOCK_REALTIME_COARSE)) {
        fake_now(ts);
        return 0;
    }
    return real_clock_gettime(id, ts);
}

int gettimeofday(struct timeval *tv, void *tz)
{
    if (!active) {
        int (*real)(struct timeval *, void *) = (int (*)(struct timeval *, void *))dlsym(RTLD_NEXT, "gettimeofday");
        return real(tv, tz);
    }
    if (tv) {
        struct timespec ts;
        fake_now(&ts);
        tv->tv_sec = ts.tv_sec;
        tv->tv_usec = ts.tv_nsec / 1000;
    }
    if (tz) {
        ((int *)tz)[0] = 0;         /* struct timezone: minuteswest, dsttime */
        ((int *)tz)[1] = 0;
    }
    return 0;
}

time_t time(time_t *out)
{
    if (!active) {
        time_t (*real)(time_t *) = (time_t (*)(time_t *))dlsym(RTLD_NEXT, "time");
        return real(out);
    }
    struct timespec ts;
    fake_now(&ts);
    if (out)
        *out = ts.tv_sec;
    return ts.tv_sec;
}
