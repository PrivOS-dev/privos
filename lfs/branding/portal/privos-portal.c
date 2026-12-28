/* privos-portal - the desktop's side of what an app from Flathub may ask for (the backend of xdg-desktop-portal).
 *
 * Such an app sees its own folders and nothing else. When it wants a file, wants to save one, has a link for another program or a question for the user,
 * it asks xdg-desktop-portal, and that asks this program. The windows are made by the shell (Portal.qml): the question goes to it as one line of JSON through
 * $XDG_RUNTIME_DIR/privos-portal, one connection for each, and one line comes back. What needs no window is answered here: the dark look, the accent colour,
 * and notifications, which are passed on to the shell the usual way (org.freedesktop.Notifications).
 *
 * D-Bus starts it when somebody asks (org.freedesktop.impl.portal.desktop.privos). It has no rights of its own and reads one file: the settings of the shell. */
#include <gio/gio.h>
#include <gio/gdesktopappinfo.h>
#include <gio/gunixsocketaddress.h>
#include <json-glib/json-glib.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define NAME "org.freedesktop.impl.portal.desktop.privos"
#define PATH "/org/freedesktop/portal/desktop"
#define IMPL "org.freedesktop.impl.portal."
enum { DONE, CANCELLED, FAILED };

static const char XML[] =
#define IN(t, n) "<arg type='" t "' name='" n "' direction='in'/>"
#define OUT(t, n) "<arg type='" t "' name='" n "' direction='out'/>"
#define WHO IN("o", "handle") IN("s", "app_id") IN("s", "parent_window")
#define ANSWER OUT("u", "response") OUT("a{sv}", "results")
  "<node>"
  "<interface name='" IMPL "FileChooser'>"
    "<method name='OpenFile'>" WHO IN("s", "title") IN("a{sv}", "options") ANSWER "</method>"
    "<method name='SaveFile'>" WHO IN("s", "title") IN("a{sv}", "options") ANSWER "</method>"
    "<method name='SaveFiles'>" WHO IN("s", "title") IN("a{sv}", "options") ANSWER "</method>"
  "</interface>"
  "<interface name='" IMPL "AppChooser'>"
    "<method name='ChooseApplication'>" WHO IN("as", "choices") IN("a{sv}", "options") ANSWER "</method>"
    "<method name='UpdateChoices'>" IN("o", "handle") IN("as", "choices") "</method>"
  "</interface>"
  "<interface name='" IMPL "Access'>"
    "<method name='AccessDialog'>" WHO IN("s", "title") IN("s", "subtitle") IN("s", "body") IN("a{sv}", "options") ANSWER "</method>"
  "</interface>"
  "<interface name='" IMPL "Settings'>"
    "<method name='ReadAll'>" IN("as", "namespaces") OUT("a{sa{sv}}", "value") "</method>"
    "<method name='Read'>" IN("s", "namespace") IN("s", "key") OUT("v", "value") "</method>"
    "<signal name='SettingChanged'><arg type='s' name='namespace'/><arg type='s' name='key'/><arg type='v' name='value'/></signal>"
    "<property name='version' type='u' access='read'/>"
  "</interface>"
  "<interface name='" IMPL "Notification'>"
    "<method name='AddNotification'>" IN("s", "app_id") IN("s", "id") IN("a{sv}", "notification") "</method>"
    "<method name='RemoveNotification'>" IN("s", "app_id") IN("s", "id") "</method>"
    "<signal name='ActionInvoked'><arg type='s' name='app_id'/><arg type='s' name='id'/><arg type='s' name='action'/><arg type='av' name='parameter'/></signal>"
    "<property name='SupportedOptions' type='a{sv}' access='read'/>"
    "<property name='version' type='u' access='read'/>"
  "</interface>"
  "<interface name='" IMPL "Request'><method name='Close'/></interface>"
  "</node>";

static GDBusConnection *bus;
static GDBusNodeInfo *node;
static GMainLoop *loop;

