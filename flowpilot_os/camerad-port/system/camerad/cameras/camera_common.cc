#include "system/camerad/cameras/camera_common.h"

#include <algorithm>
#include <cassert>
#include <cstdlib>
#include <cstring>
#include <fcntl.h>
#include <string>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <unistd.h>

#include <linux/ion.h>
#include <linux/msm_ion.h>

#include "common/swaglog.h"
#include "system/camerad/cameras/spectra.h"


// G8 DMA staging: the ISP DMAs its NV12 output into these buffers, and this
// kernel offers no dma-buf cache maintenance (no DMA_BUF_IOCTL_SYNC, no
// dma-buf ->msync), so the CPU must read them back without caches. Each
// completed frame is then copied into the cached VisionIPC buffer in
// sendFrameToVipc(), so consumers (UI, modeld) read cached memory.
// VisionBuf::allocate() always requests ION_FLAG_CACHED, so these are
// allocated directly with flags=0.
static void g8_alloc_uncached_dma_buf(VisionBuf *buf, size_t len) {
  static int ion_fd = -1;
  if (ion_fd < 0) {
    ion_fd = open("/dev/ion", O_RDWR | O_CLOEXEC);
    assert(ion_fd >= 0);
  }

  struct ion_allocation_data alloc = {0};
  alloc.len = len;
  alloc.align = 4096;
  alloc.heap_id_mask = 1 << ION_IOMMU_HEAP_ID;
  alloc.flags = 0;  // uncached: ISP DMA target that the CPU reads back
  assert(ioctl(ion_fd, ION_IOC_ALLOC, &alloc) == 0);

  struct ion_fd_data share = {0};
  share.handle = alloc.handle;
  assert(ioctl(ion_fd, ION_IOC_SHARE, &share) == 0);

  void *addr = mmap(nullptr, len, PROT_READ | PROT_WRITE, MAP_SHARED, share.fd, 0);
  assert(addr != MAP_FAILED);

  buf->addr = addr;
  buf->len = len;
  buf->mmap_len = len;
  buf->fd = share.fd;
  buf->handle = alloc.handle;
}

void CameraBuf::init(SpectraCamera *cam, VisionIpcServer * v, int frame_cnt, VisionStreamType type) {
  vipc_server = v;
  stream_type = type;
  frame_buf_count = frame_cnt;

  const SensorInfo *sensor = cam->sensor.get();

  // RAW frames from ISP
  if (cam->cc.output_type != ISP_IFE_PROCESSED) {
    camera_bufs_raw = std::make_unique<VisionBuf[]>(frame_buf_count);

    const int raw_frame_size = (sensor->frame_height + sensor->extra_height) * sensor->frame_stride;
    for (int i = 0; i < frame_buf_count; i++) {
      camera_bufs_raw[i].allocate(raw_frame_size);
    }
    LOGD("allocated %d buffers", frame_buf_count);
  }

  vipc_server->create_buffers_with_sizes(stream_type, VIPC_BUFFER_COUNT, out_img_width, out_img_height, cam->yuv_size, cam->stride, cam->uv_offset);
  LOGD("created %d YUV vipc buffers with size %dx%d", VIPC_BUFFER_COUNT, cam->stride, cam->y_height);

  // G8 DMA staging: allocate uncached buffers for the ISP to DMA its NV12
  // output into. sendFrameToVipc() copies each completed frame into the
  // cached VisionIPC buffer so every consumer reads cached memory.
  const bool g8_dma_stage =
      cam->cc.output_type != ISP_RAW_OUTPUT &&
      (getenv("G8_DMA_STAGE") == nullptr || getenv("G8_DMA_STAGE")[0] != '0');
  if (g8_dma_stage) {
    camera_bufs_dma = std::make_unique<VisionBuf[]>(frame_buf_count);
    for (int i = 0; i < frame_buf_count; i++) {
      g8_alloc_uncached_dma_buf(&camera_bufs_dma[i], cam->yuv_size);
    }
    dma_stage_enabled = true;
    LOGD("allocated %d uncached DMA staging buffers of %u bytes", frame_buf_count, cam->yuv_size);
  }
}

