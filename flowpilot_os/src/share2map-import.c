/*
 * libg8_ion_share2map.so — OS-side G8 adaptation (LG G8 ThinQ / Ubuntu Touch).
 *
 * The G8 kernel's ION is the modern fd-based ABI (ION_IOC_ALLOC returns a
 * dma-buf fd directly; no SHARE/MAP/FREE/CUSTOM ioctls). libg8_ion_compat.so
 * (LD_PRELOAD) emulates the classic handle-based API on top of it: it
 * intercepts ION_IOC_ALLOC (0x4900), ION_IOC_FREE (0x4901) and ION_IOC_MAP
 * (0x4902), keeping a synthetic-handle -> fd table.
 *
 * Two classic ioctls used by raylib's comma KMS backend are NOT covered by
 * that shim and reach the kernel, failing with ENOTTY:
 *
 *  1. ION_IOC_SHARE (0x4904): export an allocation handle as a dma-buf fd.
 *     Identical semantics to MAP in the emulated model (handle -> dup'ed fd),
 *     so this shim rewrites SHARE -> MAP before the compat shim sees it.
 *
 *  2. ION_IOC_CUSTOM (0x4906) carrying ION_IOC_{INV,CLEAN}_CACHES subcommands
 *     (classic cache maintenance, ~60x/s from the software renderer). The
 *     modern-kernel equivalent is DMA_BUF_IOCTL_SYNC on the buffer's dma-buf
 *     fd (same translation the sunnypilot-G8 fork uses for its ABI-v2 path).
 *     The fd is taken from ion_flush_data.fd when set, otherwise resolved
 *     from a passive handle->fd table observed on MAP/SHARE completions.
 *
 * LD_PRELOAD order: this library must come BEFORE libg8_ion_compat.so.
 *
 * Build (aarch64, in the build chroot):
 *   clang -shared -fPIC -O2 -o libg8_ion_share2map.so share2map.c
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <unistd.h>

/* ---- classic ION uapi structs (AGNOS kernel headers) ---- */
struct ion_fd_data_c { int handle; int fd; };
struct ion_custom_data_c { unsigned int cmd; unsigned long arg; };
struct ion_flush_data_c { int handle; int fd; void *vaddr; unsigned int offset; unsigned int length; };

/* ---- dma-buf sync uapi (kept for reference; the 4.14 G8 kernel's dma-buf
 * does NOT implement DMA_BUF_IOCTL_SYNC -> ENOTTY, so cache flushing is done
 * in userspace via msync() on ion_flush_data.vaddr instead) ---- */
struct dma_buf_sync_c { uint64_t flags; };
#define DMA_BUF_SYNC_READ  (1u << 0)
#define DMA_BUF_SYNC_WRITE (2u << 0)
#define DMA_BUF_SYNC_RW    (DMA_BUF_SYNC_READ | DMA_BUF_SYNC_WRITE)
#define DMA_BUF_SYNC_START (0u << 2)
#define DMA_BUF_SYNC_END   (1u << 2)
#define G8_DMA_BUF_IOCTL_SYNC _IOWR('d', 0, struct dma_buf_sync_c)

/* low-16-bit ioctl identifiers (magic+nr; struct size differs across ABIs) */
#define LOW16_SHARE   0x4904 /* _IOC(R|W, 'I', 4, 8) */
#define LOW16_MAP     0x4902 /* _IOC(R|W, 'I', 2, 8) */
#define LOW16_IMPORT  0x4905 /* _IOC(R|W, 'I', 5, 8) */
#define LOW16_CUSTOM  0x4906 /* _IOC(R|W, 'I', 6, 16) */
/* msm cache-flush subcommand values carried in ion_custom_data.cmd */
#define LOW16_CLEAN_CACHES     0x4D00 /* _IOWR('M', 0, ion_flush_data) */
#define LOW16_INV_CACHES       0x4D01 /* _IOWR('M', 1, ion_flush_data) */
#define LOW16_CLEAN_INV_CACHES 0x4D02 /* _IOWR('M', 2, ion_flush_data) */

#define G8_HANDLE_TABLE_SIZE 64
static struct { int handle; int fd; } g_htab[G8_HANDLE_TABLE_SIZE];
static int g_debug_logged = 0;

__attribute__((constructor))
static void htab_init(void) {
  for (int i = 0; i < G8_HANDLE_TABLE_SIZE; i++) {
    g_htab[i].handle = -1;
    g_htab[i].fd = -1;
  }
}

typedef int (*ioctl_fn_t)(int, unsigned long, ...);

static ioctl_fn_t next_ioctl(void) {
  static ioctl_fn_t fn = NULL;
  if (fn == NULL) fn = (ioctl_fn_t)dlsym(RTLD_NEXT, "ioctl");
  return fn;
}