/* ------------------------------------------------------------------------------------------------------------------ a question for the user */
typedef struct {
  GDBusMethodInvocation *inv;          /* NULL as soon as it is answered */
  GVariant *options;
  char *text;                          /* the question, one line of JSON */
  guint request;                       /* the object by which the app can take it back */
  GCancellable *stop;
  GSocketConnection *line;
  GDataInputStream *in;
} Question;

static void answer (Question *q, guint response, GVariant *results) {
  if (!q->inv) return;
  if (!results) results = g_variant_new ("a{sv}", NULL);
  g_dbus_method_invocation_return_value (q->inv, g_variant_new ("(u@a{sv})", response, results));
  q->inv = NULL;
}

static void question_free (Question *q) {
  answer (q, FAILED, NULL);
  if (q->request) g_dbus_connection_unregister_object (bus, q->request);
  g_clear_pointer (&q->options, g_variant_unref);
  g_clear_object (&q->in);
  if (q->line) g_io_stream_close (G_IO_STREAM (q->line), NULL, NULL);
  g_clear_object (&q->line);
  g_clear_object (&q->stop);
  g_free (q->text);
  g_free (q);
}

/* [["id", "value"], ...] -> a(ss) */
static GVariant *pairs (JsonArray *a) {
  GVariantBuilder b;
  g_variant_builder_init (&b, G_VARIANT_TYPE ("a(ss)"));
  for (guint i = 0; a && i < json_array_get_length (a); i++) {
    JsonArray *p = JSON_NODE_HOLDS_ARRAY (json_array_get_element (a, i)) ? json_array_get_array_element (a, i) : NULL;
    if (p && json_array_get_length (p) == 2)
      g_variant_builder_add (&b, "(ss)", json_array_get_string_element (p, 0), json_array_get_string_element (p, 1));
  }
  return g_variant_builder_end (&b);
}

static JsonArray *array_of (JsonObject *o, const char *key) {
  JsonNode *n = json_object_get_member (o, key);
  return n && JSON_NODE_HOLDS_ARRAY (n) ? json_node_get_array (n) : NULL;
}

/* {"response": 0, "paths": [...], "filter": 0, "choices": [[...]], "choice": "org.example.App"} -> what the portal wants to hear */
static void answered (GObject *source, GAsyncResult *res, gpointer data) {
  Question *q = data;
  g_autofree char *text = g_data_input_stream_read_line_finish_utf8 (G_DATA_INPUT_STREAM (source), res, NULL, NULL);
  g_autoptr (JsonParser) p = json_parser_new ();
  if (text && json_parser_load_from_data (p, text, -1, NULL) && JSON_NODE_HOLDS_OBJECT (json_parser_get_root (p))) {
    JsonObject *o = json_node_get_object (json_parser_get_root (p));
    guint response = json_object_get_int_member_with_default (o, "response", FAILED);
    GVariantBuilder b;
    g_variant_builder_init (&b, G_VARIANT_TYPE_VARDICT);
    JsonArray *paths = array_of (o, "paths");
    if (paths) {
      GVariantBuilder u;
      g_variant_builder_init (&u, G_VARIANT_TYPE_STRING_ARRAY);
      for (guint i = 0; i < json_array_get_length (paths); i++) {
        g_autofree char *uri = g_filename_to_uri (json_array_get_string_element (paths, i), NULL, NULL);
        if (uri) g_variant_builder_add (&u, "s", uri);
      }
      g_variant_builder_add (&b, "{sv}", "uris", g_variant_builder_end (&u));
      g_variant_builder_add (&b, "{sv}", "writable", g_variant_new_boolean (TRUE));
    }
    if (array_of (o, "choices")) g_variant_builder_add (&b, "{sv}", "choices", pairs (array_of (o, "choices")));
    g_autoptr (GVariant) filters = g_variant_lookup_value (q->options, "filters", G_VARIANT_TYPE ("a(sa(us))"));
    gint64 n = json_object_get_int_member_with_default (o, "filter", -1);
    if (filters && n >= 0 && n < (gint64) g_variant_n_children (filters)) {
      g_autoptr (GVariant) f = g_variant_get_child_value (filters, n);
      g_variant_builder_add (&b, "{sv}", "current_filter", f);
    }
    const char *choice = json_object_get_string_member_with_default (o, "choice", NULL);
    if (choice) g_variant_builder_add (&b, "{sv}", "choice", g_variant_new_string (choice));
    answer (q, response > FAILED ? FAILED : response, g_variant_builder_end (&b));
  }
  question_free (q);
}

