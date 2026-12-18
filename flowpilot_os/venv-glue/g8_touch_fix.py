# g8_touch_fix.py — OS-side G8/Ubuntu Touch adaptation. Lives in the venv
# (outside the sunnypilot tree); loaded automatically via g8_touch_fix.pth.
#
# Patches, each applied right after the relevant module is imported:
# 1-2) openpilot.system.ui.lib.application, 3) tinygrad.runtime.ops_qcom,
# 4) openpilot.common.transformations.camera. Details below:
#
# 1) PC = False (touch polling).
#    The tree's UI only starts the evdev-polling mouse thread when PC is False.
#    openpilot/common/hardware/__init__.py computes PC = not COMMA_HARDWARE, and
#    COMMA_HARDWARE requires the /AGNOS marker, which this device does not
#    have. The comma raylib backend, however, skips PollInputEvents() in
#    EndDrawing() (#if !defined(PLATFORM_COMMA)) and has no native event source,
#    so with PC=True nothing ever reads the touch fd (raylib opens
#    /dev/input/event2 -> redirected to the real touch_dev by
#    libg8_touch_redirect.so, but no read() ever happens) and touch is dead.
#    Flipping PC starts MouseThread, which polls rl.poll_input_events() at
#    140Hz (comma-device behaviour). HARDWARE stays HardwarePc; only the UI
#    module's PC name is rebound.
#
# 2) UI design width 2160 -> 2340 (fill the screen).
#    The comma backend renders a landscape 3120x1440 canvas (panel 1440x3120
#    rotated by the sde rotator). The big/tici layout's default design space is
#    2160x1080 (aspect 2.0 vs the canvas's 2.1667), so at scale 1.0 the UI
#    covers only the top-left ~70% of the panel. The FlowPilot G8 port solved
#    the same problem with design width 2340 (aspect 2.1667, matching the
#    canvas) plus SCALE=1.333333333333 (2340*4/3=3120, 1080*4/3=1440 — exact
#    fit; set in launch-g8-ut.sh). gui_app is constructed at module import
#    time with 2160, so this hook re-fits it afterwards and also patches
#    GuiApplication._default_width for any later instance.
import os
import sys
from importlib.abc import MetaPathFinder

TARGET = "openpilot.system.ui.lib.application"
# G8 panel is 1440x3120 portrait; the comma backend renders a landscape
# 3120x1440 canvas that the sde rotator turns into the panel. The big/tici
# layout's default design space is 2160x1080 (aspect 2.0), which at scale 1.0
# covers only the top-left ~70% of that canvas. FlowPilot's G8 port fixed the
# same issue with design width 2340 (aspect 2.1667 == 3120/1440) and SCALE=4/3
# (2340*4/3=3120, 1080*4/3=1440 -> exact fill). We force those values here so
# the fix does not depend on the SCALE env var surviving into the forked UI.
G8_DESIGN_WIDTH = 2340
G8_DESIGN_HEIGHT = 1080
G8_CANVAS_WIDTH = 3120
G8_CANVAS_HEIGHT = 1440
G8_SCALE = G8_CANVAS_WIDTH / G8_DESIGN_WIDTH  # 4/3
G8_MARKER = "/userdata/g8-work/g8_ui_patch.log"


class _G8UiPatcher(MetaPathFinder):
  is_g8_finder = True
  def find_spec(self, fullname, path=None, target=None):
    # None for foreign modules: the machinery then continues with the
    # sibling patchers and the real finders. Relaying foreign specs (old
    # design) made every patcher call the others -- mutual recursion that
    # explodes with three patchers and hangs each new interpreter.
    if fullname != "openpilot.system.ui.lib.application":
      return None
    for finder in sys.meta_path:
      if getattr(finder, "is_g8_finder", False):
        continue
      find = getattr(finder, "find_spec", None)
      if find is None:
        continue
      try:
        spec = find(fullname, path, target)
      except Exception:
        spec = None
      if spec is not None:
        break
    else:
      return None

    if fullname == TARGET and spec.loader is not None and hasattr(spec.loader, "exec_module"):
      _orig_exec = spec.loader.exec_module

      def _exec(module, _orig=_orig_exec):
        _orig(module)
        if getattr(module, "_g8_pc_patched", False):
          return
        module._g8_pc_patched = True
        module.PC = False

        app = getattr(module, "gui_app", None)
        before = (getattr(app, "_width", None), getattr(app, "_scale", None)) if app else None
        if app is not None and getattr(app, "_width", None) == 2160:
          app._width = G8_DESIGN_WIDTH
          app._height = G8_DESIGN_HEIGHT
          app._scale = G8_SCALE
          app._scaled_width = G8_CANVAS_WIDTH
          app._scaled_height = G8_CANVAS_HEIGHT
        try:
          with open(G8_MARKER, "a") as pf:
            pf.write(
              f"pid={__import__('os').getpid()} before(w,scale)={before} "
              f"after(w,h,scale)={(app._width, app._height, app._scale) if app else None} "
              f"scaled={(app._scaled_width, app._scaled_height) if app else None} pc={module.PC}\n"
            )
        except OSError:
          pass

        cls = getattr(module, "GuiApplication", None)
        if cls is not None:
          cls._default_width = staticmethod(
              lambda: G8_DESIGN_WIDTH if cls.big_ui() else 536)

      spec.loader.exec_module = _exec
    return spec


