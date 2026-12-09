
import math
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")

def _ensure_cairo_foreign() -> None:
    try:
        gi.require_foreign("cairo")
        return
    except Exception:
        pass
    ext = Path(__file__).resolve().parent.parent / "vendor" / "gi_ext"
    if ext.is_dir() and str(ext) not in getattr(gi, "__path__", []):
        gi.__path__.append(str(ext))
    gi.require_foreign("cairo")

_ensure_cairo_foreign()

from gi.repository import GLib, Gtk

DIM = (0.23, 0.23, 0.28)

ANIM_STYLES = {
    "aurora": ("Aurora (RGB sweep)", True),
    "solid": ("Solid Blue", False),
    "ember": ("Warm Red", False),
    "neon": ("Neon Green", False),
}
DEFAULT_STYLE = "aurora"


def _hsv_to_rgb(h, s, v):
    hi = h / 60.0
    i = int(hi) % 6
    f = hi - int(hi)
    p = v * (1.0 - s)
    q = v * (1.0 - s * f)
    t = v * (1.0 - s * (1.0 - f))
    if i == 0:
        r, g, b = v, t, p
    elif i == 1:
        r, g, b = t, v, p
    elif i == 2:
        r, g, b = p, v, t
    elif i == 3:
        r, g, b = p, q, v
    elif i == 4:
        r, g, b = q, p, v
    else:
        r, g, b = t, p, v
    return (r, g, b)


def style_rgb(key, recording, t):
    if key == "aurora":
        period = 5.0
        phase = (t % period) / period
        return _hsv_to_rgb(phase * 360.0, 0.85, 1.0)
    base = {
        "solid": (0.49, 0.61, 0.88),
        "ember": (0.72, 0.29, 0.34),
        "neon": (0.35, 0.85, 0.45),
    }.get(key, (0.49, 0.61, 0.88))
    return base

class WaveformView(Gtk.DrawingArea):
    def __init__(self, n_bands: int = 36, height: int = 34, style="aurora", recording=False):
        super().__init__()
        self._n = n_bands
        self._target = [0.0] * n_bands
        self._current = [0.0] * n_bands
        self._timer = 0
        self._last_tick = 0
        self._style = style if style in ANIM_STYLES else DEFAULT_STYLE
        self._recording = bool(recording)
        self._hue_t = 0.0
        self.set_content_height(height)
        self.set_hexpand(True)
        self.set_draw_func(self._draw)

    def set_style(self, style) -> None:
        if style in ANIM_STYLES:
            self._style = style

    def set_recording(self, on) -> None:
        self._recording = bool(on)

    def set_bands(self, bands) -> None:
        if len(bands) != self._n:
            if len(bands) < self._n:
                return

            stride = len(bands) / self._n
            bands = [bands[int(i * stride)] for i in range(self._n)]
        self._target = list(bands)
        if not self._timer:
            self._last_tick = 0
            self._timer = GLib.timeout_add(20, self._tick)

    def stop(self) -> None:
        self._target = [0.0] * self._n
        if not self._timer:
            self._last_tick = 0
            self._timer = GLib.timeout_add(20, self._tick)

    def _tick(self) -> bool:
        now = GLib.get_monotonic_time()
        if self._last_tick:
            dt = min((now - self._last_tick) / 1_000_000.0, 0.1)
        else:
            dt = 0.02
        self._last_tick = now
        self._hue_t = now / 1_000_000.0
        k_attack = 1.0 - math.exp(-dt / 0.035)
        k_release = 1.0 - math.exp(-dt / 0.13)
        active = False
        for i in range(self._n):
            t = self._target[i]
            c = self._current[i]
            if t > c:
                c = c + (t - c) * k_attack
                active = True
            else:
                c = c + (t - c) * k_release
                if abs(t - c) > 0.004:
                    active = True
            self._current[i] = c
        self.queue_draw()
        if not active:
            self._timer = 0
            self._last_tick = 0
            return False
        return True

    def _draw(self, area, cr, width, height):
        n = self._n
        if n == 0 or width <= 0:
            return
        gap = 2.5
        bar_w = max((width - gap * (n - 1)) / n, 1.0)
        mid = height / 2.0
        r, g, b = style_rgb(self._style, self._recording, self._hue_t)
        color = (r, g, b)
        max_h = (height / 2.0) - 2.0

        for i in range(n):
            v = self._current[i]
            x = i * (bar_w + gap)
            if v < 0.02:

                cr.set_source_rgba(*DIM, 1.0)
                cr.rectangle(x, mid - 1.0, bar_w, 2.0)
                cr.fill()
                continue
            h = max(v * max_h, 2.0)
            r = min(bar_w / 2.0, 3.0)
            y = mid - h
            hh = h * 2
            cr.set_source_rgba(color[0], color[1], color[2], 1.0)
            cr.new_sub_path()
            cr.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
            cr.arc(x + bar_w - r, y + r, r, 1.5 * math.pi, 0.0)
            cr.line_to(x + bar_w, y + hh - r)
            cr.arc(x + bar_w - r, y + hh - r, r, 0.0, 0.5 * math.pi)
            cr.arc(x + r, y + hh - r, r, 0.5 * math.pi, math.pi)
            cr.close_path()
            cr.fill()