static void connected (GObject *source, GAsyncResult *res, gpointer data) {
  Question *q = data;
  g_autoptr (GError) e = NULL;
  q->line = g_socket_client_connect_finish (G_SOCKET_CLIENT (source), res, &e);
  if (!q->line || !g_output_stream_write_all (g_io_stream_get_output_stream (G_IO_STREAM (q->line)), q->text, strlen (q->text), NULL, NULL, &e)) {
    if (!g_cancellable_is_cancelled (q->stop)) g_printerr ("privos-portal: the shell does not answer: %s\n", e->message);
    question_free (q);
    return;
  }
  q->in = g_data_input_stream_new (g_io_stream_get_input_stream (G_IO_STREAM (q->line)));
  g_data_input_stream_read_line_async (q->in, G_PRIORITY_DEFAULT, q->stop, answered, q);
}

static void request_call (GDBusConnection *c, const char *sender, const char *path, const char *iface, const char *method, GVariant *args, GDBusMethodInvocation *inv, gpointer data) {
  (void) c; (void) sender; (void) path; (void) iface; (void) method; (void) args;
  Question *q = data;
  g_dbus_method_invocation_return_value (inv, NULL);
  answer (q, CANCELLED, NULL);
  g_cancellable_cancel (q->stop);                                    /* (the reading ends, and with it the question and its window) */
}
static const GDBusInterfaceVTable request_table = { request_call, NULL, NULL, { 0 } };

/* takes the builder: {"kind": ..., "app": ..., ...} */
static void ask (GDBusMethodInvocation *inv, JsonBuilder *j, GVariant *options) {
  json_builder_end_object (j);
  g_autoptr (JsonGenerator) g = json_generator_new ();
  g_autoptr (JsonNode) root = json_builder_get_root (j);
  json_generator_set_root (g, root);
  g_autofree char *json = json_generator_to_data (g, NULL);
  Question *q = g_new0 (Question, 1);
  q->inv = inv;
  q->options = g_variant_ref (options);
  q->text = g_strconcat (json, "\n", NULL);
  q->stop = g_cancellable_new ();
  const char *handle;
  g_autoptr (GVariant) first = g_variant_get_child_value (g_dbus_method_invocation_get_parameters (inv), 0);
  handle = g_variant_get_string (first, NULL);
  q->request = g_dbus_connection_register_object (bus, handle, g_dbus_node_info_lookup_interface (node, IMPL "Request"), &request_table, q, NULL, NULL);
  g_autofree char *path = g_build_filename (g_get_user_runtime_dir (), "privos-portal", NULL);
  g_autoptr (GSocketAddress) to = g_unix_socket_address_new (path);
  g_autoptr (GSocketClient) client = g_socket_client_new ();
  g_socket_client_connect_async (client, G_SOCKET_CONNECTABLE (to), q->stop, connected, q);
}

static JsonBuilder *begin (const char *kind, const char *app) {
  JsonBuilder *j = json_builder_new ();
  json_builder_begin_object (j);
  json_builder_set_member_name (j, "kind");
  json_builder_add_string_value (j, kind);
  json_builder_set_member_name (j, "app");
  json_builder_add_string_value (j, app);
  return j;
}

static void say (JsonBuilder *j, const char *key, const char *text) {
  if (!text || !g_utf8_validate (text, -1, NULL)) return;
  json_builder_set_member_name (j, key);
  json_builder_add_string_value (j, text);
}

/* options that go to the shell as they are */
static void pass (JsonBuilder *j, GVariant *options, const char *key, const char *type) {
  g_autoptr (GVariant) v = g_variant_lookup_value (options, key, G_VARIANT_TYPE (type));
  if (!v) return;
  json_builder_set_member_name (j, key);
  json_builder_add_value (j, json_gvariant_serialize (v));
}

