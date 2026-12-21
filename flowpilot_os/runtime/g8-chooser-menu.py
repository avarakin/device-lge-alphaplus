#!/usr/bin/env python3
"""g8-chooser-menu — boot menu for the G8 DM chooser (COMMA_PORT.md §57).

Same graphics stack as the sunnypilot UI: magic.py modesets DSI-1 and brokers
the DRM fd over /tmp/drmfd.sock; this process connects as a raylib client
(comma backend) and draws the menu. Touch arrives as raylib mouse events
(libg8_touch_redirect.so, LD_PRELOAD'd by the wrapper).

Usage: g8-chooser-menu.py <last_choice> <timeout_s>
Prints the chosen action (ubuntu|sunny|shutdown|reboot) as the LAST stdout
line; exit 0. (Earlier stdout noise from shims is ignored by the wrapper.)
"""
import sys

import raylib_nb as rl

W, H = 3120, 1440  # rotated canvas the UI uses (2340x1080 design * 4/3)

last_choice = sys.argv[1] if len(sys.argv) > 1 else "sunny"
timeout_s = float(sys.argv[2]) if len(sys.argv) > 2 else 5.0

# (label, action, fill)
BUTTONS = [
    ("Ubuntu Touch", "ubuntu", rl.Color(46, 160, 90, 255)),
    ("sunnypilot", "sunny", rl.Color(60, 120, 230, 255)),
    ("Shutdown", "shutdown", rl.Color(200, 70, 70, 255)),
    ("Reboot", "reboot", rl.Color(220, 150, 50, 255)),
]

BW, BH, GAP = 1300, 360, 120
X0 = (W - (2 * BW + GAP)) // 2
POS = [(X0, 400), (X0 + BW + GAP, 400),
       (X0, 400 + BH + GAP), (X0 + BW + GAP, 400 + BH + GAP)]


def text_w(s, size):
  # rough advance estimate for the default font (no measure_text in this binding)
  return len(s) * size * 0.55


def draw_centered(font, s, cx, y, size, color):
  rl.draw_text_ex(font, s, rl.Vector2(cx - text_w(s, size) / 2, y), size,
                  size * 0.05, color)


def main():
  rl.init_window(W, H, "G8 boot menu")
  rl.set_target_fps(30)
  font = rl.get_font_default()
  t0 = rl.get_time()
  choice = None

  while not rl.window_should_close():
    # The comma backend skips PollInputEvents() in EndDrawing() — touch/mouse
    # events are only pulled when explicitly polled (the tree UI does this in
    # its MouseState thread; without it is_mouse_button_pressed never sees a
    # tap and the chooser always times out). 2026-12-19.
    rl.poll_input_events()
    remaining = timeout_s - (rl.get_time() - t0)
    if remaining <= 0:
      choice = last_choice
      break

    if rl.is_mouse_button_pressed(rl.MOUSE_BUTTON_LEFT):
      m = rl.get_mouse_position()
      for (label, action, _color), (x, y) in zip(BUTTONS, POS):
        if x <= m.x < x + BW and y <= m.y < y + BH:
          choice = action
          break
      if choice:
        break

    rl.begin_drawing()
    rl.clear_background(rl.Color(16, 18, 24, 255))
    draw_centered(font, "LG G8 ThinQ", W / 2, 110, 80, rl.Color(235, 235, 235, 255))
    draw_centered(font, "boot choice", W / 2, 230, 46, rl.Color(150, 155, 165, 255))

    for (label, action, color), (x, y) in zip(BUTTONS, POS):
      is_default = action == last_choice
      if is_default:
        # bright border box behind the default button
        rl.draw_rectangle(x - 8, y - 8, BW + 16, BH + 16, rl.Color(240, 240, 240, 255))
      rl.draw_rectangle(x, y, BW, BH, color)
      draw_centered(font, label, x + BW / 2, y + BH / 2 - 45, 72,
                    rl.Color(255, 255, 255, 255))
      if is_default:
        draw_centered(font, "default", x + BW / 2, y + BH - 75, 36,
                      rl.Color(235, 235, 235, 220))

    draw_centered(font, f"auto: {last_choice} in {remaining:.1f}s", W / 2, H - 150, 44,
                  rl.Color(190, 195, 205, 255))
    rl.end_drawing()

  rl.close_window()
  print(choice)
  return 0


if __name__ == "__main__":
  sys.exit(main())