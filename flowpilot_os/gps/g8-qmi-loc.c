// g8-qmi-loc: minimal QMI LOC daemon for the LG G8 (SM8150) modem over QRTR.
//
// The stock tree's qcomgpsd is the Quectel AT-command flavour and cannot work
// here (no /dev/modem_at0), so locationd_llk never receives a GPS message.
// This daemon talks QMI LOC directly to the modem (QRTR node 0) and prints
// machine-readable fix lines that g8gpsd.py turns into `gpsLocation`.
//
// Runtime needs the QRTR-enabled libqmi 5.10.0, which is not the default on the
// current image (libqmi-glib.so.5 -> 5.11.0 was built with QRTR disabled). We
// put a copy of 5.10.0 in /data/g8-persistent/g8lib/libqmi-glib.so.5 and have
// the Python wrapper set LD_LIBRARY_PATH to that directory.
//
// Output (stdout, one line each):
//   READY
//   STATE engine=<int>
//   SV used=<n>
//   FIX lat=.. lon=.. alt=.. spd=.. hdg=.. hacc=.. vacc=.. sacc=.. bacc=.. sv=.. utc=..
//   SKIP lat=.. lon=.. have=0x..
//
// Debug goes to stderr with a [g8-qmi-loc] prefix.

#include <gio/gio.h>
#include <glib.h>
#include <glib-unix.h>
#include <libqmi-glib.h>
#include <math.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

// Declared by hand: the distro headers hide the QRTR device API.
typedef struct _QrtrBus  QrtrBus;
typedef struct _QrtrNode QrtrNode;
extern void       qrtr_bus_new (guint lookup_timeout_ms, GCancellable *cancellable,
                                GAsyncReadyCallback callback, gpointer user_data);
extern QrtrBus   *qrtr_bus_new_finish (GAsyncResult *res, GError **error);
extern QrtrNode  *qrtr_bus_get_node (QrtrBus *self, guint node_id);
extern void       qmi_device_new_from_node (QrtrNode *node, GCancellable *cancellable,
                                            GAsyncReadyCallback callback, gpointer user_data);
extern QmiDevice *qmi_device_new_from_node_finish (GAsyncResult *res, GError **error);

static GMainLoop    *loop = NULL;
static QmiDevice    *device = NULL;
static QmiClientLoc *loc = NULL;
static guint         node_id = 0;
static int           session_started = 0;
static guint         last_sv = 0;

static void logw (const char *what, const char *detail) {
  fprintf (stderr, "[g8-qmi-loc] %s: %s\n", what, detail ? detail : "unknown");
  fflush (stderr);
}

static void fail (const char *what, GError *e) {
  logw (what, e ? e->message : "unknown");
  if (e) g_error_free (e);
  if (loop) g_main_loop_quit (loop);
}

static void stop_engine (void) {
  if (loc == NULL || !session_started) return;
  session_started = 0;
  QmiMessageLocStopInput *in = qmi_message_loc_stop_input_new ();
  qmi_message_loc_stop_input_set_session_id (in, 1, NULL);
  qmi_client_loc_stop (loc, in, 5, NULL, NULL, NULL);
  qmi_message_loc_stop_input_unref (in);
  fprintf (stderr, "[g8-qmi-loc] engine stop requested\n");
}

static void on_position (QmiIndicationLocPositionReportOutput *o) {
  gdouble lat = 0, lon = 0;
  gfloat alt = 0, hs = 0, vs = 0, hdg = 0, hacc = 0, vacc = 0, sacc = 0, bacc = 0;
  guint64 utc = 0;
  guint sv = 0;

  gboolean have_lat = qmi_indication_loc_position_report_output_get_latitude (o, &lat, NULL);
  gboolean have_lon = qmi_indication_loc_position_report_output_get_longitude (o, &lon, NULL);
  gboolean have_alt = qmi_indication_loc_position_report_output_get_altitude_from_ellipsoid (o, &alt, NULL);
  gboolean have_hs  = qmi_indication_loc_position_report_output_get_horizontal_speed (o, &hs, NULL);
  gboolean have_vs  = qmi_indication_loc_position_report_output_get_vertical_speed (o, &vs, NULL);
  gboolean have_hdg = qmi_indication_loc_position_report_output_get_heading (o, &hdg, NULL);
  gboolean have_hacc = qmi_indication_loc_position_report_output_get_horizontal_uncertainty_circular (o, &hacc, NULL);
  gboolean have_vacc = qmi_indication_loc_position_report_output_get_vertical_uncertainty (o, &vacc, NULL);
  gboolean have_sacc = qmi_indication_loc_position_report_output_get_speed_uncertainty (o, &sacc, NULL);
  gboolean have_bacc = qmi_indication_loc_position_report_output_get_heading_uncertainty (o, &bacc, NULL);
  gboolean have_utc = qmi_indication_loc_position_report_output_get_utc_timestamp (o, &utc, NULL);

  guint have = (have_lat << 0) | (have_lon << 1) | (have_alt << 2) | (have_hs << 3) |
               (have_vs << 4) | (have_hdg << 5) | (have_hacc << 6) | (have_vacc << 7) |
               (have_sacc << 8) | (have_bacc << 9) | (have_utc << 10);

  GArray *used = NULL;
  if (qmi_indication_loc_position_report_output_get_satellites_used (o, &used, NULL) && used)
    sv = used->len;
  if (sv == 0)
    sv = last_sv;

  // Intermediate reports carry a position but no altitude/uncertainty. Do not
  // hand those to locationd: they look like a valid fix at altitude 0.
  if (!have_lat || !have_lon || !have_alt || !have_hacc || !have_vacc || !(hacc > 0) || !(vacc > 0)) {
    if (have_lat && have_lon) {
      printf ("SKIP lat=%.8f lon=%.8f have=0x%03x\n", lat, lon, have);
      fflush (stdout);
    }
    return;
  }

  double spd = (have_hs || have_vs) ? sqrt ((double) hs * hs + (double) vs * vs) : 0.0;
  if (!have_hdg) hdg = 0.0f;

  // locationd_llk rejects non-positive uncertainties; derive sensible ones
  // when the modem omits the field.
  if (!have_sacc || !(sacc > 0)) sacc = (gfloat) (0.5 + 0.2 * spd);
  if (!have_bacc || !(bacc > 0)) bacc = 180.0f;

  printf ("FIX lat=%.8f lon=%.8f alt=%.2f hs=%.3f vs=%.3f hdg=%.1f "
          "hacc=%.2f vacc=%.2f sacc=%.2f bacc=%.1f sv=%u utc=%llu\n",
          lat, lon, alt, (double) (have_hs ? hs : 0.0f), (double) (have_vs ? vs : 0.0f),
          hdg, hacc, vacc, sacc, bacc, sv,
          (unsigned long long) utc);
  fflush (stdout);
}

