/* The app's side of sharing the screen, for tools/casttest.py: it takes what an app like Discord takes, and says what it got.
 *
 *   castclient video FD NODE FILE       FD is the connection that the portal has opened: the pictures of NODE. Every half second one line of JSON (how many so far, how
 *                                       large) and the newest picture as FILE (PPM). With CAST_CARD in the environment it wants them in the memory of the graphics card
 *                                       (DMA-BUF) and in no other way: that is how apps get them on a computer whose card draws the desktop
 *   castclient own SECONDS NODE FILE [CATEGORY]   not through the portal, but with a connection of its own, as Discord and OBS may have one: says which nodes it
 *                                       sees, and tries to get the pictures of NODE (0: it lies in wait for the first camera or screen that comes)
 *   castclient make                     asks PipeWire to make a loudspeaker of its own: a part of the sound server that works for this program, outside of its sandbox
 *   castclient module NAME              asks the PulseAudio side to load this module
 *   castclient volume                   turns the loudspeakers down, for everybody
 * With CAST_HIDE in the environment the program cannot be looked at (/proc/PID/root): so an app could try to hide that it comes from a sandbox.
 *   castclient monitor SECONDS          records what the speakers play, through PulseAudio (the monitor of the default output): how loud, how high
 *   castclient app SECONDS NAME         the same for the sound of one program only (the first stream whose application name has NAME in it)
 *
 * gcc --sysroot=ROOTFS ... -lpipewire-0.3 -lpulse (casttest.py does it) */
#include <linux/dma-buf.h>
#include <math.h>
#include <pipewire/pipewire.h>
#include <pulse/pulseaudio.h>
#include <spa/debug/types.h>
#include <spa/param/video/format-utils.h>
#include <spa/param/video/type-info.h>
#include <spa/utils/result.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/prctl.h>

/* ------------------------------------------------------------------------------------------------------------------------------ pictures */
static struct {
  struct pw_main_loop *loop;
  struct pw_stream *stream;
  struct spa_video_info_raw f;
  const char *file;
  unsigned char *pic;
  unsigned long n, seen;
  int own, lurk, card;
  struct pw_core *core;
} v;

static void video_state (void *d, enum pw_stream_state old, enum pw_stream_state state, const char *error) {
  (void) d; (void) old;
  printf ("{\"state\": \"%s\"}\n", state == PW_STREAM_STATE_ERROR && error ? "error" : pw_stream_state_as_string (state));
  if (!v.own && (state == PW_STREAM_STATE_ERROR || state == PW_STREAM_STATE_UNCONNECTED)) pw_main_loop_quit (v.loop);
}

static void video_format (void *d, uint32_t id, const struct spa_pod *param) {
  (void) d;
  struct spa_video_info info = {0};
  if (!param || id != SPA_PARAM_Format || spa_format_parse (param, &info.media_type, &info.media_subtype) < 0 || info.media_subtype != SPA_MEDIA_SUBTYPE_raw) return;
  spa_format_video_raw_parse (param, &v.f);
  v.card = spa_pod_find_prop (param, NULL, SPA_FORMAT_VIDEO_modifier) != NULL;
  free (v.pic);
  v.pic = calloc (v.f.size.width * v.f.size.height, 3);
  uint8_t mem[512];
  struct spa_pod_builder b = SPA_POD_BUILDER_INIT (mem, sizeof mem);
  const struct spa_pod *p = spa_pod_builder_add_object (&b, SPA_TYPE_OBJECT_ParamBuffers, SPA_PARAM_Buffers,
      SPA_PARAM_BUFFERS_buffers, SPA_POD_CHOICE_RANGE_Int (4, 2, 8), SPA_PARAM_BUFFERS_dataType, SPA_POD_CHOICE_FLAGS_Int (v.card ? 1 << SPA_DATA_DmaBuf : (1 << SPA_DATA_MemPtr) | (1 << SPA_DATA_MemFd)));
  pw_stream_update_params (v.stream, &p, 1);
}