if not any(isinstance(f, _G8UiPatcher) for f in sys.meta_path):
  sys.meta_path.insert(0, _G8UiPatcher())


# 3) tinygrad QCOM device: report the canonical a630 chip_id on the G8.
#    The SM8150's Adreno 640v2 exposes KGSL chip_id bytes (6,4,0), so tinygrad
#    derives arch "a640" -- but the qcom compiler lineage only accepts "a630"
#    (compiler_qcom hardcodes chip_id 0x6030001 when compiling on aarch64, and
#    CI compiles a630 binaries for every comma device). Adreno 640v2 is the
#    same a6xx ISA family, so relabel to the canonical a630 chip_id; without
#    this, every modeld_v2 load and kernel compile on the G8 dies with
#    "only a630 supported, for now". Label-only: the real KGSL hardware,
#    compiled binaries and dispatch are untouched.
G8_A630_CHIP_ID = 0x06030001  # bytes (6,3,0) -> arch "a630"


class _G8QcomArchPatcher(MetaPathFinder):
  is_g8_finder = True
  def find_spec(self, fullname, path=None, target=None):
    if fullname != "tinygrad.runtime.ops_qcom":
      return None
    for finder in sys.meta_path:
      if getattr(finder, "is_g8_finder", False):
        continue
      find = getattr(finder, "find_spec", None)
      if find is None:
        continue
      try:
        spec = find(fullname, path, target)
      except Exception:
        spec = None
      if spec is not None:
        break
    else:
      return None

    if fullname == "tinygrad.runtime.ops_qcom" and spec.loader is not None and hasattr(spec.loader, "exec_module"):
      _orig_exec = spec.loader.exec_module

      def _exec(module, _orig=_orig_exec):
        _orig(module)
        if getattr(module, "_g8_a630_patched", False):
          return
        module._g8_a630_patched = True
        for iface_name in ("KGSLIface", "MSMIface"):
          iface = getattr(module, iface_name, None)
          if iface is None:
            continue
          _orig_init = iface.__init__

          def _init(self, dev, device_id, _orig=_orig_init):
            _orig(self, dev, device_id)
            self.chip_id = G8_A630_CHIP_ID

          iface.__init__ = _init

      spec.loader.exec_module = _exec
    return spec


if not any(isinstance(f, _G8QcomArchPatcher) for f in sys.meta_path):
  sys.meta_path.insert(0, _G8QcomArchPatcher())


# 4) DEVICE_CAMERAS: G8 road-camera entry.
#    The unmodified tree has no entry for the G8's IMX363 (2016x1136,
#    fx=1550.943). This stack publishes deviceType "pc" (HardwarePc) and
#    sensor "unknown" (the ported camerad's IMX363), so modeld looks up
#    ("pc", "unknown") -- which the tree defines as the comma tici AR config
#    (1928x1208, fx=2648): a silently wrong FOV for the phone's camera.
#    FlowPilot's G8 branch patches camera.py for exactly this (gated on
#    G8_AGNOS=1); this is the OS-side equivalent: after the module is
#    imported, swap in the G8 config for that key. Inert without G8_AGNOS
#    in the environment (only the launcher's --sim section sets it).
G8_CAM_W, G8_CAM_H, G8_CAM_FOCAL = 2016, 1136, 1550.943


class _G8CameraPatcher(MetaPathFinder):
  is_g8_finder = True
  def find_spec(self, fullname, path=None, target=None):
    if fullname != "openpilot.common.transformations.camera":
      return None
    for finder in sys.meta_path:
      if getattr(finder, "is_g8_finder", False):
        continue
      find = getattr(finder, "find_spec", None)
      if find is None:
        continue
      try:
        spec = find(fullname, path, target)
      except Exception:
        spec = None
      if spec is not None:
        break
    else:
      return None

    if fullname == "openpilot.common.transformations.camera" and spec.loader is not None and hasattr(spec.loader, "exec_module"):
      _orig_exec = spec.loader.exec_module

      def _exec(module, _orig=_orig_exec):
        _orig(module)
        if getattr(module, "_g8_camera_patched", False):
          return
        module._g8_camera_patched = True
        if not os.environ.get("G8_AGNOS"):
          return
        module.DEVICE_CAMERAS[("pc", "unknown")] = module.DeviceCameraConfig(
            module.CameraConfig(G8_CAM_W, G8_CAM_H, G8_CAM_FOCAL),
            module._NoneCameraConfig(), module._NoneCameraConfig())

      spec.loader.exec_module = _exec
    return spec


if not any(isinstance(f, _G8CameraPatcher) for f in sys.meta_path):
  sys.meta_path.insert(0, _G8CameraPatcher())
