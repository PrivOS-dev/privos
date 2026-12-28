/* privos-play - play a short sound through PipeWire, or listen to the microphone.
 *
 *   privos-play [-v VOLUME] FILE.wav        play FILE (16/24/32 bit PCM or 32 bit float WAV, 1 or 2 channels) and exit
 *   privos-play --level                     print the level of the default microphone, "LEFT RIGHT" in percent (0..100), ten
 *                                           times a second, until it is killed (the Settings > Sound page shows this as a meter)
 *   privos-play --record SECONDS            record SECONDS from the default microphone and print the highest level (percent)
 *
 * VOLUME is a factor, 1.0 = as recorded in the file (default). Exit status: 0 done, 1 cannot reach the sound server,
 * 2 usage or unreadable file, 3 unsupported file, 4 the stream failed. Plays at most for the length of the file + 4 seconds
 * (the sound server may be there without a session manager that links the stream to the speakers).
 * Built by stage2/89-audio.sh: gcc -O2 -o privos-play privos-play.c $(pkg-config --cflags --libs libpipewire-0.3) -lm */
#include <errno.h>
#include <math.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <spa/param/audio/format-utils.h>
#include <pipewire/pipewire.h>

enum mode { PLAY, LEVEL, RECORD };

struct data {
    struct pw_main_loop *loop;
    struct pw_stream *stream;
    struct spa_source *timer;
    enum mode mode;
    int16_t *samples;                 /* PLAY: the whole file as 16 bit */
    uint32_t frames, pos, channels, rate;
    int flushed;
    int exit_code;
    /* LEVEL / RECORD */
    float peak[2];
    float max_peak;
    uint32_t seen;
    uint32_t every;                   /* frames between two level lines */
    uint32_t until;                   /* RECORD: number of frames to listen to */
};

static void quit(struct data *d, int code)
{
    if (d->exit_code == 0)
        d->exit_code = code;
    pw_main_loop_quit(d->loop);
}

static uint32_t le32(const uint8_t *p) { return p[0] | p[1] << 8 | p[2] << 16 | (uint32_t)p[3] << 24; }
static uint32_t le16(const uint8_t *p) { return p[0] | p[1] << 8; }

/* the WAV file -> 16 bit samples; 0 = ok, 2 = cannot read, 3 = not supported */
static int load_wav(struct data *d, const char *path, float volume)
{
    FILE *f = fopen(path, "rb");
    if (!f) {
        fprintf(stderr, "privos-play: %s: %s\n", path, strerror(errno));
        return 2;
    }
    fseek(f, 0, SEEK_END);
    long size = ftell(f);
    fseek(f, 0, SEEK_SET);
    if (size < 44 || size > (64L << 20)) {
        fclose(f);
        fprintf(stderr, "privos-play: %s: not a usable sound file\n", path);
        return 3;
    }
    uint8_t *buf = malloc(size);
    if (!buf || fread(buf, 1, size, f) != (size_t)size) {
        fclose(f);
        free(buf);
        return 2;
    }
    fclose(f);
    if (memcmp(buf, "RIFF", 4) || memcmp(buf + 8, "WAVE", 4)) {
        free(buf);
        fprintf(stderr, "privos-play: %s: not a WAV file\n", path);
        return 3;
    }
    uint32_t fmt = 0, bits = 0, chans = 0, rate = 0, dlen = 0;
    const uint8_t *data = NULL;
    for (long p = 12; p + 8 <= size;) {
        uint32_t len = le32(buf + p + 4);
        const uint8_t *body = buf + p + 8;
        if (len > (uint32_t)(size - p - 8))
            len = size - p - 8;
        if (!memcmp(buf + p, "fmt ", 4) && len >= 16) {
            fmt = le16(body);
            chans = le16(body + 2);
            rate = le32(body + 4);
            bits = le16(body + 14);
            if (fmt == 0xFFFE && len >= 26)
                fmt = le16(body + 24);          /* WAVE_FORMAT_EXTENSIBLE: the sub format */
        } else if (!memcmp(buf + p, "data", 4)) {
            data = body;
            dlen = len;
            break;
        }
        p += 8 + len + (len & 1);
    }
    if (!data || chans < 1 || chans > 8 || rate < 8000 || rate > 384000 ||
        !((fmt == 1 && (bits == 16 || bits == 24 || bits == 32)) || (fmt == 3 && bits == 32))) {
        free(buf);
        fprintf(stderr, "privos-play: %s: unsupported format (need PCM 16/24/32 bit or float 32 bit)\n", path);
        return 3;
    }
    uint32_t out_ch = chans > 2 ? 2 : chans;
    uint32_t bytes = bits / 8;
    uint32_t frames = dlen / (bytes * chans);
    int16_t *out = calloc((size_t)frames * out_ch + 1, sizeof(int16_t));
    if (!out) {
        free(buf);
        return 2;
    }
    for (uint32_t i = 0; i < frames; i++) {
        for (uint32_t c = 0; c < out_ch; c++) {
            const uint8_t *s = data + ((size_t)i * chans + c) * bytes;
            float v;
            if (fmt == 3) {
                union { uint32_t u; float f; } x = { le32(s) };
                v = x.f;
            } else if (bits == 16) {
                v = (int16_t)le16(s) / 32768.0f;
            } else if (bits == 24) {
                int32_t t = (int32_t)(s[0] << 8 | s[1] << 16 | (uint32_t)s[2] << 24);
                v = t / 2147483648.0f;
            } else {
                v = (int32_t)le32(s) / 2147483648.0f;
            }
            v *= volume;
            if (v > 1.0f) v = 1.0f;
            if (v < -1.0f) v = -1.0f;
            out[(size_t)i * out_ch + c] = (int16_t)lrintf(v * 32767.0f);
        }
    }
    free(buf);
    d->samples = out;
    d->frames = frames;
    d->channels = out_ch;
    d->rate = rate;
    return 0;
}