static void say_path (JsonBuilder *j, GVariant *options, const char *key) {
  g_autoptr (GVariant) v = g_variant_lookup_value (options, key, G_VARIANT_TYPE_BYTESTRING);
  if (v) say (j, key, g_variant_get_bytestring (v));
}

static void files (const char *kind, GVariant *args, GDBusMethodInvocation *inv) {
  const char *app, *title;
  g_autoptr (GVariant) o = NULL;
  g_variant_get (args, "(&o&s&s&s@a{sv})", NULL, &app, NULL, &title, &o);
  g_autoptr (JsonBuilder) j = begin (kind, app);
  say (j, "title", title);
  pass (j, o, "accept_label", "s");
  pass (j, o, "multiple", "b");
  pass (j, o, "directory", "b");
  pass (j, o, "filters", "a(sa(us))");
  pass (j, o, "current_filter", "(sa(us))");
  pass (j, o, "choices", "a(ssa(ss)s)");
  pass (j, o, "current_name", "s");
  say_path (j, o, "current_folder");
  say_path (j, o, "current_file");
  g_autoptr (GVariant) names = g_variant_lookup_value (o, "files", G_VARIANT_TYPE_BYTESTRING_ARRAY);
  if (names) {
    json_builder_set_member_name (j, "files");
    json_builder_begin_array (j);
    g_autofree const char **n = g_variant_get_bytestring_array (names, NULL);
    for (int i = 0; n[i]; i++)
      if (n[i][0] && g_utf8_validate (n[i], -1, NULL)) json_builder_add_string_value (j, n[i]);
    json_builder_end_array (j);
  }
  ask (inv, j, o);
}

static void choose_app (GVariant *args, GDBusMethodInvocation *inv) {
  const char *app;
  g_autoptr (GVariant) choices = NULL, o = NULL;
  g_variant_get (args, "(&o&s&s@as@a{sv})", NULL, &app, NULL, &choices, &o);
  g_autoptr (JsonBuilder) j = begin ("app", app);
  json_builder_set_member_name (j, "apps");
  json_builder_add_value (j, json_gvariant_serialize (choices));
  pass (j, o, "last_choice", "s");
  pass (j, o, "content_type", "s");
  pass (j, o, "uri", "s");
  pass (j, o, "filename", "s");
  ask (inv, j, o);
}

static void access_dialog (GVariant *args, GDBusMethodInvocation *inv) {
  const char *app, *title, *subtitle, *body;
  g_autoptr (GVariant) o = NULL;
  g_variant_get (args, "(&o&s&s&s&s&s@a{sv})", NULL, &app, NULL, &title, &subtitle, &body, &o);
  g_autoptr (JsonBuilder) j = begin ("access", app);
  say (j, "title", title);
  say (j, "subtitle", subtitle);
  say (j, "body", body);
  pass (j, o, "deny_label", "s");
  pass (j, o, "grant_label", "s");
  pass (j, o, "choices", "a(ssa(ss)s)");
  ask (inv, j, o);
}

/* ------------------------------------------------------------------------------------------------------------------ the look */
static GVariant *settings;             /* a{sa{sv}} */