static void video_process (void *d) {
  (void) d;
  struct pw_buffer *b, *next;
  if (!(b = pw_stream_dequeue_buffer (v.stream))) return;
  while ((next = pw_stream_dequeue_buffer (v.stream))) { pw_stream_queue_buffer (v.stream, b); b = next; v.n++; }
  struct spa_data *s = &b->buffer->datas[0];
  const unsigned char *data = s->data;
  size_t size = s->chunk->offset + (size_t) v.f.size.height * s->chunk->stride;
  if (s->type == SPA_DATA_DmaBuf) {
    data = mmap (NULL, size, PROT_READ, MAP_SHARED, s->fd, 0);
    if (data == MAP_FAILED) { data = NULL; puts ("{\"card\": \"cannot be read\"}"); }
    else ioctl (s->fd, DMA_BUF_IOCTL_SYNC, &(struct dma_buf_sync) {DMA_BUF_SYNC_START | DMA_BUF_SYNC_READ});
  }
  if (data && v.pic && s->chunk->size > 0) {
    int bgr = v.f.format == SPA_VIDEO_FORMAT_BGRx || v.f.format == SPA_VIDEO_FORMAT_BGRA;
    for (uint32_t y = 0; y < v.f.size.height; y++) {
      const unsigned char *in = data + s->chunk->offset + (size_t) y * s->chunk->stride;
      unsigned char *out = v.pic + (size_t) y * v.f.size.width * 3;
      for (uint32_t x = 0; x < v.f.size.width; x++, in += 4, out += 3) { out[0] = in[bgr ? 2 : 0]; out[1] = in[1]; out[2] = in[bgr ? 0 : 2]; }
    }
    v.n++;
  }
  if (data && s->type == SPA_DATA_DmaBuf) {
    ioctl (s->fd, DMA_BUF_IOCTL_SYNC, &(struct dma_buf_sync) {DMA_BUF_SYNC_END | DMA_BUF_SYNC_READ});
    munmap ((void *) data, size);
  }
  pw_stream_queue_buffer (v.stream, b);
}

static void video_tell (void *d, uint64_t times) {
  (void) d; (void) times;
  if (v.n != v.seen && v.pic) {
    char name[4096];
    snprintf (name, sizeof name, "%s.new", v.file);
    FILE *f = fopen (name, "wb");
    if (f) {
      fprintf (f, "P6 %u %u 255\n", v.f.size.width, v.f.size.height);
      fwrite (v.pic, 3, (size_t) v.f.size.width * v.f.size.height, f);
      fclose (f);
      rename (name, v.file);
    }
  }
  v.seen = v.n;
  printf ("{\"n\": %lu, \"w\": %u, \"h\": %u, \"format\": \"%s\", \"card\": %s}\n", v.n, v.f.size.width, v.f.size.height,
          v.f.format ? spa_debug_type_find_short_name (spa_type_video_format, v.f.format) : "", v.card ? "true" : "false");
}

static int take (uint32_t node) {
  static const struct pw_stream_events ev = {PW_VERSION_STREAM_EVENTS, .state_changed = video_state, .param_changed = video_format, .process = video_process};
  static struct spa_hook hook;
  v.stream = pw_stream_new (v.core, "castclient", pw_properties_new (PW_KEY_MEDIA_TYPE, "Video", PW_KEY_MEDIA_CATEGORY, "Capture", PW_KEY_MEDIA_ROLE, "Screen", NULL));
  pw_stream_add_listener (v.stream, &hook, &ev, NULL);
  uint8_t mem[1024];
  struct spa_pod_builder b = SPA_POD_BUILDER_INIT (mem, sizeof mem);
  struct spa_pod_frame whole, some;
  spa_pod_builder_push_object (&b, &whole, SPA_TYPE_OBJECT_Format, SPA_PARAM_EnumFormat);
  spa_pod_builder_add (&b, SPA_FORMAT_mediaType, SPA_POD_Id (SPA_MEDIA_TYPE_video), SPA_FORMAT_mediaSubtype, SPA_POD_Id (SPA_MEDIA_SUBTYPE_raw),
      SPA_FORMAT_VIDEO_format, SPA_POD_CHOICE_ENUM_Id (5, SPA_VIDEO_FORMAT_BGRx, SPA_VIDEO_FORMAT_BGRx, SPA_VIDEO_FORMAT_BGRA, SPA_VIDEO_FORMAT_RGBx, SPA_VIDEO_FORMAT_RGBA), 0);
  if (getenv ("CAST_CARD")) {                  /* (how the picture may lie there: line by line, or as the card likes it) */
    spa_pod_builder_prop (&b, SPA_FORMAT_VIDEO_modifier, SPA_POD_PROP_FLAG_MANDATORY | SPA_POD_PROP_FLAG_DONT_FIXATE);
    spa_pod_builder_push_choice (&b, &some, SPA_CHOICE_Enum, 0);
    spa_pod_builder_long (&b, 0);
    spa_pod_builder_long (&b, 0);
    spa_pod_builder_long (&b, 0x00ffffffffffffffLL);
    spa_pod_builder_pop (&b, &some);
  }
  spa_pod_builder_add (&b, SPA_FORMAT_VIDEO_size, SPA_POD_CHOICE_RANGE_Rectangle (&SPA_RECTANGLE (1280, 720), &SPA_RECTANGLE (1, 1), &SPA_RECTANGLE (8192, 8192)),
      SPA_FORMAT_VIDEO_framerate, SPA_POD_CHOICE_RANGE_Fraction (&SPA_FRACTION (30, 1), &SPA_FRACTION (0, 1), &SPA_FRACTION (60, 1)), 0);
  const struct spa_pod *p = spa_pod_builder_pop (&b, &whole);
  return pw_stream_connect (v.stream, PW_DIRECTION_INPUT, node, PW_STREAM_FLAG_AUTOCONNECT | PW_STREAM_FLAG_MAP_BUFFERS, &p, 1);
}