static void on_play(void *ud)
{
    struct data *d = ud;
    struct pw_buffer *b = pw_stream_dequeue_buffer(d->stream);
    if (!b)
        return;
    struct spa_data *sd = &b->buffer->datas[0];
    uint32_t stride = sizeof(int16_t) * d->channels;
    if (!sd->data) {
        pw_stream_queue_buffer(d->stream, b);
        return;
    }
    uint32_t room = sd->maxsize / stride;
    if (b->requested && b->requested < room)
        room = b->requested;
    uint32_t n = d->frames - d->pos < room ? d->frames - d->pos : room;
    memcpy(sd->data, d->samples + (size_t)d->pos * d->channels, (size_t)n * stride);
    d->pos += n;
    sd->chunk->offset = 0;
    sd->chunk->stride = stride;
    sd->chunk->size = n * stride;
    pw_stream_queue_buffer(d->stream, b);
    if (d->pos >= d->frames && !d->flushed) {
        d->flushed = 1;
        pw_stream_flush(d->stream, true);         /* the "drained" event says when the last sample has been played */
    }
}

static void on_drained(void *ud) { quit(ud, 0); }

static void on_capture(void *ud)
{
    struct data *d = ud;
    struct pw_buffer *b = pw_stream_dequeue_buffer(d->stream);
    if (!b)
        return;
    struct spa_data *sd = &b->buffer->datas[0];
    if (sd->data && sd->chunk->size) {
        const float *s = (const float *)((const uint8_t *)sd->data + sd->chunk->offset);
        uint32_t n = sd->chunk->size / (sizeof(float) * d->channels);
        for (uint32_t i = 0; i < n; i++) {
            for (uint32_t c = 0; c < d->channels && c < 2; c++) {
                float v = fabsf(s[i * d->channels + c]);
                if (v > d->peak[c]) d->peak[c] = v;
            }
            if (d->channels == 1 && d->peak[0] > d->peak[1]) d->peak[1] = d->peak[0];
        }
        d->seen += n;
        if (d->mode == LEVEL && d->seen >= d->every) {
            printf("%d %d\n", (int)(fminf(1.0f, d->peak[0]) * 100.0f + 0.5f), (int)(fminf(1.0f, d->peak[1]) * 100.0f + 0.5f));
            fflush(stdout);
            d->seen = 0;
            d->peak[0] = d->peak[1] = 0.0f;
        } else if (d->mode == RECORD) {
            float m = d->peak[0] > d->peak[1] ? d->peak[0] : d->peak[1];
            if (m > d->max_peak) d->max_peak = m;
            d->peak[0] = d->peak[1] = 0.0f;
            if (d->seen >= d->until) {
                printf("%d\n", (int)(fminf(1.0f, d->max_peak) * 100.0f + 0.5f));
                quit(d, 0);
            }
        }
    }
    pw_stream_queue_buffer(d->stream, b);
}

static void on_state(void *ud, enum pw_stream_state old, enum pw_stream_state state, const char *error)
{
    struct data *d = ud;
    (void)old;
    if (state == PW_STREAM_STATE_ERROR) {
        fprintf(stderr, "privos-play: stream error: %s\n", error ? error : "?");
        quit(d, 4);
    }
}

static void on_timeout(void *ud, uint64_t expirations)
{
    struct data *d = ud;
    (void)expirations;
    fprintf(stderr, "privos-play: gave up (no session manager linking the stream?)\n");
    quit(d, 4);
}

static void on_signal(void *ud, int sig)
{
    (void)sig;
    pw_main_loop_quit(((struct data *)ud)->loop);
}