/* accent colour and animations come from the shell's settings, the rest is how PrivOS looks */
static GVariant *read_settings (void) {
  double r = 0.94, g = 0.94, b = 0.94;
  gboolean calm = FALSE;
  g_autofree char *path = g_build_filename (g_get_user_config_dir (), "privos", "settings.json", NULL);
  g_autoptr (JsonParser) p = json_parser_new ();
  if (json_parser_load_from_file (p, path, NULL) && json_parser_get_root (p) && JSON_NODE_HOLDS_OBJECT (json_parser_get_root (p))) {
    JsonObject *o = json_node_get_object (json_parser_get_root (p));
    JsonNode *a = json_object_get_member (o, "accent"), *m = json_object_get_member (o, "animations");
    unsigned int x;
    const char *c = a && json_node_get_value_type (a) == G_TYPE_STRING ? json_node_get_string (a) : "";
    if (c[0] == '#' && strlen (c) == 7 && sscanf (c + 1, "%6x", &x) == 1) { r = (x >> 16) / 255.0; g = (x >> 8 & 255) / 255.0; b = (x & 255) / 255.0; }
    calm = m && json_node_get_value_type (m) == G_TYPE_STRING && !strcmp (json_node_get_string (m), "off");
  }
  const char *cursor = g_getenv ("XCURSOR_THEME"), *size = g_getenv ("XCURSOR_SIZE");
  GVariantBuilder all, one;
  g_variant_builder_init (&all, G_VARIANT_TYPE ("a{sa{sv}}"));
  g_variant_builder_init (&one, G_VARIANT_TYPE_VARDICT);
  g_variant_builder_add (&one, "{sv}", "color-scheme", g_variant_new_uint32 (1));               /* dark */
  g_variant_builder_add (&one, "{sv}", "accent-color", g_variant_new ("(ddd)", r, g, b));
  g_variant_builder_add (&one, "{sv}", "contrast", g_variant_new_uint32 (0));
  g_variant_builder_add (&one, "{sv}", "reduced-motion", g_variant_new_uint32 (calm));
  g_variant_builder_add (&all, "{s@a{sv}}", "org.freedesktop.appearance", g_variant_builder_end (&one));
  g_variant_builder_init (&one, G_VARIANT_TYPE_VARDICT);
  g_variant_builder_add (&one, "{sv}", "color-scheme", g_variant_new_string ("prefer-dark"));
  g_variant_builder_add (&one, "{sv}", "gtk-theme", g_variant_new_string ("Adwaita-dark"));
  g_variant_builder_add (&one, "{sv}", "icon-theme", g_variant_new_string ("Adwaita"));
  g_variant_builder_add (&one, "{sv}", "cursor-theme", g_variant_new_string (cursor ? cursor : "default"));
  g_variant_builder_add (&one, "{sv}", "cursor-size", g_variant_new_int32 (size && atoi (size) > 0 ? atoi (size) : 24));
  g_variant_builder_add (&one, "{sv}", "enable-animations", g_variant_new_boolean (!calm));
  g_variant_builder_add (&all, "{s@a{sv}}", "org.gnome.desktop.interface", g_variant_builder_end (&one));
  return g_variant_ref_sink (g_variant_builder_end (&all));
}

/* "" or nothing: all of them; "org.freedesktop.*": those that begin like that */
static gboolean wanted (const char *const *names, const char *ns) {
  if (!names || !names[0]) return TRUE;
  for (int i = 0; names[i]; i++) {
    size_t n = strlen (names[i]);
    if (n == 0 || !strcmp (names[i], ns) || (g_str_has_suffix (names[i], ".*") && !strncmp (names[i], ns, n - 1))) return TRUE;
  }
  return FALSE;
}

static void settings_changed (GFileMonitor *m, GFile *f, GFile *other, GFileMonitorEvent event, gpointer data) {
  (void) m; (void) f; (void) other; (void) data;
  if (event == G_FILE_MONITOR_EVENT_CHANGED || event == G_FILE_MONITOR_EVENT_DELETED) return;       /* (a change is over with "changes done", or the file is replaced) */
  g_autoptr (GVariant) old = settings;
  settings = read_settings ();
  GVariantIter spaces;
  g_variant_iter_init (&spaces, settings);
  const char *ns, *key;
  GVariant *all, *v;
  while (g_variant_iter_next (&spaces, "{&s@a{sv}}", &ns, &all)) {
    g_autoptr (GVariant) before = g_variant_lookup_value (old, ns, G_VARIANT_TYPE_VARDICT);
    GVariantIter keys;
    g_variant_iter_init (&keys, all);
    while (g_variant_iter_next (&keys, "{&sv}", &key, &v)) {
      g_autoptr (GVariant) was = before ? g_variant_lookup_value (before, key, NULL) : NULL;
      if (!was || !g_variant_equal (was, v))
        g_dbus_connection_emit_signal (bus, NULL, PATH, IMPL "Settings", "SettingChanged", g_variant_new ("(ssv)", ns, key, v), NULL);
      g_variant_unref (v);
    }
    g_variant_unref (all);
  }
}

