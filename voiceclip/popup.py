
import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import GLib, Gdk, Gtk, Pango

from . import config, screeninfo, x11hints
from .waveform import WaveformView

TOP_MARGIN = 36
MAX_WIDTH = 230
# Horizontal offset from the right screen edge used to anchor the popup under
# the top-bar tray area (no screenshot probing - see changelog R15).
FALLBACK_ICON_DX = 258

class DictationPopup(Gtk.Window):
    def __init__(self, on_stop=None, on_move=None, saved_pos=None):
        super().__init__()
        self._on_stop = on_stop
        self._on_move = on_move
        self._user_pos = saved_pos
        self._drag_active = False
        self.set_decorated(False)
        self.set_resizable(False)
        try:
            self.set_focus_on_map(False)
        except AttributeError:
            pass
        self.set_default_size(MAX_WIDTH, -1)
        self.add_css_class("popup")
        self._hide_source = 0

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        outer.set_margin_top(4)
        outer.set_margin_bottom(4)
        outer.set_margin_start(8)
        outer.set_margin_end(8)

        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
        self.icon = Gtk.Image.new_from_icon_name("audio-input-microphone-symbolic")
        self.icon.set_pixel_size(12)
        head.append(self.icon)
        self.state_label = Gtk.Label(label="Listening...", xalign=0)
        self.state_label.add_css_class("popup-state")
        head.append(self.state_label)
        self.wave = WaveformView(n_bands=18, height=12, style=config.DEFAULT_STYLE, recording=True)
        self.wave.set_hexpand(True)
        self.wave.set_size_request(48, 12)
        head.append(self.wave)
        self.notice = Gtk.Label(label="", xalign=1)
        self.notice.add_css_class("popup-notice")
        self.notice.set_hexpand(True)
        self.notice.set_ellipsize(Pango.EllipsizeMode.END)
        self.notice.set_max_width_chars(16)
        head.append(self.notice)

        self.stop_btn = Gtk.Button()
        stop_img = Gtk.Image.new_from_icon_name("media-playback-stop-symbolic")
        stop_img.set_pixel_size(11)
        self.stop_btn.set_child(stop_img)
        self.stop_btn.add_css_class("stop-btn")
        self.stop_btn.set_can_focus(False)
        self.stop_btn.set_tooltip_text("Stop dictation")
        self.stop_btn.set_visible(False)
        self.stop_btn.connect("clicked", self._on_stop_clicked)
        head.append(self.stop_btn)
        outer.append(head)

        self.text = self._stream_label()
        outer.append(self.text)

        self.set_child(outer)
        self._positioned = False

        try:
            press = Gtk.GestureClick()
            press.set_touch_only(False)
            press.connect("pressed", self._on_drag_begin)
            press.connect("released", self._end_drag)
            press.connect("end", self._end_drag)
            press.connect("cancelled", self._end_drag)
            self.add_controller(press)
        except Exception:
            pass
        try:
            motion = Gtk.EventControllerMotion()
            try:
                motion.set_threshold(0.0, 0.0)
            except AttributeError:
                pass
            motion.connect("motion", self._on_motion)
            self.add_controller(motion)
        except Exception:
            pass

    def _pointer_device(self) -> Gdk.Device | None:
        surf = self.get_surface()
        if surf is None:
            return None
        display = surf.get_display()
        if display is None:
            return None
        dev = None
        n = display.get_n_seats()
        for i in range(n):
            seat = display.get_seat(i)
            if seat is None:
                continue
            p = seat.get_pointer()
            if p is not None:
                dev = p
                break
        return dev

    def _on_drag_begin(self, gesture, n_press, x, y) -> None:
        # Hand the drag to the window system; it follows the pointer natively on
        # both X11 and Wayland. No manual repositioning => no backend-dependent bug
        # and nowhere for state to leak (also fixes "moves by itself").
        self._drag_active = True
        surf = self.get_surface()
        if surf is None:
            return
        dev = self._pointer_device()
        try:
            surf.begin_move(dev, Gdk.BUTTON_PRIMARY, int(x), int(y), int(time.time()))
        except Exception:
            pass
        # keep input captured so the drag tracks the pointer until release
        try:
            gesture.grab()
        except Exception:
            pass

    def _on_motion(self, controller, dx: float, dy: float) -> bool:
        # Movement is driven by the window system during an active begin_move drag;
        # don't reposition manually (would fight the compositor / X server).
        return False

    def _end_drag(self, *_args) -> None:
        self._drag_active = False
        if self._on_move is not None:
            pos = self._final_position()
            if pos is not None:
                self._on_move(*pos)

    def _final_position(self) -> tuple[int, int] | None:
        # Read the window's screen position after a drag. On Wayland the surface is
        # not directly queryable for absolute coords in every build, so try the
        # device-position lookup first and fall back to the X11 helper (used when
        # running under Xwayland with an XID). Invalid/absent reads return None.
        surf = self.get_surface()
        if surf is not None:
            dev = self._pointer_device()
            try:
                res = surf.get_device_position(dev)
                ok, x, y = res[0], int(res[1]), int(res[2])
                if ok and x >= 0 and y >= 0:
                    return x, y
            except Exception:
                pass
        return x11hints.position(self)

    @staticmethod
    def _stream_label() -> Gtk.Label:
        lbl = Gtk.Label(label="", xalign=0)
        lbl.add_css_class("popup-text")

        lbl.set_ellipsize(Pango.EllipsizeMode.START)
        lbl.set_max_width_chars(30)
        lbl.set_width_chars(26)
        lbl.set_size_request(-1, 15)
        return lbl

    def _on_stop_clicked(self, _btn) -> None:
        if self._on_stop is not None:
            self._on_stop()

    def refresh_style(self) -> None:
        cur = config.load().get("anim_style", config.DEFAULT_STYLE)
        self.wave.set_style(cur)
        self.wave.set_recording(True)

    def show_listening(self, partial: str = "") -> None:
        if self._hide_source:
            GLib.source_remove(self._hide_source)
            self._hide_source = 0
        self.state_label.set_text("Listening...")
        self.state_label.remove_css_class("popup-done")
        self.notice.set_text("")
        self.icon.set_from_icon_name("audio-input-microphone-symbolic")
        self.text.set_ellipsize(Pango.EllipsizeMode.START)
        self.text.set_text(partial or "")
        self.wave.set_visible(True)
        self.stop_btn.set_visible(True)
        self.refresh_style()
        self.present()

        GLib.idle_add(self._position_once)
        GLib.timeout_add(80, self._repaint_floating)
        x11hints.make_floating(self)

    def _repaint_floating(self) -> bool:
        if self._drag_active:
            return False
        x11hints.make_floating(self)
        x11hints.raise_window(self)
        return False

    def _position_once(self) -> bool:
        if self._drag_active:
            return False
        w = self.get_width() or MAX_WIDTH
        # Per-monitor Gdk geometry (logical px + scale): correct on
        # 1080p..8K, HiDPI, multi-monitor and Wayland, unlike the old
        # X11-only global screen read with its hardcoded 1920x1080 fallback.
        mx, my, mw, mh, scale = screeninfo.monitor_rect(self)
        if self._user_pos is not None:
            # Saved positions come from X11 physical coords (possibly from a
            # different resolution/machine) - bring them into this monitor's
            # logical space, then clamp so they can never land off-screen.
            lx = self._user_pos[0] / scale
            ly = self._user_pos[1] / scale
            x = max(mx, min(lx, mx + mw - w))
            y = max(my, min(ly, my + mh - 40))
        else:
            cx = mx + mw - FALLBACK_ICON_DX
            x = cx - w // 2
            x = max(mx + 4, min(x, mx + mw - w - 4))
            y = my + TOP_MARGIN
        # x11hints.move takes X11 physical pixels; scale up from logical.
        # On pure Wayland move() returns False and the compositor places the
        # popup (GTK4 apps cannot set absolute positions there).
        x11hints.move(self, round(x * scale), round(y * scale))
        self._positioned = True
        return False

    def update_partial(self, text: str) -> None:
        if self.get_visible():
            self.text.set_text(text)

    def set_bands(self, bands) -> None:
        if self.get_visible():
            self.wave.set_bands(bands)

    def show_result(self, text: str, notice: str, hide_after_ms: int = 2500) -> None:
        if not self.get_visible() and not text and not notice:
            return
        self.state_label.set_text("Done")
        self.state_label.add_css_class("popup-done")
        self.notice.set_text(notice)
        self.icon.set_from_icon_name("edit-paste-symbolic")

        self.text.set_ellipsize(Pango.EllipsizeMode.END)
        self.text.set_text(text)
        self.wave.set_recording(False)
        self.wave.stop()
        self.wave.set_visible(False)
        self.stop_btn.set_visible(False)
        self.present()
        x11hints.make_floating(self)
        if self._hide_source:
            GLib.source_remove(self._hide_source)
        self._hide_source = GLib.timeout_add(hide_after_ms, self._hide_now)

    def _hide_now(self) -> bool:
        self.hide()
        self._hide_source = 0
        self.wave.stop()
        return False

    def dismiss(self) -> None:
        if self._hide_source:
            GLib.source_remove(self._hide_source)
            self._hide_source = 0
        self.hide()
        self.wave.stop()