static void on_indication (QmiClient *client, QmiMessage *msg, gpointer u) {
  (void) client; (void) u;
  if (qmi_message_get_service (msg) != QMI_SERVICE_LOC) return;
  guint16 mid = qmi_message_get_message_id (msg);

  if (mid == 0x0024) {                         // LOC position report
    QmiIndicationLocPositionReportOutput *o =
        qmi_indication_loc_position_report_indication_parse (msg, NULL);
    if (o) {
      on_position (o);
      qmi_indication_loc_position_report_output_unref (o);
    }
  } else if (mid == 0x0025) {                  // GNSS SV info
    QmiIndicationLocGnssSvInfoOutput *o =
        qmi_indication_loc_gnss_sv_info_indication_parse (msg, NULL);
    if (o) {
      GArray *arr = NULL;
      if (qmi_indication_loc_gnss_sv_info_output_get_list (o, &arr, NULL) && arr) {
        last_sv = arr->len;
        printf ("SV used=%u\n", last_sv);
        fflush (stdout);
      }
      qmi_indication_loc_gnss_sv_info_output_unref (o);
    }
  } else if (mid == 0x002b) {                  // engine state
    QmiIndicationLocEngineStateOutput *o =
        qmi_indication_loc_engine_state_indication_parse (msg, NULL);
    if (o) {
      QmiLocEngineState st = 0;
      if (qmi_indication_loc_engine_state_output_get_engine_state (o, &st, NULL)) {
        printf ("STATE engine=%d\n", (int) st);
        fflush (stdout);
      }
      qmi_indication_loc_engine_state_output_unref (o);
    }
  }
}

static void on_started (GObject *src, GAsyncResult *res, gpointer u) {
  (void) u;
  GError *e = NULL;
  QmiMessageLocStartOutput *out = qmi_client_loc_start_finish (QMI_CLIENT_LOC (src), res, &e);
  if (!out) { fail ("loc-start", e); return; }
  GError *re = NULL;
  gboolean ok = qmi_message_loc_start_output_get_result (out, &re);
  qmi_message_loc_start_output_unref (out);
  if (!ok) { fail ("loc-start result", re); return; }
  session_started = 1;
  printf ("READY\n");
  fflush (stdout);
}

static void on_stop_pre (GObject *src, GAsyncResult *res, gpointer u) {
  (void) u;
  GError *e = NULL;
  QmiMessageLocStopOutput *out = qmi_client_loc_stop_finish (QMI_CLIENT_LOC (src), res, &e);
  if (out) qmi_message_loc_stop_output_unref (out);
  if (e) g_error_free (e);

  QmiMessageLocStartInput *in = qmi_message_loc_start_input_new ();
  qmi_message_loc_start_input_set_session_id (in, 1, NULL);
  qmi_message_loc_start_input_set_intermediate_report_state (
      in, QMI_LOC_INTERMEDIATE_REPORT_STATE_ENABLE, NULL);
  qmi_message_loc_start_input_set_fix_recurrence_type (
      in, QMI_LOC_FIX_RECURRENCE_TYPE_REQUEST_PERIODIC_FIXES, NULL);
  qmi_message_loc_start_input_set_minimum_interval_between_position_reports (in, 1000, NULL);
  qmi_client_loc_start (QMI_CLIENT_LOC (src), in, 30, NULL, on_started, NULL);
  qmi_message_loc_start_input_unref (in);
}

