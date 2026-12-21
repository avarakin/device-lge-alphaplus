#!/usr/bin/env python3
import os, socket, threading, time
from array import array

SOCK_PATH = "/tmp/drmfd.sock"
DRM_DEVICE = "/dev/dri/card0"
BACKLIGHT_POWER = "/sys/class/backlight/panel0-backlight/bl_power"
BACKGROUND = "/usr/comma/bg.jpg"
rl = None


def _brightness_loop():
  # Panel backlight: LG's driver defers brightness writes until its
  # LP-recovery latches the backlight (continuous splash off), so an early
  # write is overwritten. Re-write for ~2 min so the level lands regardless
  # of latch/UI timing. Runs as root (g8-drm-broker unit) — sysfs is
  # root-only; the stack (comma) cannot write these.
  bl = "/sys/class/backlight/panel0-backlight"
  for _ in range(12):
    for path, val in ((bl + "/brightness", "136"), (bl + "-ex/brightness", "255")):
      try:
        with open(path, "w") as f:
          f.write(val)
      except Exception:
        pass
    time.sleep(10)


def power_screen():
  try:
    with open("/sys/class/backlight/panel0-backlight/bl_power", "w") as f:
      f.write("0")
    with open("/sys/class/backlight/panel0-backlight/max_brightness") as f:
      max_brightness = int((int(f.read().strip()) / 100) * 65)
    with open("/sys/class/backlight/panel0-backlight/brightness", "w") as f:
      f.write(str(max_brightness))
  except Exception:
    pass

def show_background(tex, pos):
  rl.begin_drawing()
  rl.draw_texture(tex, int(pos.x), int(pos.y), rl.WHITE)
  rl.end_drawing()
  power_screen()

def handle_client(client, drm_master):
  try:
    drm_master_dup = os.dup(drm_master)
    client.sendmsg([b"x"], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array("i", [drm_master_dup]).tobytes())])
    client.recv(1)
  except Exception:
    pass
  finally:
    try:
      os.close(drm_master_dup)
      client.close()
    except Exception:
      pass

def main():
  global rl

  while True:
    try:
      drm_master = os.open(DRM_DEVICE, os.O_RDWR | os.O_CLOEXEC)
      break
    except Exception as e:
      print(e)
      time.sleep(0.1)

  os.environ['DRM_FD'] = str(drm_master)
  # G8_DRM_BOOTSTRAP_V1: bind the retained continuous-splash CRTC to DSI-1
  # and a real framebuffer before any raylib client receives this DRM file.
  try:
    from g8_drm_bootstrap import bootstrap_modeset
    g8_drm_bootstrap_state = bootstrap_modeset(drm_master)
  except Exception as e:
    print(f"G8_DRM_BOOTSTRAP_V1 FAIL {type(e).__name__}: {e}", flush=True)
    raise
  try:
    os.unlink(SOCK_PATH)
  except FileNotFoundError:
    pass

  server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
  server.bind(SOCK_PATH)
  # The sunny stack runs as comma now: its UI process connects to this socket
  # (and receives the DRM fd via SCM_RIGHTS), so the socket must be
  # world-connectable. The fd handoff itself carries the privilege.
  os.chmod(SOCK_PATH, 0o666)
  server.settimeout(0.1)
  server.listen(1)
  print("magic: socket listening", flush=True)
  threading.Thread(target=_brightness_loop, daemon=True).start()

  clients = set()
  need_background = False
  tex = pos = None

  while True:
    dead = [t for t in list(clients) if not t.is_alive()]
    for t in dead:
      t.join()
      clients.discard(t)
    if False and not clients and need_background:
      need_background = False
      if rl is None:
        import pyray as rl
        while not os.access(BACKLIGHT_POWER, os.W_OK):
          time.sleep(0.1)
        rl.init_window(0, 0, "not weston")
        img = rl.load_image(BACKGROUND)
        rl.image_resize(img, rl.get_screen_width(), rl.get_screen_width()//2)
        tex = rl.load_texture_from_image(img)
        rl.set_texture_filter(tex, rl.TextureFilter.TEXTURE_FILTER_BILINEAR)
        pos = rl.Vector2((rl.get_screen_width() - tex.width)/2.0, (rl.get_screen_height() - tex.height)/2.0)
        rl.unload_image(img)
      show_background(tex, pos)

    try:
      client, _ = server.accept()
    except Exception:
      continue

    need_background = True
    t = threading.Thread(target=handle_client, args=(client, drm_master), daemon=True)
    t.start()
    clients.add(t)

if __name__ == "__main__":
  main()