CameraBuf::~CameraBuf() {
  if (camera_bufs_raw != nullptr) {
    for (int i = 0; i < frame_buf_count; i++) {
      camera_bufs_raw[i].free();
    }
  }
  if (camera_bufs_dma != nullptr) {
    for (int i = 0; i < frame_buf_count; i++) {
      camera_bufs_dma[i].free();
    }
  }
}

void CameraBuf::sendFrameToVipc() {
  assert(cur_buf_idx >=0 && cur_buf_idx < frame_buf_count);

  if (camera_bufs_raw) {
    cur_camera_buf = &camera_bufs_raw[cur_buf_idx];
  }

  cur_yuv_buf = vipc_server->get_buffer(stream_type, cur_buf_idx);

  // G8 DMA staging: copy the frame the ISP DMA'd into the uncached staging
  // buffer into the cached VisionIPC buffer, so VisionIPC consumers (UI,
  // modeld) read cached memory instead of the slow uncached dma-buf.
  if (dma_stage_enabled) {
    const VisionBuf &dma_src = camera_bufs_dma[cur_buf_idx];
    const size_t copy_len = std::min(dma_src.len, cur_yuv_buf->len);
    memcpy(cur_yuv_buf->addr, dma_src.addr, copy_len);
  }

  VisionIpcBufExtra extra = {
    cur_frame_data.frame_id,
    cur_frame_data.timestamp_sof,
    cur_frame_data.timestamp_eof,
  };
  cur_yuv_buf->set_frame_id(cur_frame_data.frame_id);
  vipc_server->send(cur_yuv_buf, &extra);
}

// common functions

kj::Array<uint8_t> get_raw_frame_image(const CameraBuf *b) {
  const uint8_t *dat = (const uint8_t *)b->cur_camera_buf->addr;

  kj::Array<uint8_t> frame_image = kj::heapArray<uint8_t>(b->cur_camera_buf->len);
  uint8_t *resized_dat = frame_image.begin();

  memcpy(resized_dat, dat, b->cur_camera_buf->len);

  return kj::mv(frame_image);
}

float calculate_exposure_value(const CameraBuf *b, Rect ae_xywh, int x_skip, int y_skip) {
  int lum_med;
  uint32_t lum_binning[256] = {0};
  const uint8_t *pix_ptr = b->cur_yuv_buf->y;

  // G8_AE_STRIDE_FIX_V1
  // VisionIPC Y rows may be padded: width is the visible pixel count,
  // while stride is the actual byte distance between consecutive Y rows.
  // AE must walk the real Y layout or it samples shifted rows/padding.
  const size_t y_stride = b->cur_yuv_buf->stride;

  unsigned int lum_total = 0;
  for (int y = ae_xywh.y; y < ae_xywh.y + ae_xywh.h; y += y_skip) {
    for (int x = ae_xywh.x; x < ae_xywh.x + ae_xywh.w; x += x_skip) {
      uint8_t lum = pix_ptr[(y * y_stride) + x];
      lum_binning[lum]++;
      lum_total += 1;
    }
  }

  // Find mean lumimance value
  unsigned int lum_cur = 0;
  for (lum_med = 255; lum_med >= 0; lum_med--) {
    lum_cur += lum_binning[lum_med];

    if (lum_cur >= lum_total / 2) {
      break;
    }
  }

  return lum_med / 256.0;
}

int open_v4l_by_name_and_index(const char name[], int index, int flags) {
  for (int v4l_index = 0; /**/; ++v4l_index) {
    std::string v4l_name = util::read_file(util::string_format("/sys/class/video4linux/v4l-subdev%d/name", v4l_index));
    if (v4l_name.empty()) return -1;
    if (v4l_name.find(name) == 0) {
      if (index == 0) {
        return HANDLE_EINTR(open(util::string_format("/dev/v4l-subdev%d", v4l_index).c_str(), flags));
      }
      index--;
    }
  }
}