static const struct pw_stream_events play_events = {
    PW_VERSION_STREAM_EVENTS, .state_changed = on_state, .process = on_play, .drained = on_drained,
};
static const struct pw_stream_events capture_events = {
    PW_VERSION_STREAM_EVENTS, .state_changed = on_state, .process = on_capture,
};

int main(int argc, char **argv)
{
    struct data d;
    memset(&d, 0, sizeof d);
    float volume = 1.0f;
    const char *file = NULL;
    double seconds = 0;
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "-v") && i + 1 < argc)
            volume = (float)atof(argv[++i]);
        else if (!strcmp(argv[i], "--level"))
            d.mode = LEVEL;
        else if (!strcmp(argv[i], "--record") && i + 1 < argc) {
            d.mode = RECORD;
            seconds = atof(argv[++i]);
        } else if (argv[i][0] != '-' && !file)
            file = argv[i];
        else {
            fprintf(stderr, "usage: privos-play [-v VOLUME] FILE.wav | --level | --record SECONDS\n");
            return 2;
        }
    }
    if ((d.mode == PLAY && !file) || volume < 0.0f || volume > 4.0f ||
        (d.mode == RECORD && (seconds <= 0 || seconds > 600))) {
        fprintf(stderr, "usage: privos-play [-v VOLUME] FILE.wav | --level | --record SECONDS\n");
        return 2;
    }
    if (d.mode == PLAY) {
        int rc = load_wav(&d, file, volume);
        if (rc)
            return rc;
    } else {
        d.channels = 2;
        d.rate = 48000;
        d.every = d.rate / 10;
        d.until = (uint32_t)(seconds * d.rate);
    }

    pw_init(&argc, &argv);
    d.loop = pw_main_loop_new(NULL);
    struct pw_loop *loop = pw_main_loop_get_loop(d.loop);
    pw_loop_add_signal(loop, SIGINT, on_signal, &d);
    pw_loop_add_signal(loop, SIGTERM, on_signal, &d);

    char latency[32];
    snprintf(latency, sizeof latency, "%u/%u", d.mode == PLAY ? 1024u : 2048u, d.rate);
    struct pw_properties *props = pw_properties_new(
        PW_KEY_MEDIA_TYPE, "Audio",
        PW_KEY_MEDIA_CATEGORY, d.mode == PLAY ? "Playback" : "Capture",
        PW_KEY_MEDIA_ROLE, d.mode == PLAY ? "Notification" : "Production",
        PW_KEY_APP_NAME, d.mode == PLAY ? "PrivOS sounds" : "PrivOS microphone test",
        PW_KEY_NODE_NAME, d.mode == PLAY ? "privos-sound" : "privos-level",
        PW_KEY_NODE_LATENCY, latency,
        NULL);
    d.stream = pw_stream_new_simple(loop, "privos-play", props, d.mode == PLAY ? &play_events : &capture_events, &d);
    if (!d.stream) {
        fprintf(stderr, "privos-play: cannot create a stream\n");
        return 1;
    }
    uint8_t pod[1024];
    struct spa_pod_builder pb = SPA_POD_BUILDER_INIT(pod, sizeof pod);
    const struct spa_pod *params[1];
    struct spa_audio_info_raw info = SPA_AUDIO_INFO_RAW_INIT(.format = d.mode == PLAY ? SPA_AUDIO_FORMAT_S16 : SPA_AUDIO_FORMAT_F32,
                                                              .channels = d.channels, .rate = d.rate);
    params[0] = spa_format_audio_raw_build(&pb, SPA_PARAM_EnumFormat, &info);
    int rc = pw_stream_connect(d.stream, d.mode == PLAY ? PW_DIRECTION_OUTPUT : PW_DIRECTION_INPUT, PW_ID_ANY,
                               PW_STREAM_FLAG_AUTOCONNECT | PW_STREAM_FLAG_MAP_BUFFERS | PW_STREAM_FLAG_RT_PROCESS, params, 1);
    if (rc < 0) {
        fprintf(stderr, "privos-play: cannot reach the sound server: %s\n", strerror(-rc));
        return 1;
    }
    if (d.mode != LEVEL) {
        d.timer = pw_loop_add_timer(loop, on_timeout, &d);
        double limit = d.mode == PLAY ? (double)d.frames / d.rate + 4.0 : seconds + 6.0;
        struct timespec ts = { (time_t)limit, (long)((limit - (time_t)limit) * 1e9) };
        pw_loop_update_timer(loop, d.timer, &ts, NULL, false);
    }
    pw_main_loop_run(d.loop);
    pw_stream_destroy(d.stream);
    pw_main_loop_destroy(d.loop);
    pw_deinit();
    free(d.samples);
    return d.exit_code;
}