static void settings_call (const char *method, GVariant *args, GDBusMethodInvocation *inv) {
  if (!strcmp (method, "Read")) {
    const char *ns, *key;
    g_variant_get (args, "(&s&s)", &ns, &key);
    g_autoptr (GVariant) all = g_variant_lookup_value (settings, ns, G_VARIANT_TYPE_VARDICT);
    g_autoptr (GVariant) v = all ? g_variant_lookup_value (all, key, NULL) : NULL;
    if (v) g_dbus_method_invocation_return_value (inv, g_variant_new ("(v)", v));
    else g_dbus_method_invocation_return_dbus_error (inv, "org.freedesktop.portal.Error.NotFound", "There is no such setting");
    return;
  }
  g_autofree const char **names = NULL;
  g_variant_get (args, "(^a&s)", &names);
  GVariantBuilder b;
  g_variant_builder_init (&b, G_VARIANT_TYPE ("a{sa{sv}}"));
  GVariantIter i;
  g_variant_iter_init (&i, settings);
  const char *ns;
  GVariant *all;
  while (g_variant_iter_next (&i, "{&s@a{sv}}", &ns, &all)) {
    if (wanted (names, ns)) g_variant_builder_add (&b, "{s@a{sv}}", ns, all);
    g_variant_unref (all);
  }
  g_dbus_method_invocation_return_value (inv, g_variant_new ("(@a{sa{sv}})", g_variant_builder_end (&b)));
}

/* ------------------------------------------------------------------------------------------------------------------ notifications */
typedef struct { char *app, *id, *action; GVariant *target; guint32 number; } Shown;       /* action: of a click on the notification itself */
static GPtrArray *shown;

static void shown_free (gpointer p) {
  Shown *s = p;
  g_free (s->app); g_free (s->id); g_free (s->action);
  g_clear_pointer (&s->target, g_variant_unref);
  g_free (s);
}

static Shown *find_shown (const char *app, const char *id, guint32 number) {
  for (guint i = 0; i < shown->len; i++) {
    Shown *s = shown->pdata[i];
    if (number ? s->number == number : !strcmp (s->app, app) && !strcmp (s->id, id)) return s;
  }
  return NULL;
}

static GVariant *shell_call (const char *method, GVariant *args, const char *reply) {
  return g_dbus_connection_call_sync (bus, "org.freedesktop.Notifications", "/org/freedesktop/Notifications", "org.freedesktop.Notifications", method, args,
                                      G_VARIANT_TYPE (reply), G_DBUS_CALL_FLAGS_NONE, 3000, NULL, NULL);
}

/* a body with tags, as plain text: the cards of the shell show no markup */
static char *without_tags (const char *s) {
  static const char *const names[][2] = {{"&lt;", "<"}, {"&gt;", ">"}, {"&quot;", "\""}, {"&apos;", "'"}, {"&amp;", "&"}};
  GString *out = g_string_new (NULL);
  while (*s) {
    gsize i = 0;
    if (*s == '<') { const char *end = strchr (s, '>'); s = end ? end + 1 : s + strlen (s); continue; }
    while (i < G_N_ELEMENTS (names) && !g_str_has_prefix (s, names[i][0])) i++;
    if (i < G_N_ELEMENTS (names)) { g_string_append (out, names[i][1]); s += strlen (names[i][0]); }
    else g_string_append_c (out, *s++);
  }
  return g_string_free (out, FALSE);
}