/* Passive handle->fd observation (benign races: worst case a missed entry). */
static void htab_record(int handle, int fd) {
  if (handle < 0 || fd < 0) return;
  for (int i = 0; i < G8_HANDLE_TABLE_SIZE; i++) {
    if (__atomic_load_n(&g_htab[i].handle, __ATOMIC_RELAXED) == handle) {
      __atomic_store_n(&g_htab[i].fd, fd, __ATOMIC_RELAXED);
      return;
    }
    if (__atomic_load_n(&g_htab[i].handle, __ATOMIC_RELAXED) == -1) {
      __atomic_store_n(&g_htab[i].handle, handle, __ATOMIC_RELAXED);
      __atomic_store_n(&g_htab[i].fd, fd, __ATOMIC_RELAXED);
      return;
    }
  }
  __atomic_store_n(&g_htab[0].handle, handle, __ATOMIC_RELAXED);
  __atomic_store_n(&g_htab[0].fd, fd, __ATOMIC_RELAXED);
}

static int htab_lookup(int handle) {
  for (int i = 0; i < G8_HANDLE_TABLE_SIZE; i++) {
    if (__atomic_load_n(&g_htab[i].handle, __ATOMIC_RELAXED) == handle) {
      return __atomic_load_n(&g_htab[i].fd, __ATOMIC_RELAXED);
    }
  }
  return -1;
}

int ioctl(int fd, unsigned long request, ...) {
  va_list ap;
  void *arg;
  ioctl_fn_t next;
  unsigned long low16;

  va_start(ap, request);
  arg = va_arg(ap, void *);
  va_end(ap);

  /* aarch64 register-faithful passthrough: x2 (the ioctl arg) is read and
   * handed back unchanged, so pointer and value-style ioctls both survive. */
  next = next_ioctl();
  low16 = request & 0xFFFFUL;

  /* 1) ION_IOC_SHARE -> ION_IOC_MAP (compat shim services MAP). */
  if (low16 == LOW16_SHARE) {
    request = (request & 0xFFFF0000UL) | LOW16_MAP;
    if (g_debug_logged < 10) {
      fprintf(stderr, "G8_SHARE2MAP: ioctl(%d, ION_IOC_SHARE -> ION_IOC_MAP)\n", fd);
      g_debug_logged++;
    }
    low16 = LOW16_MAP;
  }

  /* 1b) ION_IOC_IMPORT: the modern fd-based kernel has no classic import.
   * visionipc clients (camerad/modeld/UI VisionBuf::import) receive the
   * buffer's dma-buf fd over the ring and only need a vestigial handle from
   * this ioctl — the mapping that follows mmaps the fd directly. Synthesize
   * handle = fd and succeed without touching the kernel. */
  if (low16 == LOW16_IMPORT && arg != NULL) {
    struct ion_fd_data_c *f = (struct ion_fd_data_c *)arg;
    f->handle = f->fd;
    if (g_debug_logged < 40) {
      fprintf(stderr, "G8_SHARE2MAP: ioctl(ION_IOC_IMPORT fd=%d -> synthetic handle)\n", f->fd);
      g_debug_logged++;
    }
    return 0;
  }

  /* 2) ION_IOC_CUSTOM(cache flushes): the 4.14 G8 kernel has no
   * DMA_BUF_IOCTL_SYNC, so flush the CPU caches in userspace via msync()
   * over the flush region (all observed traffic is CLEAN_CACHES: the
   * software renderer writes frames on the CPU before scanout). */
  if (low16 == LOW16_CUSTOM && arg != NULL) {
    struct ion_custom_data_c *cd = (struct ion_custom_data_c *)arg;
    struct ion_flush_data_c *fl = (struct ion_flush_data_c *)(uintptr_t)cd->arg;
    if (fl != NULL) {
      unsigned int sub = cd->cmd & 0xFFFF;
      int is_inv = (sub == LOW16_INV_CACHES);
      if (fl->vaddr != NULL && fl->length > 0 && !is_inv) {
        int mrc = msync((char *)fl->vaddr + fl->offset, fl->length, MS_SYNC);
        if (g_debug_logged < 20) {
          fprintf(stderr, "G8_SHARE2MAP: CUSTOM cmd=0x%08x handle=%d msync(%p,%u)=%d errno=%d\n",
                  cd->cmd, fl->handle, fl->vaddr, fl->length, mrc, errno);
          g_debug_logged++;
        }
      }
      return 0; /* cache maintenance handled (best-effort); never pass ENOTTY through */
    }
  }

  /* 2b) Force ION allocations uncached: msync cannot flush the ION mapping,
   * so a cached scanout target would leave CPU draws invisible to the V4L2
   * rotator's DMA reads (black panel). Uncached memory is DMA-coherent. */
  if ((request & 0xFFFFUL) == 0x4900 && arg != NULL) {
    /* classic ion_allocation_data: len(8) align(8) heap_id_mask(4) flags(4) handle(4) */
    unsigned int *flags = (unsigned int *)((char *)arg + 20);
    if ((*flags & 1u) != 0 && g_debug_logged < 30) {
      fprintf(stderr, "G8_SHARE2MAP: ALLOC flags 0x%x -> uncached\n", *flags);
      g_debug_logged++;
    }
    *flags &= ~1u;
  }

  int ret = next(fd, request, arg);

  /* 3) Observe handle->fd pairs filled by the compat shim (MAP/SHARE). */
  if ((low16 == LOW16_MAP) && arg != NULL) {
    struct ion_fd_data_c *f = (struct ion_fd_data_c *)arg;
    htab_record(f->handle, f->fd);
  }

  return ret;
}