static void on_opmode (GObject *src, GAsyncResult *res, gpointer u) {
  (void) u;
  GError *e = NULL;
  QmiMessageLocSetOperationModeOutput *out =
      qmi_client_loc_set_operation_mode_finish (QMI_CLIENT_LOC (src), res, &e);
  if (out) qmi_message_loc_set_operation_mode_output_unref (out);
  if (e) g_error_free (e);

  // Clear any session left behind by a previous run before starting ours.
  QmiMessageLocStopInput *in = qmi_message_loc_stop_input_new ();
  qmi_message_loc_stop_input_set_session_id (in, 1, NULL);
  qmi_client_loc_stop (QMI_CLIENT_LOC (src), in, 10, NULL, on_stop_pre, NULL);
  qmi_message_loc_stop_input_unref (in);
}

static void on_events_reg (GObject *src, GAsyncResult *res, gpointer u) {
  (void) u;
  GError *e = NULL;
  QmiMessageLocRegisterEventsOutput *out =
      qmi_client_loc_register_events_finish (QMI_CLIENT_LOC (src), res, &e);
  if (out) qmi_message_loc_register_events_output_unref (out);
  if (e) g_error_free (e);

  QmiMessageLocSetOperationModeInput *in = qmi_message_loc_set_operation_mode_input_new ();
  qmi_message_loc_set_operation_mode_input_set_operation_mode (
      in, QMI_LOC_OPERATION_MODE_STANDALONE, NULL);
  qmi_client_loc_set_operation_mode (QMI_CLIENT_LOC (src), in, 30, NULL, on_opmode, NULL);
  qmi_message_loc_set_operation_mode_input_unref (in);
}

static void on_client (GObject *src, GAsyncResult *res, gpointer u) {
  (void) u;
  GError *e = NULL;
  QmiClient *c = qmi_device_allocate_client_finish (QMI_DEVICE (src), res, &e);
  if (!c) { fail ("allocate-client", e); return; }
  loc = QMI_CLIENT_LOC (c);
  fprintf (stderr, "[g8-qmi-loc] LOC client allocated (cid=%u)\n",
           qmi_client_get_cid (QMI_CLIENT (loc)));

  QmiMessageLocRegisterEventsInput *in = qmi_message_loc_register_events_input_new ();
  QmiLocEventRegistrationFlag mask =
      QMI_LOC_EVENT_REGISTRATION_FLAG_POSITION_REPORT |
      QMI_LOC_EVENT_REGISTRATION_FLAG_GNSS_SATELLITE_INFO |
      QMI_LOC_EVENT_REGISTRATION_FLAG_ENGINE_STATE;
  qmi_message_loc_register_events_input_set_event_registration_mask (in, mask, NULL);
  qmi_client_loc_register_events (loc, in, 30, NULL, on_events_reg, NULL);
  qmi_message_loc_register_events_input_unref (in);
}

static void on_open (GObject *src, GAsyncResult *res, gpointer u) {
  (void) u;
  GError *e = NULL;
  if (!qmi_device_open_finish (QMI_DEVICE (src), res, &e)) { fail ("device-open", e); return; }
  fprintf (stderr, "[g8-qmi-loc] QMI device open (QRTR node %u)\n", node_id);
  qmi_device_allocate_client (QMI_DEVICE (src), QMI_SERVICE_LOC, QMI_CID_NONE,
                              30, NULL, on_client, NULL);
}

static void on_device (GObject *src, GAsyncResult *res, gpointer u) {
  (void) src; (void) u;
  GError *e = NULL;
  device = qmi_device_new_from_node_finish (res, &e);
  if (!device) { fail ("device-new-from-node", e); return; }
  g_signal_connect (device, "indication", G_CALLBACK (on_indication), NULL);
  qmi_device_open (device, QMI_DEVICE_OPEN_FLAGS_NONE, 30, NULL, on_open, NULL);
}

static void on_bus (GObject *src, GAsyncResult *res, gpointer u) {
  (void) src; (void) u;
  GError *e = NULL;
  QrtrBus *bus = qrtr_bus_new_finish (res, &e);
  if (!bus) { fail ("qrtr-bus-new", e); return; }
  QrtrNode *node = qrtr_bus_get_node (bus, node_id);
  if (!node) {
    logw ("qrtr-node", "requested node not present");
    g_main_loop_quit (loop);
    return;
  }
  qmi_device_new_from_node (node, NULL, on_device, NULL);
}

static gboolean on_signal (gpointer u) {
  (void) u;
  stop_engine ();
  g_main_loop_quit (loop);
  return G_SOURCE_REMOVE;
}

int main (int argc, char **argv) {
  if (argc > 1) node_id = (guint) atoi (argv[1]);
  loop = g_main_loop_new (NULL, FALSE);
  g_unix_signal_add (SIGTERM, on_signal, NULL);
  g_unix_signal_add (SIGINT, on_signal, NULL);
  qrtr_bus_new (3000, NULL, on_bus, NULL);
  g_main_loop_run (loop);
  if (device) g_object_unref (device);
  return 0;
}