static void add_notification (GVariant *args) {
  const char *app, *id, *title = "", *body = "", *tagged = NULL, *priority = "normal", *action = NULL, *icon = NULL;
  g_autoptr (GVariant) n = NULL, buttons = NULL, target = NULL;
  g_variant_get (args, "(&s&s@a{sv})", &app, &id, &n);
  g_variant_lookup (n, "title", "&s", &title);
  g_variant_lookup (n, "body", "&s", &body);
  g_variant_lookup (n, "markup-body", "&s", &tagged);
  g_variant_lookup (n, "priority", "&s", &priority);
  g_variant_lookup (n, "default-action", "&s", &action);
  target = g_variant_lookup_value (n, "default-action-target", NULL);
  g_autofree char *entry = g_strconcat (app, ".desktop", NULL), *name = NULL, *image = NULL;
  g_autoptr (GDesktopAppInfo) info = app[0] ? g_desktop_app_info_new (entry) : NULL;
  if (info) {
    name = g_strdup (g_app_info_get_name (G_APP_INFO (info)));
    icon = image = g_desktop_app_info_get_string (info, "Icon");
  }
  GVariantBuilder actions, hints;
  g_variant_builder_init (&actions, G_VARIANT_TYPE_STRING_ARRAY);
  if (action) { g_variant_builder_add (&actions, "s", "default"); g_variant_builder_add (&actions, "s", ""); }
  buttons = g_variant_lookup_value (n, "buttons", G_VARIANT_TYPE ("aa{sv}"));
  for (gsize i = 0; buttons && i < g_variant_n_children (buttons); i++) {
    g_autoptr (GVariant) one = g_variant_get_child_value (buttons, i);
    const char *label = NULL, *does = NULL;
    if (g_variant_lookup (one, "label", "&s", &label) && g_variant_lookup (one, "action", "&s", &does)) {
      g_autofree char *key = g_strconcat ("button ", does, NULL);
      g_variant_builder_add (&actions, "s", key);
      g_variant_builder_add (&actions, "s", label);
    }
  }
  g_variant_builder_init (&hints, G_VARIANT_TYPE_VARDICT);
  g_variant_builder_add (&hints, "{sv}", "urgency", g_variant_new_byte (!strcmp (priority, "urgent") ? 2 : !strcmp (priority, "low") ? 0 : 1));
  if (app[0]) g_variant_builder_add (&hints, "{sv}", "desktop-entry", g_variant_new_string (app));
  Shown *s = find_shown (app, id, 0);
  g_autofree char *plain = tagged && !body[0] ? without_tags (tagged) : g_strdup (body);
  g_autoptr (GVariant) r = shell_call ("Notify", g_variant_new ("(susssasa{sv}i)", name ? name : app, s ? s->number : 0, icon ? icon : "", title, plain, &actions, &hints, -1), "(u)");
  if (!r) return;
  if (!s) {
    s = g_new0 (Shown, 1);
    s->app = g_strdup (app);
    s->id = g_strdup (id);
    g_ptr_array_add (shown, s);
  }
  g_free (s->action);
  s->action = g_strdup (action);
  g_clear_pointer (&s->target, g_variant_unref);
  s->target = g_steal_pointer (&target);
  g_variant_get (r, "(u)", &s->number);
}

static void remove_notification (GVariant *args) {
  const char *app, *id;
  g_variant_get (args, "(&s&s)", &app, &id);
  Shown *s = find_shown (app, id, 0);
  if (!s) return;
  g_autoptr (GVariant) r = shell_call ("CloseNotification", g_variant_new ("(u)", s->number), "()");
  g_ptr_array_remove (shown, s);
}

static void from_shell (GDBusConnection *c, const char *sender, const char *path, const char *iface, const char *signal, GVariant *args, gpointer data) {
  (void) c; (void) sender; (void) path; (void) iface; (void) data;
  guint32 number;
  g_autoptr (GVariant) first = g_variant_get_child_value (args, 0);
  if (!g_variant_is_of_type (first, G_VARIANT_TYPE_UINT32) || !(number = g_variant_get_uint32 (first))) return;
  Shown *s = find_shown (NULL, NULL, number);
  if (!s) return;
  if (!strcmp (signal, "NotificationClosed")) { g_ptr_array_remove (shown, s); return; }
  if (!g_variant_is_of_type (args, G_VARIANT_TYPE ("(us)"))) return;
  const char *key;
  g_variant_get (args, "(u&s)", NULL, &key);
  gboolean click = !strcmp (key, "default");
  const char *action = click ? s->action : g_str_has_prefix (key, "button ") ? key + 7 : NULL;
  if (!action) return;
  GVariantBuilder p;
  g_variant_builder_init (&p, G_VARIANT_TYPE ("av"));
  if (click && s->target) g_variant_builder_add (&p, "v", s->target);
  g_dbus_connection_emit_signal (bus, NULL, PATH, IMPL "Notification", "ActionInvoked", g_variant_new ("(sssav)", s->app, s->id, action, &p), NULL);
}

