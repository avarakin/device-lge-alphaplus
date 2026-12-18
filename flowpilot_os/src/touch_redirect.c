/*
 * libg8_touch_redirect.so — OS-side G8 adaptation (LG G8 ThinQ / Ubuntu Touch).
 *
 * raylib's comma backend (_raylib_comma.abi3.so) hardcodes /dev/input/event2
 * as its touch device (correct on the AGNOS kernel, where the touchscreen
 * enumerates as event2). On the Ubuntu Touch kernel the enumeration differs:
 * event2 is the fingerprint sensor, and the touchscreen is "touch_dev"
 * (event4 on current boots). The UI therefore opens the fingerprint node and
 * never receives touch events — the first-run confirmation dialog cannot be
 * accepted.
 *
 * This shim interposes open/open64/openat/fopen/fopen64 and rewrites
 * /dev/input/event2 to the device actually named *touch* — resolved once by
 * parsing /proc/bus/input/devices, with a fallback to any INPUT_PROP_DIRECT
 * (PROP bit 0x2) device that has an event handler. If nothing resolves, the
 * original path is passed through untouched (so a kernel that really has the
 * touchscreen on event2 keeps working).
 *
 * Build (aarch64, in the build chroot):
 *   clang -shared -fPIC -O2 -o libg8_touch_redirect.so touch_redirect.c
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define TARGET_PATH "/dev/input/event2"
#define DTREE_PATH  "/proc/bus/input/devices"

static char g_touch_path[64];
static int g_resolved;

/* pull the first "eventN" token out of an "H: Handlers=..." line */
static int handlers_event(const char *line)
{
  const char *p;
  int n = 0;
  int digits = 0;

  p = strstr(line, "event");
  if (!p)
    return -1;
  p += 5;
  while (*p >= '0' && *p <= '9') {
    n = n * 10 + (*p - '0');
    p++;
    digits++;
    if (digits > 6)
      return -1;
  }
  return digits ? n : -1;
}

static void consider_block(char *name, char *handlers, int prop, int *best_name,
                           int *best_prop)
{
  int ev;

  if (!name[0])
    return;
  ev = handlers_event(handlers);
  if (ev < 0)
    return;
  /* prefer a device whose name contains "touch" ... */
  if (strstr(name, "touch") || strstr(name, "Touch")) {
    if (*best_name < 0)
      *best_name = ev;
    return;
  }
  /* ... otherwise remember the first direct (PROP=2) one as fallback */
  if ((prop & 0x2) && *best_prop < 0)
    *best_prop = ev;
}

static void resolve_touch_device(void)
{
  FILE *f;
  char line[512];
  char name[128], handlers[256];
  int prop, best_name = -1, best_prop = -1;

  name[0] = handlers[0] = '\0';
  prop = 0;

  f = fopen(DTREE_PATH, "re");
  if (!f)
    return;

  while (fgets(line, sizeof(line), f)) {
    if (line[0] == 'N' && line[1] == ':') {
      char *q = strstr(line, "\"");
      if (q) {
        q++;
        strncpy(name, q, sizeof(name) - 1);
        name[sizeof(name) - 1] = '\0';
        char *e = strchr(name, '"');
        if (e)
          *e = '\0';
      }
    } else if (line[0] == 'H' && line[1] == ':') {
      char *q = strstr(line, "=");
      strncpy(handlers, q ? q + 1 : line, sizeof(handlers) - 1);
      handlers[sizeof(handlers) - 1] = '\0';
    } else if (strncmp(line, "B: PROP=", 8) == 0) {
      prop = (int)strtol(line + 8, NULL, 16);
    } else if (line[0] == 'I' || line[0] == '\n') {
      /* new device block (or blank separator): evaluate the finished one */
      consider_block(name, handlers, prop, &best_name, &best_prop);
      name[0] = handlers[0] = '\0';
      prop = 0;
    }
  }
  consider_block(name, handlers, prop, &best_name, &best_prop);
  fclose(f);

  if (best_name < 0)
    best_name = best_prop;
  if (best_name >= 0)
    snprintf(g_touch_path, sizeof(g_touch_path), "/dev/input/event%d", best_name);
}

static const char *redirect(const char *path)
{
  if (!path || strcmp(path, TARGET_PATH) != 0)
    return path;
  if (!g_resolved) {
    g_resolved = 1;
    resolve_touch_device();
  }
  return g_touch_path[0] ? g_touch_path : path;
}

static int (*real_open)(const char *, int, ...);
static int (*real_open64)(const char *, int, ...);
static int (*real_openat)(int, const char *, int, ...);
static FILE *(*real_fopen)(const char *, const char *);
static FILE *(*real_fopen64)(const char *, const char *);

static void init_reals(void)
{
  if (!real_open)
    real_open = dlsym(RTLD_NEXT, "open");
  if (!real_open64)
    real_open64 = dlsym(RTLD_NEXT, "open64");
  if (!real_openat)
    real_openat = dlsym(RTLD_NEXT, "openat");
  if (!real_fopen)
    real_fopen = dlsym(RTLD_NEXT, "fopen");
  if (!real_fopen64)
    real_fopen64 = dlsym(RTLD_NEXT, "fopen64");
}

int open(const char *path, int flags, ...)
{
  mode_t mode = 0;

  init_reals();
  if ((flags & (O_CREAT | O_TMPFILE)) && !real_open)
    return -1;
  if (flags & (O_CREAT | O_TMPFILE)) {
    va_list ap;
    va_start(ap, flags);
    mode = (mode_t)va_arg(ap, int);
    va_end(ap);
    return real_open(redirect(path), flags, mode);
  }
  return real_open(redirect(path), flags);
}

int open64(const char *path, int flags, ...)
{
  mode_t mode = 0;

  init_reals();
  if (!real_open64)
    return open(path, flags);
  if (flags & (O_CREAT | O_TMPFILE)) {
    va_list ap;
    va_start(ap, flags);
    mode = (mode_t)va_arg(ap, int);
    va_end(ap);
    return real_open64(redirect(path), flags, mode);
  }
  return real_open64(redirect(path), flags);
}

int openat(int dirfd, const char *path, int flags, ...)
{
  mode_t mode = 0;

  init_reals();
  if (!real_openat)
    return open(path, flags);
  if (flags & (O_CREAT | O_TMPFILE)) {
    va_list ap;
    va_start(ap, flags);
    mode = (mode_t)va_arg(ap, int);
    va_end(ap);
    return real_openat(dirfd, redirect(path), flags, mode);
  }
  return real_openat(dirfd, redirect(path), flags);
}

FILE *fopen(const char *path, const char *mode)
{
  init_reals();
  return real_fopen(redirect(path), mode);
}

FILE *fopen64(const char *path, const char *mode)
{
  init_reals();
  if (!real_fopen64)
    return real_fopen(redirect(path), mode);
  return real_fopen64(redirect(path), mode);
}
