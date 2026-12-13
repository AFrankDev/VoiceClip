
import os
import shlex
import sys
from pathlib import Path

os.environ.setdefault("GDK_BACKEND", "x11")

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import GLib, Gdk, Gio, Gtk, Pango

from . import APP_TITLE, VERSION_LABEL, catalog, config, punctuator, screeninfo, textpost, x11hints
from .controller import (
    STATE_FINISHING,
    STATE_IDLE,
    STATE_LOADING,
    STATE_RECORDING,
    DictationController,
)
from .hotkey import HotkeyManager
from .indicator import Indicator
from .ipc import IpcServer
from .popup import DictationPopup
from .waveform import WaveformView

PROJECT_ROOT = Path(__file__).resolve().parent.parent

PROJECT_NAME = "VoiceClip"
PROJECT_AUTHOR = "AFrankDev"
# Feedback links for the About dialog. Kept empty in the source tree on
# purpose - tools/build_deb.sh injects them when packaging the .deb, so the
# shipped binary carries them while the published source does not.
PROJECT_GITHUB_URL = ""
PROJECT_X_URL = ""

# Keyvals that are never a hotkey on their own: pure modifiers and locks.
# While the hotkey field is focused we swallow these and wait for the real key.
_MODIFIER_KEYVALS = {
    Gdk.KEY_Control_L, Gdk.KEY_Control_R,
    Gdk.KEY_Alt_L, Gdk.KEY_Alt_R,
    Gdk.KEY_Shift_L, Gdk.KEY_Shift_R,
    Gdk.KEY_Super_L, Gdk.KEY_Super_R,
    Gdk.KEY_Meta_L, Gdk.KEY_Meta_R,
    Gdk.KEY_Hyper_L, Gdk.KEY_Hyper_R,
    Gdk.KEY_Caps_Lock, Gdk.KEY_Num_Lock, Gdk.KEY_Scroll_Lock,
    Gdk.KEY_ISO_Level3_Shift,
}

CSS = """
window { background-color: #141418; }
.card {
  background-color: #1b1b21;
  border: 1px solid #2a2a32;
  border-radius: 12px;
  padding: 14px 16px;
}
.heading { font-size: 11px; font-weight: 700; color: #8e8e99; }
.state-label { font-size: 15px; font-weight: 700; color: #ececf2; }
.transcript { font-size: 15px; color: #d4d4dc; }
.dim { color: #74747f; font-size: 12px; }
.hint { color: #6b6b76; font-size: 12px; }
.ok-label { color: #8fbf7f; font-size: 13px; font-weight: 600; }
.error-label { color: #d77f86; font-size: 13px; font-weight: 600; }
.last-text { font-size: 14px; color: #c6c6d0; }
.version { color: #6b6b76; font-size: 11px; }
.toggle-btn {
  min-height: 36px; font-size: 14px; font-weight: 700; border-radius: 8px;
  background-image: none; background-color: #2b2b33;
  border: 1px solid #3a3a44; color: #e6e6ee;
}
.toggle-btn:hover { background-color: #34343e; }
.toggle-rec {
  min-height: 36px; font-size: 14px; font-weight: 700; border-radius: 8px;
  background-image: none; background-color: #b84a56;
  border: 1px solid #c95763; color: #ffffff;
}
.toggle-rec:hover { background-color: #c95763; }
.brand-link {
  background-color: transparent;
  border: 1px solid transparent;
  border-radius: 10px;
  padding: 6px;
}
.brand-link:hover {
  background-color: #2a2a34;
  border-color: #3a3a44;
}
.brand-link image { color: #e6e6ee; }
levelbar trough { background-image: none; background-color: #26262d; border-radius: 6px; min-height: 8px; }
levelbar block.filled { background-image: none; background-color: #7d9be0; border-radius: 6px; }
levelbar block.empty { background-color: transparent; }
.statusbar { color: #6b6b76; font-size: 12px; }
.model-row-name { font-size: 14px; font-weight: 600; color: #e2e2ea; }
.model-row-sub { font-size: 12px; color: #7d7d88; }
.entry { background-color: #121216; border: 1px solid #33333d; border-radius: 8px; padding: 6px 10px; color: #e2e2ea; }
.dlg { background-color: #141418; color: #d4d4dc; }
.dlg titlebar, .dlg headerbar {
  background-color: #1b1b21; color: #ececf2;
}
.dlg headerbar button, .dlg .titlebutton {
  background-color: #2b2b33; color: #e6e6ee;
  border: 1px solid #3a3a44; border-radius: 8px;
}
.dlg headerbar button:hover, .dlg .titlebutton:hover {
  background-color: #34343e;
}
.dlg button {
  background-image: none; background-color: #2b2b33;
  border: 1px solid #3a3a44; color: #e6e6ee; border-radius: 8px;
}
.dlg button:hover { background-color: #34343e; }
.dlg button.suggested-action {
  background-image: none; background-color: #2f9e44;
  border: 1px solid #37b24d; color: #ffffff;
}
.dlg button.suggested-action:hover { background-color: #37b24d; }
.dlg label { color: #d4d4dc; }
.dlg separator { background-color: #2a2a32; }
.popup {
  background-color: #1b1b21;
  border: 1px solid #3a3a44;
  border-radius: 14px;
}
.card-active {
  border-color: #4c6ef5;
  background-color: #1b1f2e;
}
.popup-state { color: #ececf2; font-size: 12px; font-weight: 700; }
.popup-done { color: #8fbf7f; }
.popup-notice { color: #8fbf7f; font-size: 11px; font-weight: 600; }
.popup-text { color: #e6e6ee; font-size: 13px; }
.stop-btn {
  background-image: none; background-color: #2f9e44;
  border: 1px solid #37b24d; border-radius: 5px;
  padding: 1px; min-width: 18px; min-height: 18px;
}
.stop-btn:hover { background-color: #37b24d; }
.stop-btn image { color: #ffffff; }
"""