static void own_sees (void *d, uint32_t id, uint32_t may, const char *type, uint32_t version, const struct spa_dict *p) {
  (void) d; (void) may; (void) version;
  if (strcmp (type, PW_TYPE_INTERFACE_Node)) return;
  const char *c = p ? spa_dict_lookup (p, PW_KEY_MEDIA_CLASS) : NULL, *n = p ? spa_dict_lookup (p, PW_KEY_NODE_NAME) : NULL;
  printf ("{\"node\": %u, \"class\": \"%s\", \"name\": \"%s\"}\n", id, c ? c : "", n ? n : "");
  if (v.lurk && !v.stream && c && !strcmp (c, "Video/Source")) take (id);
}
static void own_end (void *d, uint64_t times) { (void) d; (void) times; pw_main_loop_quit (v.loop); }

static int video (int fd, uint32_t node, const char *file, int seconds, const char *category) {
  v.file = file;
  v.own = fd < 0;
  v.lurk = v.own && !node;
  pw_init (NULL, NULL);
  v.loop = pw_main_loop_new (NULL);
  struct pw_context *c = pw_context_new (pw_main_loop_get_loop (v.loop), category ? pw_properties_new (PW_KEY_MEDIA_CATEGORY, category, NULL) : NULL, 0);
  v.core = !c ? NULL : v.own ? pw_context_connect (c, NULL, 0) : pw_context_connect_fd (c, fd, NULL, 0);
  if (!v.core) { puts ("{\"state\": \"no connection\"}"); return 1; }
  static const struct pw_registry_events re = {PW_VERSION_REGISTRY_EVENTS, .global = own_sees};
  static struct spa_hook rh;
  pw_registry_add_listener (pw_core_get_registry (v.core, PW_VERSION_REGISTRY, 0), &rh, &re, NULL);
  if (v.own) {
    struct timespec end = {seconds, 0};
    pw_loop_update_timer (pw_main_loop_get_loop (v.loop), pw_loop_add_timer (pw_main_loop_get_loop (v.loop), own_end, NULL), &end, NULL, false);
  }
  if (!v.lurk && take (node) < 0) return 1;
  struct spa_source *t = pw_loop_add_timer (pw_main_loop_get_loop (v.loop), video_tell, NULL);
  struct timespec half = {0, 500000000};
  pw_loop_update_timer (pw_main_loop_get_loop (v.loop), t, &half, &half, false);
  pw_main_loop_run (v.loop);
  puts ("{\"state\": \"end\"}");
  return 0;
}