/* ------------------------------------------------------------------------------------------------------------------ D-Bus */
static void call (GDBusConnection *c, const char *sender, const char *path, const char *iface, const char *method, GVariant *args, GDBusMethodInvocation *inv, gpointer data) {
  (void) c; (void) sender; (void) path; (void) data;
  iface += strlen (IMPL);
  if (!strcmp (iface, "Settings")) settings_call (method, args, inv);
  else if (!strcmp (method, "OpenFile")) files ("open", args, inv);
  else if (!strcmp (method, "SaveFile")) files ("save", args, inv);
  else if (!strcmp (method, "SaveFiles")) files ("files", args, inv);
  else if (!strcmp (method, "ChooseApplication")) choose_app (args, inv);
  else if (!strcmp (method, "AccessDialog")) access_dialog (args, inv);
  else {
    if (!strcmp (method, "AddNotification")) add_notification (args);
    else if (!strcmp (method, "RemoveNotification")) remove_notification (args);
    g_dbus_method_invocation_return_value (inv, NULL);                      /* (and UpdateChoices: the list in the window stays as it is) */
  }
}

static GVariant *get (GDBusConnection *c, const char *sender, const char *path, const char *iface, const char *name, GError **e, gpointer data) {
  (void) c; (void) sender; (void) path; (void) e; (void) data;
  if (!strcmp (name, "SupportedOptions")) return g_variant_new ("a{sv}", NULL);
  return g_variant_new_uint32 (!strcmp (iface, IMPL "Notification") ? 2 : 1);
}

static const GDBusInterfaceVTable table = { call, get, NULL, { 0 } };

static void on_bus (GDBusConnection *c, const char *name, gpointer data) {
  (void) name; (void) data;
  bus = c;
  for (int i = 0; node->interfaces[i]; i++)
    if (strcmp (node->interfaces[i]->name, IMPL "Request"))
      g_dbus_connection_register_object (c, PATH, node->interfaces[i], &table, NULL, NULL, NULL);
  for (int i = 0; i < 2; i++)
    g_dbus_connection_signal_subscribe (c, "org.freedesktop.Notifications", "org.freedesktop.Notifications", i ? "NotificationClosed" : "ActionInvoked",
                                        "/org/freedesktop/Notifications", NULL, G_DBUS_SIGNAL_FLAGS_NONE, from_shell, NULL, NULL);
}

static void on_lost (GDBusConnection *c, const char *name, gpointer data) {
  (void) c; (void) name; (void) data;
  g_main_loop_quit (loop);
}

int main (void) {
  loop = g_main_loop_new (NULL, FALSE);
  node = g_dbus_node_info_new_for_xml (XML, NULL);
  shown = g_ptr_array_new_with_free_func (shown_free);
  settings = read_settings ();
  g_autofree char *path = g_build_filename (g_get_user_config_dir (), "privos", "settings.json", NULL);
  g_autoptr (GFile) f = g_file_new_for_path (path);
  g_autoptr (GFileMonitor) m = g_file_monitor_file (f, G_FILE_MONITOR_WATCH_MOVES, NULL, NULL);
  if (m) g_signal_connect (m, "changed", G_CALLBACK (settings_changed), NULL);
  g_bus_own_name (G_BUS_TYPE_SESSION, NAME, G_BUS_NAME_OWNER_FLAGS_NONE, on_bus, NULL, on_lost, NULL, NULL);
  g_main_loop_run (loop);
  return 0;
}