def _load_css() -> None:
    settings = Gtk.Settings.get_default()
    if settings is not None:
        settings.set_property("gtk-application-prefer-dark-theme", True)
    provider = Gtk.CssProvider()
    try:
        provider.load_from_data(CSS)
    except TypeError:
        provider.load_from_data(CSS.encode("utf-8"))
    display = Gdk.Display.get_default()
    if display is not None:
        Gtk.StyleContext.add_provider_for_display(
            display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

class VoiceClipApp:
    def __init__(self, start_recording: bool = False):
        GLib.set_prgname("voiceclip")
        Gtk.Window.set_default_icon_name("voiceclip")
        self.cfg = config.load()
        self.pending_record = start_recording
        self.last_text = ""
        self._model_ids: list[str] = []
        self._refreshing_dropdown = False
        self._msg_source = 0
        self._punct_progress = 0

        _load_css()
        self.controller = DictationController(self.cfg, emit=self._emit)
        self.gtk_app = Gtk.Application(application_id="local.voiceclip")
        self.gtk_app.connect("activate", self._on_activate)
        self.window: Gtk.ApplicationWindow | None = None
        self.popup: DictationPopup | None = None
        self.indicator: Indicator | None = None
        self._model_window: Gtk.Window | None = None
        self._settings_window: Gtk.Window | None = None
        self.ipc = IpcServer(self._ipc_command)
        self.hotkey: HotkeyManager | None = None
        self._idle_timer = 0

    def run(self) -> int:
        return self.gtk_app.run(None)

    def _emit(self, event: dict) -> None:
        GLib.idle_add(self._dispatch, event)

    def _ipc_command(self, cmd: str) -> str:
        if cmd == "toggle":
            self.controller.toggle()
            return "ok"
        if cmd == "show":
            GLib.idle_add(self._present)
            return "ok"
        if cmd == "status":
            return f"ok {self.controller.state}"
        if cmd == "models":
            GLib.idle_add(self._on_open_models)
            return "ok"
        if cmd == "settings":
            GLib.idle_add(self._on_open_settings)
            return "ok"
        if cmd == "about":
            GLib.idle_add(self._on_open_about)
            return "ok"
        if cmd == "quit":
            GLib.idle_add(self._quit)
            return "ok"
        return "error unknown-command"

    def _present(self) -> bool:
        if self.window is not None:
            self.window.present()
        return False

    def _quit(self) -> bool:
        if self._idle_timer:
            GLib.source_remove(self._idle_timer)
            self._idle_timer = 0
        self.controller.shutdown()
        if self.hotkey:
            self.hotkey.shutdown()
        self.ipc.stop()
        self.gtk_app.quit()
        return False

    def _command_string(self) -> str:
        py = sys.executable
        root = str(PROJECT_ROOT)
        return f"env PYTHONPATH={shlex.quote(root)} {shlex.quote(py)} -m voiceclip toggle"

    def _on_activate(self, app) -> None:
        settings = Gtk.Settings.get_default()
        if settings is not None:
            settings.set_property("gtk-application-prefer-dark-theme", True)
        if self.window is None:
            self.window = self._build_window(app)
            self.ipc.start()
            model_id = self.cfg.get("model_id", "en-kroko-2025")
            if model_id not in {m.id for m in catalog.all_models()}:
                model_id = "en-kroko-2025"
                self.cfg["model_id"] = model_id

            lang = str(self.cfg.get("language", "auto"))
            if lang and lang != "auto":
                cur = catalog.get(model_id)
                cur_lang = (cur.language if cur else "").lower()
                if lang not in cur_lang and lang not in (cur.name.lower() if cur else ""):
                    match = next(
                        (
                            m
                            for m in catalog.installed_models()
                            if lang in m.language.lower() or lang in m.name.lower()
                        ),
                        None,
                    )
                    if match is not None:
                        model_id = match.id
                        self.cfg["model_id"] = match.id
            self.controller.load_model(model_id)
            self.hotkey = HotkeyManager(
                self.cfg.get("hotkey", config.DEFAULT_HOTKEY),
                self._command_string(),
                on_status=lambda backend, msg: self._emit(
                    {"type": "hotkey", "backend": backend, "message": msg}
                ),
                on_activate=lambda: self.controller.toggle(),
            )
            self.hotkey.start()

            self._idle_timer = GLib.timeout_add_seconds(
                10, self._check_model_idle
            )

            try:
                saved = self.cfg.get("popup_pos")
                saved_pos = tuple(saved) if isinstance(saved, (list, tuple)) else None
                self.popup = DictationPopup(
                    on_stop=self._popup_stop,
                    on_move=self._on_popup_move,
                    saved_pos=saved_pos,
                )
            except Exception:
                self.popup = None

            try:
                self.indicator = Indicator(
                    on_show=lambda: GLib.idle_add(self._present),
                    on_toggle=lambda: GLib.idle_add(self._toggle_and_present),
                    on_models=lambda: GLib.idle_add(self._on_open_models),
                    on_settings=lambda: GLib.idle_add(self._on_open_settings),
                    on_quit=lambda: GLib.idle_add(self._quit),
                    on_about=lambda: GLib.idle_add(self._on_open_about),
                    on_status=lambda ok, msg: self._emit(
                        {"type": "indicator", "ok": ok, "message": msg}
                    ),
                )
                self.indicator.start()
            except Exception:
                self.indicator = None

            punctuator.configure(bool(self.cfg.get("punctuation", True)))
            if punctuator.enabled():
                self._punct_progress = 0
                punctuator.ensure_ready(
                    progress_cb=self._on_punct_progress,
                    done_cb=lambda ok, msg: self._emit(
                        {"type": "punct", "ok": ok, "message": msg}
                    ),
                )
        self.window.present()

        GLib.idle_add(self._freeze_main_size)
        GLib.timeout_add(400, self._freeze_main_size)

    def _freeze_main_size(self) -> bool:
        if self.window is None:
            return False
        w, h = self.window.get_width(), self.window.get_height()
        if w > 50 and h > 50:
            # Clamp against the real monitor before locking the size: a WM
            # that mapped us maximized/tiled must not freeze a screen-sized
            # window forever ("opens full screen, dimensions don't work").
            cw, ch = screeninfo.clamp_size(
                w, h, screeninfo.monitor_rect(self.window)
            )
            if (cw, ch) != (w, h):
                try:
                    self.window.unmaximize()
                except Exception:
                    pass
            self.window.set_size_request(cw, ch)
            self.window.set_resizable(False)
        return False

    def _fit_to_main(self, win: Gtk.Window) -> None:
        if self.window is not None:
            w = self.window.get_width() or screeninfo.DEFAULT_W
            h = self.window.get_height() or screeninfo.DEFAULT_H
            w, h = screeninfo.clamp_size(
                w, h, screeninfo.monitor_rect(self.window)
            )
            win.set_default_size(w, h)
        win.set_resizable(False)
        win.set_transient_for(self.window)
        win.set_modal(True)
        win.set_destroy_with_parent(True)

    def _place_over_main(self, win: Gtk.Window) -> None:
        def place() -> bool:
            if self.window is None:
                return False
            pos = x11hints.position(self.window)
            if pos is not None:
                x11hints.move(win, pos[0], pos[1])

            x11hints.raise_window(win)
            return False

        GLib.idle_add(place)
        GLib.timeout_add(150, place)

    def _open_uri(self, uri: str) -> None:
        if not uri:
            return
        try:
            Gio.AppInfo.launch_default_for_uri(uri, None)
            return
        except Exception:
            pass
        try:
            import subprocess

            subprocess.Popen(
                ["xdg-open", uri],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception:
            pass

    def _on_punct_progress(self, label, received, total) -> None:
        if not total:
            return
        pct = int(received * 100 / total)
        if pct >= self._punct_progress + 25 or pct == 100:
            self._punct_progress = pct
            self._emit(
                {"type": "status", "message": f"Downloading punctuation model {pct}%"}
            )

    def _toggle_and_present(self) -> bool:
        self.controller.toggle()
        self.window.present()
        return False

    def _popup_stop(self) -> None:
        self.controller.stop()

    def _on_popup_move(self, x: int, y: int) -> None:
        self.cfg["popup_pos"] = [int(x), int(y)]
        config.save(self.cfg)

    def _build_window(self, app) -> Gtk.ApplicationWindow:
        win = Gtk.ApplicationWindow(application=app, default_width=580, default_height=560)
        win.set_title(APP_TITLE)
        win.connect("close-request", self._on_close_request)

        header = Gtk.HeaderBar()
        title_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        logo = Gtk.Image.new_from_file(str(self._logo_path()))
        logo.set_pixel_size(28)
        title_box.append(logo)
        title_label = Gtk.Label(label=APP_TITLE)
        title_label.add_css_class("state-label")
        title_box.append(title_label)
        ver = Gtk.Label(label=VERSION_LABEL)
        ver.add_css_class("version")
        title_box.append(ver)
        header.set_title_widget(title_box)

        menu_btn = Gtk.MenuButton()
        menu_btn.set_icon_name("open-menu-symbolic")
        menu_btn.set_popover(self._build_menu())
        header.pack_end(menu_btn)

        try:
            display = Gdk.Display.get_default()
            if display is not None:
                Gtk.IconTheme.get_for_display(display).add_search_path(
                    str(config.ASSETS_DIR / "icons" / "hicolor")
                )
        except Exception:
            pass

        self.model_dropdown: Gtk.DropDown | None = None
        self._rebuild_dropdown()
        if self.model_dropdown is not None:
            header.pack_end(self.model_dropdown)

        win.set_titlebar(header)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        root.set_margin_top(20)
        root.set_margin_bottom(16)
        root.set_margin_start(22)
        root.set_margin_end(22)
        win.set_child(root)

        status_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        status_card.add_css_class("card")
        row1 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self.state_icon = Gtk.Image.new_from_icon_name("audio-input-microphone-symbolic")
        self.state_icon.set_pixel_size(22)
        row1.append(self.state_icon)
        self.state_label = Gtk.Label(label="Starting...")
        self.state_label.add_css_class("state-label")
        self.state_label.set_xalign(0)
        row1.append(self.state_label)

        self.waveform = WaveformView(n_bands=36, height=34, style=self.cfg.get("anim_style", "aurora"))
        row1.append(self.waveform)
        status_card.append(row1)
        self.hotkey_label = Gtk.Label(label="")
        self.hotkey_label.add_css_class("hint")
        self.hotkey_label.set_xalign(0)
        status_card.append(self.hotkey_label)
        root.append(status_card)

        tr_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        tr_card.add_css_class("card")
        tr_head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        tr_head.append(Gtk.Label(label="LIVE TRANSCRIPT", xalign=0))
        tr_head.get_last_child().add_css_class("heading")
        tr_card.append(tr_head)
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_min_content_height(150)
        self.transcript = Gtk.Label(label="")
        self.transcript.add_css_class("transcript")
        self.transcript.set_wrap(True)
        self.transcript.set_selectable(True)
        self.transcript.set_xalign(0)
        self.transcript.set_yalign(0)
        scroll.set_child(self.transcript)
        tr_card.append(scroll)
        self.transcript_hint = Gtk.Label(
            label="Press the hotkey and speak - words appear here while you talk."
        )
        self.transcript_hint.add_css_class("hint")
        self.transcript_hint.set_xalign(0)
        tr_card.append(self.transcript_hint)
        root.append(tr_card)

        last_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        last_card.add_css_class("card")
        last_head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        last_head.append(Gtk.Label(label="LAST DICTATION", xalign=0))
        last_head.get_last_child().add_css_class("heading")
        last_card.append(last_head)
        self.last_label = Gtk.Label(label="Nothing yet - the newest dictation always replaces the previous one.")
        self.last_label.add_css_class("last-text")
        self.last_label.set_wrap(True)
        self.last_label.set_selectable(True)
        self.last_label.set_xalign(0)
        self.last_label.set_yalign(0)

        last_scroll = Gtk.ScrolledWindow()
        last_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        last_scroll.set_propagate_natural_height(True)
        last_scroll.set_min_content_height(60)
        last_scroll.set_max_content_height(150)
        last_scroll.set_child(self.last_label)
        last_card.append(last_scroll)
        self.copy_btn = Gtk.Button()
        self.copy_btn.set_child(self._icon_label("edit-paste-symbolic", "Copy again"))
        self.copy_btn.set_sensitive(False)
        self.copy_btn.connect("clicked", self._on_copy_again)
        last_card.append(self.copy_btn)
        root.append(last_card)

        self.feedback = Gtk.Label(label="")
        self.feedback.set_xalign(0)
        root.append(self.feedback)

        self.toggle_btn = Gtk.Button()
        self.toggle_btn.set_child(self._icon_label("audio-input-microphone-symbolic", "Start dictation"))
        self.toggle_btn.add_css_class("toggle-btn")
        self.toggle_btn.connect("clicked", self._on_toggle_clicked)
        root.append(self.toggle_btn)

        self.statusbar = Gtk.Label(label="")
        self.statusbar.add_css_class("statusbar")
        self.statusbar.set_xalign(0)
        root.append(self.statusbar)

        self._update_statusbar()
        self._sync_anim_style()
        return win

    def _build_menu(self) -> Gtk.Popover:
        pop = Gtk.Popover()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.set_margin_top(8)
        box.set_margin_bottom(8)
        box.set_margin_start(8)
        box.set_margin_end(8)

        def item(label, icon, cb):
            b = Gtk.Button()
            b.set_child(self._icon_label(icon, label))
            b.add_css_class("flat")

            def _go(_w, *_):
                try:
                    cb()
                except Exception:
                    pass
                pop.popdown()
                return False

            b.connect("clicked", _go)
            box.append(b)

        item("Model Manager", "folder-download-symbolic", self._on_open_models)
        item("Settings", "preferences-system-symbolic", self._on_open_settings)
        item("About", "help-about-symbolic", self._on_open_about)
        sep = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        box.append(sep)
        item("Quit", "window-close-symbolic", lambda *_: self._quit())
        pop.set_child(box)
        return pop

    @staticmethod
    def _dark_titlebar(win: Gtk.Window, title: str) -> None:
        hb = Gtk.HeaderBar()
        lbl = Gtk.Label(label=title)
        lbl.add_css_class("state-label")
        hb.set_title_widget(lbl)
        win.set_titlebar(hb)

    def _apply_about_style(self) -> None:
        if getattr(self, "_about_css_done", False):
            return
        self._about_css_done = True
        style = (
            ".vc-title { color: #f0f0f6; font-size: 21px; font-weight: 700; }\n"
            ".vc-author { color: #b6b6c0; font-size: 14px; font-weight: 600; }\n"
            ".vc-desc { color: #d6d6de; font-size: 14.5px; }\n"
            ".vc-brand image { color: #e6e6ee; }\n"
        )
        prov = Gtk.CssProvider()
        try:
            prov.load_from_data(style)
        except TypeError:
            prov.load_from_data(style.encode("utf-8"))
        disp = Gdk.Display.get_default()
        if disp is not None:
            Gtk.StyleContext.add_provider_for_display(
                disp, prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )

    def _on_open_about(self, *_):
        self._apply_about_style()
        if getattr(self, "_about_window", None) is not None:
            self._about_window.present()
            return
        win = Gtk.Window(title="About VoiceClip")
        win.add_css_class("dlg")
        self._dark_titlebar(win, "About VoiceClip")
        self._fit_to_main(win)

        def on_close(_w):
            self._about_window = None
            return False

        win.connect("close-request", on_close)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        box.set_margin_top(30)
        box.set_margin_bottom(24)
        box.set_margin_start(28)
        box.set_margin_end(28)
        box.set_halign(Gtk.Align.CENTER)
        box.set_valign(Gtk.Align.CENTER)

        logo = Gtk.Image.new_from_file(str(PROJECT_ROOT / "assets" / "logo-128.png"))
        logo.set_pixel_size(96)
        logo.set_halign(Gtk.Align.CENTER)
        box.append(logo)

        name = Gtk.Label(label=f"{APP_TITLE} {VERSION_LABEL}")
        name.add_css_class("vc-title")
        name.set_halign(Gtk.Align.CENTER)
        name.set_wrap(True)
        box.append(name)

        desc = Gtk.Label(
            label="Streaming speech-to-text dictation for Linux. "
            "Press a hotkey, speak, and the text lands in your clipboard "
            "while you talk."
        )
        desc.add_css_class("vc-desc")
        desc.set_wrap(True)
        desc.set_justify(Gtk.Justification.CENTER)
        desc.set_halign(Gtk.Align.CENTER)
        box.append(desc)

        author_label = Gtk.Label(label=f"Built by {PROJECT_AUTHOR}")
        author_label.add_css_class("vc-author")
        author_label.set_halign(Gtk.Align.CENTER)
        author_label.set_wrap(True)
        box.append(author_label)

        tagline = Gtk.Label(
            label="Small, privacy-first tools that run entirely on your machine."
        )
        tagline.add_css_class("vc-desc")
        tagline.set_wrap(True)
        tagline.set_justify(Gtk.Justification.CENTER)
        tagline.set_halign(Gtk.Align.CENTER)
        box.append(tagline)

        # Feedback links - only rendered when the packaged build injected them.
        if PROJECT_GITHUB_URL or PROJECT_X_URL:
            fb_head = Gtk.Label(label="FEEDBACK")
            fb_head.add_css_class("heading")
            fb_head.set_halign(Gtk.Align.CENTER)
            box.append(fb_head)
            links = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=28)
            links.set_valign(Gtk.Align.CENTER)
            links.set_halign(Gtk.Align.CENTER)
            if PROJECT_GITHUB_URL:
                links.append(self._brand_icon_link(
                    PROJECT_GITHUB_URL, "GitHub - feedback & source"))
            if PROJECT_X_URL:
                links.append(self._brand_icon_link(
                    PROJECT_X_URL, "X - feedback & updates"))
            box.append(links)

        close = Gtk.Button(label="Close")
        close.set_halign(Gtk.Align.CENTER)
        close.connect("clicked", lambda *_: win.close())
        box.append(close)

        win.set_child(box)
        self._about_window = win
        win.present()
        self._place_over_main(win)

    def _brand_icon_link(self, uri: str, tooltip: str) -> Gtk.Button:
        btn = Gtk.Button()
        img = self._brand_image(uri)
        img.set_pixel_size(30)
        btn.set_child(img)
        btn.add_css_class("brand-link")
        btn.set_tooltip_text(tooltip)
        btn.connect("clicked", lambda *_: self._open_uri(uri))
        return btn

    def _brand_image(self, uri: str) -> Gtk.Image:
        # Prefer the baked opaque-brand PNGs (true colors, not treated as symbolic,
        # so GTK's CSS `color` recolor cannot tint them). Fall back to SVG/PNG.
        slug = "github" if "github" in (uri or "") else "x"
        for name in (f"{slug}_dark.png", f"{slug}.png", f"{slug}.svg"):
            path = PROJECT_ROOT / "assets" / "brand" / name
            try:
                return Gtk.Image.new_from_file(str(path))
            except Exception:
                continue
        return Gtk.Image.new_from_icon_name("web-browser-symbolic")

    @staticmethod
    def _icon_label(icon: str, text: str) -> Gtk.Box:
        b = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        img = Gtk.Image.new_from_icon_name(icon)
        img.set_pixel_size(16)
        b.append(img)
        b.append(Gtk.Label(label=text, xalign=0))
        return b

    @staticmethod
    def _logo_path() -> Path:
        # Header shows this at 28 px: the near-1:1 32 px artwork stays crisp,
        # while scaling the 128 px source down aliases at small sizes.
        for name in ("logo-32.png", "logo-128.png", "logo.png"):
            p = PROJECT_ROOT / "assets" / name
            if p.is_file():
                return p
        return PROJECT_ROOT / "assets" / "logo-32.png"

    def _rebuild_dropdown(self) -> None:
        self._refreshing_dropdown = True
        try:
            models = catalog.installed_models()
            self._model_ids = [m.id for m in models]
            names = [m.name for m in models]
            if not names:
                names = ["No models installed"]
            dd = Gtk.DropDown.new_from_strings(names)
            dd.set_sensitive(
                self.controller.state in (STATE_IDLE,) and len(models) > 1
            )
            try:
                idx = self._model_ids.index(self.controller.model_id)
            except ValueError:
                idx = 0
            dd.set_selected(idx)
            dd.connect("notify::selected", self._on_model_selected)
            if self.model_dropdown is not None and self.window is not None:
                header = self.window.get_titlebar()
                header.remove(self.model_dropdown)
                header.pack_end(dd)
            self.model_dropdown = dd
        finally:
            self._refreshing_dropdown = False

    def _on_model_selected(self, dd, _pspec) -> None:
        if self._refreshing_dropdown:
            return
        idx = dd.get_selected()
        if 0 <= idx < len(self._model_ids):
            model_id = self._model_ids[idx]
            if model_id != self.controller.model_id:

                self.cfg["model_id"] = model_id
                config.save(self.cfg)
                self.controller.load_model(model_id)

    def _on_open_models(self, *_):
        if self._model_window is None:
            self._model_window = self._build_model_window()
            self._model_window.connect(
                "close-request", lambda w: self._forget("model")
            )
        self._model_window.present()
        self._place_over_main(self._model_window)

        self._rebuild_model_rows()

    def _on_open_settings(self, *_):
        if self._settings_window is None:
            self._settings_window = self._build_settings_window()
            self._settings_window.connect(
                "close-request", lambda w: self._forget("settings")
            )
        self._settings_window.present()
        self._place_over_main(self._settings_window)
        # Drop focus straight into the hotkey recorder so the user can press
        # the wanted combination right away.
        if getattr(self, "hk_entry", None) is not None:
            self.hk_entry.grab_focus()

    def _forget(self, which: str) -> bool:
        if which == "model":
            self._model_window = None
        else:
            self._settings_window = None
        return False

    def _show_feedback(self, text: str, ok: bool = True) -> None:
        self.feedback.set_text(text)
        self.feedback.remove_css_class("error-label")
        self.feedback.remove_css_class("ok-label")
        self.feedback.add_css_class("ok-label" if ok else "error-label")
        if self._msg_source:
            GLib.source_remove(self._msg_source)
        self._msg_source = GLib.timeout_add(5000, self._clear_feedback)

    def _clear_feedback(self) -> bool:
        self.feedback.set_text("")
        self._msg_source = 0
        return False

    def _update_statusbar(self) -> None:
        info = catalog.get(self.controller.model_id)
        name = info.name if info else self.controller.model_id
        self.statusbar.set_text(f"Model: {name}   |   {APP_TITLE} {VERSION_LABEL}")

    def _on_toggle_clicked(self, *_):
        self.controller.toggle()

    def _on_copy_again(self, *_):
        from . import clipboard

        def work():
            ok = clipboard.set_text(self.last_text)
            self._emit({"type": "clipboard", "copied": ok, "text": self.last_text})

        import threading

        threading.Thread(target=work, daemon=True).start()

    def _dispatch(self, event: dict) -> bool:
        etype = event.get("type")
        if etype == "state":
            self._apply_state(
                event.get("state"), event.get("offloaded", False)
            )
        elif etype == "spectrum":
            bands = event.get("bands")
            if bands:

                if self.window is not None:
                    self.waveform.set_bands(bands)
                if self.popup:
                    self.popup.set_bands(bands)
        elif etype == "partial":
            shown = textpost.normalize(event.get("text", ""), finalize=False)
            self.transcript.set_text(shown)
            if self.popup:
                self.popup.update_partial(shown)
        elif etype == "final":
            raw = event.get("text", "")
            voiced = event.get("voiced", True)
            norm = textpost.normalize(raw, finalize=False) if voiced else ""
            if norm:

                norm = punctuator.punctuate(norm)
                if norm and norm[-1] not in ".?!\"')":
                    norm += "?" if textpost.is_question(norm) else "."
            self.transcript.set_text(norm)
            self.waveform.stop()
            if norm and voiced:
                self.last_text = norm
                self.last_label.set_text(self.last_text)
                self.copy_btn.set_sensitive(True)
                self.controller.publish_final(self.last_text)
                if self.popup:
                    self.popup.show_result(norm[:220], "")
            else:
                self._show_feedback("No speech detected", ok=False)
                if self.popup:
                    self.popup.show_result("", "No speech detected", hide_after_ms=1600)
        elif etype == "clipboard":
            notice = ""
            if event.get("text") and event.get("copied"):
                self._show_feedback("Copied to clipboard", ok=True)
                notice = "Copied to clipboard"
            elif event.get("text"):
                self._show_feedback("Clipboard unavailable - text kept above", ok=False)
                notice = "Clipboard unavailable"
            if notice and self.popup and self.popup.get_visible():
                self.popup.notice.set_text(notice)
        elif etype == "error":
            self._show_feedback(event.get("message", "Unknown error"), ok=False)
        elif etype == "status":
            self._show_feedback(event.get("message", ""), ok=True)
        elif etype == "punct":
            ok = bool(event.get("ok"))
            self._show_feedback(event.get("message", ""), ok=ok)
        elif etype == "hotkey":
            self._apply_hotkey(event)
        elif etype == "indicator":
            self._show_feedback(event.get("message", ""), ok=bool(event.get("ok")))
        elif etype == "model_loaded":
            self._update_statusbar()
            self._rebuild_dropdown()
            self._rebuild_model_rows()
            if self.pending_record:
                self.pending_record = False
                GLib.idle_add(self.controller.start)
        return False

    def _apply_state(self, state: str | None, offloaded: bool = False) -> None:
        if self.indicator is not None:
            self.indicator.set_recording(state == STATE_RECORDING)
        if state == STATE_RECORDING:
            self.state_label.set_text("Listening...")
            self.state_icon.set_from_icon_name("media-record-symbolic")
            self.toggle_btn.set_child(self._icon_label("media-playback-stop-symbolic", "Stop dictation"))
            self.toggle_btn.remove_css_class("toggle-btn")
            self.toggle_btn.add_css_class("toggle-rec")
            self.transcript.set_text("")
            self.transcript_hint.set_text("Speak naturally - press the hotkey again to finish.")
            if self.popup:
                self.popup.show_listening()
        elif state == STATE_FINISHING:
            self.state_label.set_text("Finishing...")
            self.state_icon.set_from_icon_name("media-playback-stop-symbolic")
        elif state == STATE_LOADING:
            self.state_label.set_text("Loading model...")
            self.state_icon.set_from_icon_name("view-refresh-symbolic")
            self.toggle_btn.set_sensitive(False)
        else:
            self.state_label.set_text("Ready")
            self.state_icon.set_from_icon_name("audio-input-microphone-symbolic")
            self.toggle_btn.set_child(
                self._icon_label("audio-input-microphone-symbolic", "Start dictation")
            )
            self.toggle_btn.remove_css_class("toggle-rec")
            self.toggle_btn.add_css_class("toggle-btn")
            self.toggle_btn.set_sensitive(True)
            self.waveform.stop()
            if self.popup:
                self.popup.dismiss()
            if offloaded:
                self.transcript_hint.set_text(
                    "Model unloaded to free RAM - press the hotkey to start."
                )
            else:
                self.transcript_hint.set_text(
                    "Press the hotkey and speak - words appear here while you talk."
                )
        if self.model_dropdown is not None:
            self.model_dropdown.set_sensitive(
                state == STATE_IDLE and len(self._model_ids) > 1
            )

    def _apply_hotkey(self, event: dict) -> None:
        accel = self.cfg.get("hotkey", config.DEFAULT_HOTKEY)
        label = config.format_hotkey(accel)
        backend = event.get("backend")
        if backend == "none":
            self.hotkey_label.set_text(f"Global hotkey: {label} (not bound) - {event.get('message', '')}")
        else:
            # Show which backend bound it (portal / gnome / x11 / evdev) so
            # cross-distro support is visible and debuggable in Settings.
            via = f" \u00b7 {backend}" if backend and backend != "none" else ""
            self.hotkey_label.set_text(f"Global hotkey: {label}{via}")
        self._update_statusbar()

    def _build_model_window(self) -> Gtk.Window:
        win = Gtk.Window(title="Model Manager")
        win.add_css_class("dlg")
        self._dark_titlebar(win, "Model Manager")
        self._fit_to_main(win)

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        outer.set_margin_top(16)
        outer.set_margin_bottom(16)
        outer.set_margin_start(16)
        outer.set_margin_end(16)

        head = Gtk.Label(
            label="Pick a model: compare size, speed and accuracy, then download what you need.",
            xalign=0,
        )
        head.add_css_class("hint")
        outer.append(head)

        hf_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        hf_card.add_css_class("card")
        hf_head = Gtk.Label(label="ADD MODEL FROM HUGGING FACE", xalign=0)
        hf_head.add_css_class("heading")
        hf_card.append(hf_head)
        hf_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.hf_entry = Gtk.Entry()
        self.hf_entry.set_placeholder_text(
            "Paste a huggingface.co model link (sherpa-onnx format)"
        )
        self.hf_entry.set_hexpand(True)
        self.hf_entry.add_css_class("entry")
        hf_row.append(self.hf_entry)
        hf_btn = Gtk.Button(label="Install")
        hf_btn.connect("clicked", self._on_hf_install)
        hf_row.append(hf_btn)
        hf_card.append(hf_row)
        self.hf_status = Gtk.Label(label="", xalign=0)
        self.hf_status.add_css_class("hint")
        hf_card.append(self.hf_status)
        outer.append(hf_card)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        listbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        scroll.set_child(listbox)
        scroll.set_vexpand(True)
        outer.append(scroll)
        self._model_rows_box = listbox

        close = Gtk.Button(label="Close")
        close.set_halign(Gtk.Align.END)
        close.connect("clicked", lambda *_: win.close())
        outer.append(close)

        win.set_child(outer)
        self._rebuild_model_rows()
        return win

    def _rebuild_model_rows(self) -> None:
        box = getattr(self, "_model_rows_box", None)
        if box is None:
            return
        while child := box.get_first_child():
            box.remove(child)
        for info in catalog.all_models():
            box.append(self._build_model_row(info))

    def _on_hf_install(self, *_):
        url = (self.hf_entry.get_text() or "").strip()
        if not url:
            self.hf_status.set_text("Paste a model link first.")
            return
        self.hf_entry.set_sensitive(False)
        self.hf_status.add_css_class("hint")
        self.hf_status.remove_css_class("error-label")
        self.hf_status.set_text("Checking repository...")

        def progress(fname, received, total):
            def ui():
                if fname == "done":
                    return False
                if total:
                    self.hf_status.set_text(
                        f"{fname} - {int(received / total * 100)}%"
                    )
                else:
                    self.hf_status.set_text(f"{fname} - {received // 1024} KB")
                return False

            GLib.idle_add(ui)

        def done(ok, message):
            def ui():
                self.hf_entry.set_sensitive(True)
                self.hf_status.remove_css_class("hint")
                self.hf_status.add_css_class("ok-label" if ok else "error-label")
                self.hf_status.set_text(message)
                if ok:
                    self.hf_entry.set_text("")
                    self._rebuild_model_rows()
                    self._rebuild_dropdown()
                    self._show_feedback(message, ok=True)
                return False

            GLib.idle_add(ui)

        catalog.fetch_custom(url, progress_cb=progress, done_cb=done)

    def _build_model_row(self, info) -> Gtk.Widget:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        card.add_css_class("card")
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)

        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        vbox.set_hexpand(True)
        name = Gtk.Label(label=info.name, xalign=0)
        name.add_css_class("model-row-name")

        name.set_ellipsize(Pango.EllipsizeMode.END)
        name.set_max_width_chars(34)
        vbox.append(name)
        installed = catalog.is_installed(info.id)
        active = info.id == self.controller.model_id
        if active:
            card.add_css_class("card-active")
            status = "In use"
        elif installed:
            status = "Installed"
        else:
            status = "Not installed"
        sub_text = f"{info.size}  |  {info.language}  |  {status}"
        sub = Gtk.Label(label=sub_text, xalign=0)
        sub.add_css_class("model-row-sub")

        sub.set_ellipsize(Pango.EllipsizeMode.END)
        sub.set_max_width_chars(46)
        vbox.append(sub)
        if getattr(info, "notes", ""):
            notes = Gtk.Label(label=info.notes, xalign=0)
            notes.add_css_class("model-row-sub")
            notes.set_ellipsize(Pango.EllipsizeMode.END)
            notes.set_max_width_chars(52)
            vbox.append(notes)
        row.append(vbox)
        row.set_hexpand(True)

        suffix = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        suffix.set_valign(Gtk.Align.CENTER)

        if not installed:
            btn = Gtk.Button(label="Install")
            btn.connect("clicked", self._on_install_clicked, info.id, card)
            suffix.append(btn)
        elif not active:
            btn = Gtk.Button(label="Use")
            btn.add_css_class("suggested-action")
            btn.connect("clicked", self._on_use_clicked, info.id)
            suffix.append(btn)
        else:
            lbl = Gtk.Label(label="Active")
            lbl.add_css_class("ok-label")
            suffix.append(lbl)
            if not info.bundled:
                rm = Gtk.Button(label="Remove")
                rm.connect("clicked", self._on_remove_clicked, info.id)
                suffix.append(rm)
        if installed and not active and not info.bundled:
            rm = Gtk.Button(label="Remove")
            rm.connect("clicked", self._on_remove_clicked, info.id)
            suffix.append(rm)

        row.append(suffix)
        card.append(row)
        return card

    def _on_install_clicked(self, btn, model_id: str, card: Gtk.Widget):
        row = card.get_first_child()

        children = []
        child = row.get_first_child()
        while child:
            children.append(child)
            child = child.get_next_sibling()
        suffix = children[-1]
        row.remove(suffix)
        prog_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        bar = Gtk.ProgressBar()
        bar.set_size_request(160, -1)
        txt = Gtk.Label(label="Starting download...")
        txt.add_css_class("model-row-sub")
        prog_box.append(bar)
        prog_box.append(txt)
        prog_box.set_valign(Gtk.Align.CENTER)
        row.append(prog_box)

        def progress(fname, received, total):
            def ui():
                if total:
                    frac = min(received / total, 1.0)
                    bar.set_fraction(frac)
                    if fname != "done":
                        txt.set_text(f"{fname} - {int(frac * 100)}%")
                return False

            GLib.idle_add(ui)

        def done(ok, message):
            def ui():
                self._rebuild_model_rows()
                if ok:
                    self._show_feedback(message, ok=True)
                    self._rebuild_dropdown()
                else:
                    self._show_feedback(message, ok=False)
                return False

            GLib.idle_add(ui)

        catalog.download_model(model_id, progress_cb=progress, done_cb=done)

    def _on_use_clicked(self, btn, model_id: str):
        self.cfg["model_id"] = model_id
        config.save(self.cfg)
        self.controller.load_model(model_id)

        self._rebuild_model_rows()
        self._show_feedback("Switching model...", ok=True)

    def _on_remove_clicked(self, btn, model_id: str):
        if model_id == self.controller.model_id:
            self._show_feedback("Switch to another model before removing this one", ok=False)
            return
        ok, msg = catalog.remove_model(model_id)
        self._rebuild_model_rows()
        self._rebuild_dropdown()
        self._show_feedback(msg, ok=ok)

    def _build_settings_window(self) -> Gtk.Window:
        win = Gtk.Window(title="Settings")
        win.add_css_class("dlg")
        self._dark_titlebar(win, "Settings")
        self._fit_to_main(win)

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        outer.set_margin_top(18)
        outer.set_margin_bottom(18)
        outer.set_margin_start(18)
        outer.set_margin_end(18)

        hk_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        hk_card.add_css_class("card")
        hk_head = Gtk.Label(label="GLOBAL HOTKEY", xalign=0)
        hk_head.add_css_class("heading")
        hk_card.append(hk_head)
        hk_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.hk_entry = Gtk.Entry()
        # Key recorder, not a text box: the field cannot be typed into; pressing
        # a real key combination while it is focused captures and shows it.
        self.hk_entry.set_editable(False)
        self.hk_entry.set_text(config.format_hotkey(
            self.cfg.get("hotkey", config.DEFAULT_HOTKEY)))
        self._hk_accel = self.cfg.get("hotkey", config.DEFAULT_HOTKEY)
        self.hk_entry.set_hexpand(True)
        self.hk_entry.add_css_class("entry")
        try:
            self.hk_entry.set_icon_from_icon_name(
                Gtk.EntryIconPosition.PRIMARY, "input-keyboard-symbolic")
            self.hk_entry.set_icon_tooltip_text(
                "Click here, then press the key combination you want")
        except Exception:
            pass
        hk_keys = Gtk.EventControllerKey()
        hk_keys.connect("key-pressed", self._on_hk_key)
        self.hk_entry.add_controller(hk_keys)
        hk_row.append(self.hk_entry)
        apply_btn = Gtk.Button(label="Apply")
        apply_btn.connect("clicked", self._on_apply_hotkey)
        hk_row.append(apply_btn)
        hk_card.append(hk_row)
        # Transient capture feedback only - empty (invisible) until the user
        # presses keys in the field.
        self.hk_status = Gtk.Label(label="", xalign=0)
        self.hk_status.add_css_class("hint")
        hk_card.append(self.hk_status)
        outer.append(hk_card)

        cb_card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        cb_card.add_css_class("card")
        cb_lbl = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        t = Gtk.Label(label="Copy result to clipboard", xalign=0)
        t.add_css_class("model-row-name")
        s = Gtk.Label(label="Each new dictation replaces the previous clipboard text.", xalign=0)
        s.add_css_class("model-row-sub")
        cb_lbl.append(t)
        cb_lbl.append(s)
        cb_lbl.set_hexpand(True)
        cb_card.append(cb_lbl)
        self.cb_switch = Gtk.Switch()
        self.cb_switch.set_active(bool(self.cfg.get("copy_to_clipboard", True)))
        self.cb_switch.connect("notify::active", self._on_copy_switch)
        cb_card.append(self.cb_switch)
        outer.append(cb_card)

        lang_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        lang_card.add_css_class("card")
        lang_head = Gtk.Label(label="LANGUAGE", xalign=0)
        lang_head.add_css_class("heading")
        lang_card.append(lang_head)
        lang_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        lang_row.set_margin_top(4)
        self.lang_options = self._language_options()
        self.lang_dd = Gtk.DropDown.new_from_strings(
            [label for _val, label in self.lang_options]
        )
        cur_lang = str(self.cfg.get("language", "auto"))
        lang_idx = next(
            (i for i, (val, _l) in enumerate(self.lang_options) if val == cur_lang), 0
        )
        self.lang_dd.set_selected(lang_idx)
        self.lang_dd.set_hexpand(True)
        self.lang_dd.connect("notify::selected", self._on_language_selected)
        lang_row.append(self.lang_dd)
        lang_card.append(lang_row)
        lang_hint = Gtk.Label(
            label="Pinning a language forces transcription into that language's "
            "script, so Whisper and Parakeet can't drift into random alphabets. "
            "Auto detects the language and keeps it stable for the whole dictation."
        )
        lang_hint.add_css_class("hint")
        lang_hint.set_wrap(True)
        lang_card.append(lang_hint)
        outer.append(lang_card)

        off_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        off_card.add_css_class("card")
        off_head = Gtk.Label(label="AUTO-OFFLOAD MODEL", xalign=0)
        off_head.add_css_class("heading")
        off_card.append(off_head)
        off_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        off_row.set_margin_top(4)
        self.timeout_options = self._timeout_options()
        self.timeout_dd = Gtk.DropDown.new_from_strings(
            [label for _v, label in self.timeout_options]
        )
        cur_timeout = str(self.cfg.get("model_idle_timeout", "0"))
        timeout_idx = next(
            (
                i
                for i, (val, _l) in enumerate(self.timeout_options)
                if val == cur_timeout
            ),
            0,
        )
        self.timeout_dd.set_selected(timeout_idx)
        self.timeout_dd.set_hexpand(True)
        self.timeout_dd.connect("notify::selected", self._on_timeout_selected)
        off_row.append(self.timeout_dd)
        off_card.append(off_row)
        off_hint = Gtk.Label(
            label="After the model has been idle for this long it unloads "
            "itself from RAM. Pressing the hotkey or clicking reloads it."
        )
        off_hint.add_css_class("hint")
        off_hint.set_wrap(True)
        off_card.append(off_hint)
        outer.append(off_card)

        punct_card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        punct_card.add_css_class("card")
        punct_lbl = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        pt = Gtk.Label(label="Add punctuation automatically", xalign=0)
        pt.add_css_class("model-row-name")
        ps = Gtk.Label(
            label="Restores commas, full stops and question marks on the final "
            "text (downloads a one-time 294 MB model).",
            xalign=0,
        )
        ps.add_css_class("model-row-sub")
        ps.set_wrap(True)
        punct_lbl.append(pt)
        punct_lbl.append(ps)
        punct_lbl.set_hexpand(True)
        punct_card.append(punct_lbl)
        self.punct_switch = Gtk.Switch()
        self.punct_switch.set_active(bool(self.cfg.get("punctuation", True)))
        self.punct_switch.connect("notify::active", self._on_punct_switch)
        punct_card.append(self.punct_switch)
        outer.append(punct_card)

        anim_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        anim_card.add_css_class("card")
        anim_head = Gtk.Label(label="LISTENING ANIMATION", xalign=0)
        anim_head.add_css_class("heading")
        anim_card.append(anim_head)
        anim_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        anim_row.set_margin_top(4)
        self.anim_labels = [v[0] for v in config.ANIM_STYLES.values()]
        self.anim_dd = Gtk.DropDown.new_from_strings(self.anim_labels)
        cur_anim = str(self.cfg.get("anim_style", "aurora"))
        anim_idx = next(
            (i for i, k in enumerate(config.ANIM_STYLES.keys()) if k == cur_anim), 0
        )
        self.anim_dd.set_selected(anim_idx)
        self.anim_dd.set_hexpand(True)
        self.anim_dd.connect("notify::selected", self._on_anim_style_selected)
        anim_row.append(self.anim_dd)
        anim_card.append(anim_row)
        anim_hint = Gtk.Label(
            label="Pick how the listening bar looks. Aurora cycles through a "
            "smooth RGB sweep; the rest are solid colors.",
            xalign=0,
        )
        anim_hint.add_css_class("hint")
        anim_hint.set_wrap(True)
        anim_card.append(anim_hint)
        outer.append(anim_card)

        close = Gtk.Button(label="Close")
        close.set_halign(Gtk.Align.END)
        close.connect("clicked", lambda *_: win.close())
        outer.append(close)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_child(outer)
        win.set_child(scroll)
        return win

    def _timeout_options(self) -> list[tuple[str, str]]:
        return [
            ("0", "Off (keep model loaded)"),
            ("5", "5 minutes"),
            ("10", "10 minutes"),
            ("30", "30 minutes"),
        ]

    def _on_timeout_selected(self, dd, _pspec) -> None:
        idx = dd.get_selected()
        if not (0 <= idx < len(self.timeout_options)):
            return
        value = self.timeout_options[idx][0]
        self.cfg["model_idle_timeout"] = int(value)
        config.save(self.cfg)
        ctrl = self.controller
        timeout = int(value)
        if (
            timeout > 0
            and ctrl.model_loaded
            and ctrl.idle_seconds >= timeout * 60
        ):
            ctrl.offload_model()
        self._show_feedback(
            f"Auto-offload set to {self.timeout_options[idx][1]}", ok=True
        )

    def _check_model_idle(self) -> bool:
        timeout = int(self.cfg.get("model_idle_timeout", 0) or 0)
        if timeout <= 0:
            return True
        ctrl = self.controller
        if not ctrl.model_loaded or ctrl.state != STATE_IDLE:
            return True
        if ctrl.idle_seconds >= timeout * 60:
            ctrl.offload_model()
            self._show_feedback("Model offloaded - freed RAM", ok=True)
        return True

    def _language_options(self) -> list[tuple[str, str]]:
        seen: dict[str, str] = {}
        for m in catalog.CATALOG:
            for part in m.language.split(" + "):
                key = part.strip().lower()
                if key and key not in seen:
                    seen[key] = part.strip()
        options = [("auto", "Auto (use selected model)")]
        options += [(k, v) for k, v in seen.items()]
        return options

    def _on_language_selected(self, dd, _pspec) -> None:
        if getattr(self, "_refreshing_lang", False):
            return
        idx = dd.get_selected()
        if not (0 <= idx < len(self.lang_options)):
            return
        value = self.lang_options[idx][0]
        self.cfg["language"] = value
        config.save(self.cfg)
        try:
            # Apply the pin live: whisper honours it on the next decode (no
            # reload), parakeet/whisper get script-filtered output. Also clears
            # any in-session language lock so the new choice starts clean.
            self.controller.set_language(value)
        except Exception:
            pass
        if value == "auto":
            self._show_feedback("Language set to Auto", ok=True)
            return

        label = self.lang_options[idx][1]
        cur = catalog.get(self.controller.model_id)
        cur_lang = ((cur.language if cur else "") + " " + (cur.name if cur else "")).lower()
        if value in cur_lang:

            self._show_feedback(f"Language: {label} ({cur.name})", ok=True)
            return
        match = next(
            (
                m
                for m in catalog.installed_models()
                if value in m.language.lower()
                or value in m.name.lower()
            ),
            None,
        )
        if match is None:
            self._show_feedback(
                f"No {label} model installed - get one in Model Manager", ok=False
            )
            return
        if match.id != self.controller.model_id:
            self.cfg["model_id"] = match.id
            config.save(self.cfg)
            self.controller.load_model(match.id)
        self._show_feedback(f"Language: {label} ({match.name})", ok=True)

    def _on_punct_switch(self, switch, _pspec) -> None:
        on = switch.get_active()
        self.cfg["punctuation"] = on
        config.save(self.cfg)
        punctuator.configure(on)
        if on:
            punctuator.ensure_ready(
                done_cb=lambda ok, msg: self._emit(
                    {"type": "punct", "ok": ok, "message": msg}
                )
            )
            self._show_feedback("Punctuation on", ok=True)
        else:
            self._show_feedback("Punctuation off", ok=True)

    def _sync_anim_style(self) -> None:
        cur = str(self.cfg.get("anim_style", "aurora"))
        if getattr(self, "waveform", None) is not None:
            self.waveform.set_style(cur)
        if getattr(self, "popup", None) is not None:
            self.popup.refresh_style()

    def _on_anim_style_selected(self, dd, _pspec) -> None:
        idx = dd.get_selected()
        keys = list(config.ANIM_STYLES.keys())
        if not (0 <= idx < len(keys)):
            return
        self.cfg["anim_style"] = keys[idx]
        config.save(self.cfg)
        self._sync_anim_style()
        label = config.ANIM_STYLES[keys[idx]][0]
        self._show_feedback(f"Animation: {label}", ok=True)

    def _on_hk_key(self, _ctrl, keyval, _code, state):
        """Capture an actual key combination in the hotkey field (no typing)."""
        if keyval in _MODIFIER_KEYVALS:
            return True  # hold modifiers; wait for the real key
        mods = state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK
                        | Gdk.ModifierType.SHIFT_MASK | Gdk.ModifierType.SUPER_MASK)
        if not mods:
            # A bare key as a global hotkey would hijack normal typing.
            self.hk_status.set_text(
                "Add a modifier: hold Ctrl, Alt, Shift or Super with a key")
            return True
        name = Gdk.keyval_name(keyval) or ""
        if len(name) == 1:
            name = name.lower()  # GTK accelerators use lowercase letters
        accel = ""
        if mods & Gdk.ModifierType.CONTROL_MASK:
            accel += "<Control>"
        if mods & Gdk.ModifierType.ALT_MASK:
            accel += "<Alt>"
        if mods & Gdk.ModifierType.SHIFT_MASK:
            accel += "<Shift>"
        if mods & Gdk.ModifierType.SUPER_MASK:
            accel += "<Super>"
        accel += name
        self._hk_accel = accel
        shown = config.format_hotkey(accel)
        self.hk_entry.set_text(shown)
        self.hk_status.set_text(f"{shown} - press Apply to save")
        return True  # consumed: the pressed keys do nothing else

    def _on_apply_hotkey(self, btn):
        accel = self._hk_accel or config.parse_hotkey(self.hk_entry.get_text())
        if not accel:
            self.hk_status.set_text(
                "Press a key combination in the field first")
            return
        self.cfg["hotkey"] = accel
        config.save(self.cfg)
        if self.hotkey:
            self.hotkey.rebind(accel)
        self._hk_accel = accel
        self.hk_entry.set_text(config.format_hotkey(accel))
        self.hk_status.set_text(f"Saved: {config.format_hotkey(accel)}")
        self.hotkey_label.set_text(f"Global hotkey: {config.format_hotkey(accel)}")
        self._show_feedback("Hotkey updated", ok=True)

    def _on_copy_switch(self, switch, _pspec):
        self.cfg["copy_to_clipboard"] = switch.get_active()
        config.save(self.cfg)

    def _on_close_request(self, *_):
        self.window.hide()
        return True