/* ------------------------------------------------------------------------------------------------- can the server be made to do something for the app */
static void make_refused (void *d, uint32_t id, int seq, int res, const char *message) { (void) d; (void) id; (void) seq; (void) message; printf ("{\"refused\": \"%s\"}\n", spa_strerror (res)); }
static void make_worked (void *d, uint32_t id) { (void) d; printf ("{\"made\": %u}\n", id); }
static int make (void) {
  pw_init (NULL, NULL);
  v.loop = pw_main_loop_new (NULL);
  struct pw_context *c = pw_context_new (pw_main_loop_get_loop (v.loop), pw_properties_new (PW_KEY_MEDIA_CATEGORY, "Manager", NULL), 0);
  if (!c || !(v.core = pw_context_connect (c, NULL, 0))) { puts ("{\"state\": \"no connection\"}"); return 1; }
  static const struct pw_core_events ce = {PW_VERSION_CORE_EVENTS, .error = make_refused};
  static const struct pw_proxy_events pe = {PW_VERSION_PROXY_EVENTS, .bound = make_worked};
  static struct spa_hook ch, ph;
  pw_core_add_listener (v.core, &ch, &ce, NULL);
  const struct spa_dict_item with[] = {SPA_DICT_ITEM_INIT (SPA_KEY_FACTORY_NAME, "support.null-audio-sink"), SPA_DICT_ITEM_INIT (PW_KEY_NODE_NAME, "castclient"),
                                       SPA_DICT_ITEM_INIT (PW_KEY_MEDIA_CLASS, "Audio/Sink"), SPA_DICT_ITEM_INIT ("audio.position", "FL,FR")};
  struct pw_proxy *p = pw_core_create_object (v.core, "adapter", PW_TYPE_INTERFACE_Node, PW_VERSION_NODE, &SPA_DICT_INIT_ARRAY (with), 0);
  if (p) pw_proxy_add_listener (p, &ph, &pe, NULL);
  struct timespec end = {2, 0};
  pw_loop_update_timer (pw_main_loop_get_loop (v.loop), pw_loop_add_timer (pw_main_loop_get_loop (v.loop), own_end, NULL), &end, NULL, false);
  pw_main_loop_run (v.loop);
  puts ("{\"state\": \"end\"}");
  return 0;
}

/* --------------------------------------------------------------------------------------------------------------------------------- sound */
static struct { pa_mainloop *m; pa_context *c; pa_stream *s; const char *name; char source[256]; uint32_t input; int ready, done; float *b; size_t n, max; } a;

static void sound_read (pa_stream *s, size_t bytes, void *d) {
  (void) d;
  const void *p;
  while (pa_stream_readable_size (s) > 0 && pa_stream_peek (s, &p, &bytes) >= 0 && bytes > 0) {
    size_t k = bytes / sizeof (float);
    if (k > a.max - a.n) k = a.max - a.n;
    if (p) memcpy (a.b + a.n, p, k * sizeof (float));
    a.n += k;
    pa_stream_drop (s);
  }
}
static void sound_server (pa_context *c, const pa_server_info *i, void *d) { (void) c; (void) d; snprintf (a.source, sizeof a.source, "%s.monitor", i && i->default_sink_name ? i->default_sink_name : ""); a.done = 1; }
static void sound_input (pa_context *c, const pa_sink_input_info *i, int eol, void *d) {
  (void) c; (void) d;
  if (eol) { a.done = 1; return; }
  const char *n = pa_proplist_gets (i->proplist, PA_PROP_APPLICATION_NAME), *m = i->name;
  printf ("{\"stream\": \"%s\"}\n", n ? n : m ? m : "");
  if (a.input == PA_INVALID_INDEX && ((n && strstr (n, a.name)) || (m && strstr (m, a.name)))) a.input = i->index;
}
static void sound_state (pa_context *c, void *d) { (void) d; pa_context_state_t s = pa_context_get_state (c); a.ready = s == PA_CONTEXT_READY ? 1 : PA_CONTEXT_IS_GOOD (s) ? 0 : -1; }
static void turn (void) { pa_mainloop_iterate (a.m, 1, NULL); }

static int sound_server_is_there (void) {
  a.m = pa_mainloop_new ();
  a.c = pa_context_new (pa_mainloop_get_api (a.m), "castclient");
  pa_context_set_state_callback (a.c, sound_state, NULL);
  if (pa_context_connect (a.c, NULL, PA_CONTEXT_NOAUTOSPAWN, NULL) < 0) a.ready = -1;
  while (!a.ready) turn ();
  if (a.ready < 0) printf ("{\"error\": \"%s\"}\n", pa_strerror (pa_context_errno (a.c)));
  return a.ready > 0;
}

