
"""Portable screen geometry (works on X11, Wayland, XWayland, any distro).

Replaces the old X11-only ``x11hints.screen_size()`` reads: GDK reports the
monitor the window is actually on, in LOGICAL pixels, with its scale factor -
so popup placement and window-size clamping are correct on 1080p..8K, HiDPI,
multi-monitor setups and sessions without python-xlib / XWayland.
"""

import gi

gi.require_version("Gdk", "4.0")

try:
    from gi.repository import Gdk
except Exception:  # pragma: no cover - Gtk always provides Gdk in practice
    Gdk = None

# (x, y, w, h, scale) - last resort when no display/monitor is available.
FALLBACK = (0, 0, 1920, 1080, 1)

# Default window size, also used by clamp_size() when a window would be frozen
# at a screen-sized (maximized/tiled) geometry - the "opens full screen" bug.
DEFAULT_W = 580
DEFAULT_H = 560


def monitor_rect(window=None) -> tuple[int, int, int, int, int]:
    """Geometry of the monitor showing ``window`` (or the primary monitor).

    Returns (x, y, width, height, scale_factor) in logical pixels. Every step
    degrades gracefully and never raises; nothing is cached (resolution and
    monitor changes must be picked up live).
    """
    if Gdk is None:
        return FALLBACK
    try:
        display = Gdk.Display.get_default()
        if display is None:
            return FALLBACK
        monitor = None
        if window is not None:
            try:
                surf = window.get_surface()
                if surf is not None:
                    # Added in GTK 4.8; older GTK falls through below.
                    monitor = display.get_monitor_at_surface(surf)
            except Exception:
                monitor = None
        if monitor is None:
            try:
                monitor = display.get_primary_monitor()
            except Exception:
                monitor = None
        if monitor is None:
            try:
                n = display.get_n_monitors()
                for i in range(n):
                    m = display.get_monitor(i)
                    if m is not None:
                        monitor = m
                        break
            except Exception:
                monitor = None
        if monitor is None:
            return FALLBACK
        g = monitor.get_geometry()
        try:
            scale = int(monitor.get_scale_factor())
        except Exception:
            scale = 1
        if g.width <= 0 or g.height <= 0:
            return FALLBACK
        return (int(g.x), int(g.y), int(g.width), int(g.height), max(1, scale))
    except Exception:
        return FALLBACK


def primary_rect() -> tuple[int, int, int, int, int]:
    """Geometry of the primary monitor (no window context)."""
    return monitor_rect(None)


def clamp_size(w: int, h: int, rect, max_frac: float = 0.8) -> tuple[int, int]:
    """Keep a size sane for the given monitor rect.

    A window that would occupy more than ``max_frac`` of the screen (e.g. a WM
    mapped it maximized/tiled before we measured it) is reset to the app
    default instead of being frozen at that oversized geometry - this is the
    "opens full screen and the dimensions we set don't work" fix.
    Pure function: (w, h, rect) -> (w, h).
    """
    mw = int(rect[2]) if rect else FALLBACK[2]
    mh = int(rect[3]) if rect else FALLBACK[3]
    if w <= 0 or h <= 0 or w > mw * max_frac or h > mh * max_frac:
        return (min(DEFAULT_W, mw), min(DEFAULT_H, mh))
    return (w, h)