static void module_answer (pa_context *c, uint32_t index, void *d) {
  (void) d;
  printf ("{\"module\": \"%s\"}\n", index != PA_INVALID_INDEX ? "loaded" : pa_strerror (pa_context_errno (c)));
  a.done = 1;
}
static int module (const char *name) {
  if (!sound_server_is_there ()) return 1;
  pa_operation_unref (pa_context_load_module (a.c, name, "", module_answer, NULL));
  while (!a.done) turn ();
  return 0;
}
static void volume_answer (pa_context *c, int worked, void *d) {
  (void) d;
  printf ("{\"volume\": \"%s\"}\n", worked ? "changed" : pa_strerror (pa_context_errno (c)));
  a.done = 1;
}
static int volume (void) {
  pa_cvolume v;
  if (!sound_server_is_there ()) return 1;
  pa_cvolume_set (&v, 2, PA_VOLUME_NORM / 2);
  pa_operation_unref (pa_context_set_sink_volume_by_name (a.c, "@DEFAULT_SINK@", &v, volume_answer, NULL));
  while (!a.done) turn ();
  return 0;
}

static int sound (double seconds, const char *name) {
  a.name = name;
  a.input = PA_INVALID_INDEX;
  if (!sound_server_is_there ()) return 1;
  pa_operation_unref (pa_context_get_server_info (a.c, sound_server, NULL));
  while (!a.done) turn ();
  if (name) {
    a.done = 0;
    pa_operation_unref (pa_context_get_sink_input_info_list (a.c, sound_input, NULL));
    while (!a.done) turn ();
    if (a.input == PA_INVALID_INDEX) { puts ("{\"error\": \"no such stream\"}"); return 1; }
  }
  const pa_sample_spec spec = {PA_SAMPLE_FLOAT32LE, 48000, 1};
  a.max = (size_t) (seconds * 48000);
  a.b = calloc (a.max, sizeof (float));
  a.s = pa_stream_new (a.c, "what is heard", &spec, NULL);
  pa_stream_set_read_callback (a.s, sound_read, NULL);
  if (name) pa_stream_set_monitor_stream (a.s, a.input);
  const pa_buffer_attr attr = {(uint32_t) -1, (uint32_t) -1, (uint32_t) -1, (uint32_t) -1, 48000 / 20 * sizeof (float)};
  if (pa_stream_connect_record (a.s, a.source, &attr, PA_STREAM_ADJUST_LATENCY) < 0) { printf ("{\"error\": \"%s\"}\n", pa_strerror (pa_context_errno (a.c))); return 1; }
  while (a.n < a.max && PA_STREAM_IS_GOOD (pa_stream_get_state (a.s))) turn ();
  double sum = 0;
  unsigned long up = 0;
  size_t from = a.n / 4;                       /* (the beginning may be silent) */
  for (size_t i = from + 1; i < a.n; i++) { sum += a.b[i] * a.b[i]; if (a.b[i - 1] < 0 && a.b[i] >= 0) up++; }
  printf ("{\"source\": \"%s\", \"samples\": %zu, \"rms\": %.4f, \"hz\": %.0f}\n", a.source, a.n, a.n > from ? sqrt (sum / (a.n - from)) : 0, a.n > from ? up * 48000.0 / (a.n - from) : 0);
  return 0;
}

int main (int n, char **w) {
  setvbuf (stdout, NULL, _IOLBF, 0);
  if (n == 5 && !strcmp (w[1], "video")) return video (atoi (w[2]), strtoul (w[3], NULL, 10), w[4], 0, NULL);
  if ((n == 5 || n == 6) && !strcmp (w[1], "own")) return video (-1, strtoul (w[3], NULL, 10), w[4], atoi (w[2]), n == 6 ? w[5] : NULL);
  if (getenv ("CAST_HIDE")) prctl (PR_SET_DUMPABLE, 0);
  if (n == 2 && !strcmp (w[1], "volume")) return volume ();
  if (n == 2 && !strcmp (w[1], "make")) return make ();
  if (n == 3 && !strcmp (w[1], "module")) return module (w[2]);
  if (n == 3 && !strcmp (w[1], "monitor")) return sound (atof (w[2]), NULL);
  if (n == 4 && !strcmp (w[1], "app")) return sound (atof (w[2]), w[3]);
  return 2;
}
