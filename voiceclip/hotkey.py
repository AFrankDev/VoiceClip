
import asyncio
import glob
import os
import re
import select
import shutil
import struct
import subprocess
import threading
import time

from . import APP_NAME

# Status message shown in Settings once a backend has bound the combo.
BACKEND_MSGS = {
    "portal": "Hotkey active (desktop portal)",
    "gnome": "Hotkey active (GNOME settings)",
    "x11": "Hotkey active (X11 grab)",
    "evdev": "Hotkey active (evdev)",
}


class HotkeyError(RuntimeError):
    """A backend could not bind the combo; the manager tries the next one."""


def _gsettings(args: list[str]) -> str | None:
    try:
        out = subprocess.run(
            ["gsettings", *args],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if out.returncode == 0:
            return out.stdout.strip()
        return None
    except Exception:
        return None

def gsettings_available() -> bool:
    return (
        shutil.which("gsettings") is not None
        and _gsettings(["get", "org.gnome.settings-daemon.plugins.media-keys", "custom-keybindings"])
        is not None
    )

def gsettings_install(trigger: str, command: str) -> bool:
    base = "org.gnome.settings-daemon.plugins.media-keys"
    path = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/voiceclip/"
    current = _gsettings(["get", base, "custom-keybindings"])
    if current is None:
        return False
    try:
        import ast

        entries = ast.literal_eval(current)
        if not isinstance(entries, list):
            entries = []
    except Exception:
        entries = []
    if path not in entries:
        entries.append(path)
        rendered = "[" + ", ".join(f"'{e}'" for e in entries) + "]"
        _gsettings(["set", base, "custom-keybindings", rendered])
    kb = f"{base}.custom-keybinding:{path}"
    ok_name = _gsettings(["set", kb, "name", "VoiceClip dictation"]) is not None
    ok_bind = _gsettings(["set", kb, "binding", trigger]) is not None
    ok_cmd = _gsettings(["set", kb, "command", command]) is not None
    return ok_name and ok_bind and ok_cmd

def gsettings_remove() -> None:
    base = "org.gnome.settings-daemon.plugins.media-keys"
    path = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/voiceclip/"
    current = _gsettings(["get", base, "custom-keybindings"])
    if current is None:
        return
    try:
        import ast

        entries = ast.literal_eval(current)
    except Exception:
        return
    if path in entries:
        entries.remove(path)
        rendered = "[" + ", ".join(f"'{e}'" for e in entries) + "]"
        _gsettings(["set", base, "custom-keybindings", rendered])


# ---------------------------------------------------------------------------
# Session detection and backend ordering
# ---------------------------------------------------------------------------

def session_type() -> str:
    """'x11' or 'wayland' - decides which backends are safe to try.

    The X11 XGrabKey backend must NEVER run on Wayland: XWayland reports the
    grab as successful but hardware keys never reach it (silent failure), so
    an unknown session falls through to DISPLAY/WAYLAND_DISPLAY detection and
    finally to the safe (evdev-capable) order.
    """
    st = (os.environ.get("XDG_SESSION_TYPE") or "").strip().lower()
    if st in ("x11", "wayland"):
        return st
    if os.environ.get("WAYLAND_DISPLAY"):
        return "wayland"
    if os.environ.get("DISPLAY"):
        return "x11"
    return "wayland"


ORDER = {
    "wayland": ("portal", "gnome", "evdev"),
    "x11": ("portal", "gnome", "x11", "evdev"),
}


def _accel_parts(accel: str) -> tuple[set[str], str]:
    """Split a GTK accelerator ("<Control><Alt>space") into
    ({'control','alt','shift','super'}, key-name). Raises HotkeyError."""
    tokens = [
        (a or b).strip()
        for a, b in re.findall(r"<([^>]+)>|([^<+]+)", accel or "")
    ]
    tokens = [t for t in tokens if t]
    if not tokens:
        raise HotkeyError("empty hotkey")
    mod_names = {
        "control": "control", "primary": "control", "alt": "alt",
        "shift": "shift", "super": "super",
    }
    mods: set[str] = set()
    for t in tokens[:-1]:
        m = mod_names.get(t.lower())
        if m is None:
            raise HotkeyError(f"unknown modifier {t!r}")
        mods.add(m)
    return mods, tokens[-1]


class _Backend:
    """One way of binding the global hotkey. start() raises HotkeyError."""

    id = "?"

    def __init__(self, trigger: str, command: str, on_activate=None):
        self.trigger = trigger
        self.command = command
        self.on_activate = on_activate

    def start(self) -> None:
        raise NotImplementedError

    def stop(self) -> None:
        pass


# ---------------------------------------------------------------------------
# Backend 1: freedesktop GlobalShortcuts portal (GNOME, KDE, modern Wayland)
# ---------------------------------------------------------------------------

class _PortalBackend(_Backend):
    id = "portal"

    def __init__(self, trigger, command, on_activate=None):
        super().__init__(trigger, command, on_activate)
        self._loop = None
        self._thread = None
        self._ready = threading.Event()
        self._error: str | None = None
        self._stopping = False

    def start(self) -> None:
        self._ready.clear()
        self._error = None
        self._stopping = False
        self._thread = threading.Thread(target=self._thread_main, daemon=True)
        self._thread.start()
        # Bind is two D-Bus round trips with per-call 5 s timeouts inside;
        # allow a little more overall before declaring the portal dead.
        if not self._ready.wait(timeout=12):
            self.stop()
            raise HotkeyError("portal did not answer in time")
        if self._error:
            err = self._error
            self.stop()
            raise HotkeyError(err)

    def _thread_main(self) -> None:
        try:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            self._loop = loop
            loop.run_until_complete(self._run())
        except Exception as exc:
            if not self._stopping:
                self._error = str(exc) or exc.__class__.__name__
        finally:
            self._ready.set()

    def stop(self) -> None:
        self._stopping = True
        loop = self._loop
        self._loop = None
        if loop is not None:
            try:
                if loop.is_running():
                    loop.call_soon_threadsafe(loop.stop)
            except Exception:
                pass
        t = self._thread
        if t is not None and t.is_alive():
            t.join(timeout=3)
        self._thread = None
        try:
            if loop is not None and not loop.is_closed():
                loop.close()
        except Exception:
            pass

    async def _run(self) -> None:
        from dbus_next import BusType, Message, Variant
        from dbus_next.aio import MessageBus

        bus = await MessageBus(bus_type=BusType.SESSION).connect()

        pending: dict = {}
        futures: dict = {}

        def on_message(msg):
            if msg.message_type.name != "SIGNAL":
                return
            if msg.member == "Response":
                if msg.path in futures:
                    fut = futures.pop(msg.path)
                    if not fut.done():
                        fut.set_result(msg.body)
                else:
                    pending[msg.path] = msg.body
            elif msg.member == "Activated" and self.on_activate is not None:
                try:
                    self.on_activate()
                except Exception:
                    pass

        bus.add_message_handler(on_message)

        async def wait_response(handle: str):
            if handle in pending:
                return pending.pop(handle)
            fut = asyncio.get_running_loop().create_future()
            futures[handle] = fut
            # Timeout: a half-implemented portal must not hang startup forever.
            return await asyncio.wait_for(fut, timeout=5)

        def portal_call(member: str, signature: str, body: list) -> Message:
            return Message(
                destination="org.freedesktop.portal.Desktop",
                path="/org/freedesktop/portal/desktop",
                interface="org.freedesktop.portal.GlobalShortcuts",
                member=member,
                signature=signature,
                body=body,
            )

        async def checked_call(member: str, signature: str, body: list, label: str):
            reply = await asyncio.wait_for(
                bus.call(portal_call(member, signature, body)), timeout=5
            )
            if reply.message_type.name == "ERROR":
                raise RuntimeError(f"{label}: {reply.error_name}")
            return reply.body

        out = await checked_call("CreateSession", "a{sv}", [{}], "CreateSession")
        if isinstance(out, (tuple, list)) and len(out) >= 2:
            session_path, req_path = out[0], out[1]
            resp = await wait_response(req_path)
            if resp[0] != 0:
                raise RuntimeError(f"CreateSession rejected (code {resp[0]})")
        else:
            req_path = out[0]
            resp = await wait_response(req_path)
            if resp[0] != 0:
                raise RuntimeError(f"CreateSession rejected (code {resp[0]})")
            session_path = resp[1].get("session_handle")
            if session_path is None:
                raise RuntimeError("CreateSession returned no session handle")

        shortcuts = [(APP_NAME, {"preferred_trigger": Variant("s", self.trigger)})]
        out2 = await checked_call(
            "BindShortcuts",
            "oa(sa{sv})a{sv}",
            [session_path, shortcuts, {}],
            "BindShortcuts",
        )
        req2 = out2[0] if isinstance(out2, (tuple, list)) else out2
        resp = await wait_response(req2)
        if resp[0] != 0:
            raise RuntimeError(f"BindShortcuts rejected (code {resp[0]})")

        self._ready.set()  # bound OK - report success before blocking
        await asyncio.Event().wait()  # until stop() halts the loop


# ---------------------------------------------------------------------------
# Backend 2: GNOME settings-daemon custom keybinding (persists in system prefs)
# ---------------------------------------------------------------------------

class _GnomeBackend(_Backend):
    id = "gnome"

    def start(self) -> None:
        if not gsettings_available():
            raise HotkeyError("GNOME settings not available")
        if not gsettings_install(self.trigger, self.command):
            raise HotkeyError("could not register the binding")

    # The binding lives in the desktop's settings; leave it in place (same
    # behaviour as 0.0.1 - it survives restarts and is user-editable).


# ---------------------------------------------------------------------------
# Backend 3: X11 root-window grab (any X11 session, no permissions needed)
# ---------------------------------------------------------------------------

class _X11Backend(_Backend):
    id = "x11"

    def start(self) -> None:
        from Xlib import X, XK
        from Xlib import display as XDisplay

        mods, key = _accel_parts(self.trigger)
        try:
            keysym = XK.string_to_keysym(key)
        except Exception:
            keysym = 0
        if not keysym and len(key) == 1:
            try:
                keysym = XK.string_to_keysym(key.lower())
            except Exception:
                keysym = 0
        if not keysym:
            raise HotkeyError(f"unknown key {key!r}")
        d = XDisplay.Display()
        keycode = d.keysym_to_keycode(keysym)
        if not keycode:
            d.close()
            raise HotkeyError(f"key {key!r} not available on this keyboard")
        mask = 0
        if "control" in mods:
            mask |= X.ControlMask
        if "alt" in mods:
            mask |= X.Mod1Mask
        if "shift" in mods:
            mask |= X.ShiftMask
        if "super" in mods:
            mask |= X.Mod4Mask

        # Grab for every CapsLock/NumLock variant; catch BadAccess (another
        # app owns the combo) via a recording error handler + sync.
        # NOTE: python-xlib calls the handler as handler(error, request).
        errors = []
        d.set_error_handler(lambda e, _req=None: errors.append(e))
        root = d.screen().root
        variants = (0, X.LockMask, X.Mod2Mask, X.LockMask | X.Mod2Mask)
        grabbed = []
        for extra in variants:
            try:
                root.grab_key(keycode, mask | extra, True,
                              X.GrabModeAsync, X.GrabModeAsync)
                grabbed.append(mask | extra)
            except Exception:
                pass
        try:
            d.sync()
        except Exception:
            pass
        if any(e.__class__.__name__ == "BadAccess" for e in errors):
            for m in grabbed:
                try:
                    root.ungrab_key(keycode, m)
                except Exception:
                    pass
            try:
                d.flush()
                d.close()
            except Exception:
                pass
            raise HotkeyError("combo already grabbed by another app")

        self._d = d
        self._keycode = keycode
        self._mask = mask
        self._variants = variants
        self._stop_ev = threading.Event()
        self._thread = threading.Thread(target=self._listen, daemon=True)
        self._thread.start()

    def _listen(self) -> None:
        from Xlib import X

        d = self._d
        last = 0.0
        while not self._stop_ev.is_set():
            try:
                # Timeout used only to poll the stop flag; events are drained
                # from the queue below regardless of what select reports (an
                # event can be queued without fresh socket data).
                select.select([d.fileno()], [], [], 0.5)
            except Exception:
                break
            try:
                while d.pending_events():
                    ev = d.next_event()
                    if ev.type != X.KeyPress:
                        continue
                    state = ev.state & (X.ControlMask | X.Mod1Mask
                                        | X.ShiftMask | X.Mod4Mask)
                    if ev.detail == self._keycode and state == self._mask:
                        now = time.monotonic()
                        if now - last >= 0.3:  # debounce X autorepeat
                            last = now
                            if self.on_activate is not None:
                                try:
                                    self.on_activate()
                                except Exception:
                                    pass
            except Exception:
                break

    def stop(self) -> None:
        ev = getattr(self, "_stop_ev", None)
        if ev is not None:
            ev.set()
        t = getattr(self, "_thread", None)
        if t is not None and t.is_alive():
            t.join(timeout=2)
        self._thread = None
        d = getattr(self, "_d", None)
        self._d = None
        if d is not None:
            try:
                from Xlib import X

                root = d.screen().root
                for extra in getattr(self, "_variants", (0,)):
                    try:
                        root.ungrab_key(self._keycode, self._mask | extra)
                    except Exception:
                        pass
                d.flush()
                d.close()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Backend 4: evdev (universal fallback - any distro, X11 or Wayland)
#
# Pure stdlib: reads /dev/input/event* directly, matches only the configured
# combo. Passive observation - other applications also receive the key press
# (harmless for modifier combos like Ctrl+Alt+Space). Nothing except the combo
# match is ever stored or logged. Needs read access to the input devices
# (group `input`); the permission error tells the user the exact command.
# ---------------------------------------------------------------------------

# Gdk keyval name (what the Settings recorder emits) -> linux KEY_* code.
# Every value verified against /usr/include/linux/input-event-codes.h
# (2026-12-13): memory-guessing is wrong here - SPACE=57, F1=59, etc.
_KEY_CODES = {
    "space": 57, "Return": 28, "Tab": 15, "Escape": 1, "Backspace": 14,
    "Delete": 111, "Home": 102, "End": 107, "Page_Up": 104, "Page_Down": 109,
    "Left": 105, "Right": 106, "Up": 103, "Down": 108, "Insert": 110,
    "F1": 59, "F2": 60, "F3": 61, "F4": 62, "F5": 63, "F6": 64,
    "F7": 65, "F8": 66, "F9": 67, "F10": 68, "F11": 87, "F12": 88,
    "minus": 12, "equal": 13, "comma": 51, "period": 52, "slash": 53,
    "semicolon": 39, "apostrophe": 40, "bracketleft": 26, "bracketright": 27,
    "backslash": 43, "grave": 41,
    # letters (QWERTY positions)
    "q": 16, "w": 17, "e": 18, "r": 19, "t": 20, "y": 21, "u": 22,
    "i": 23, "o": 24, "p": 25, "a": 30, "s": 31, "d": 32, "f": 33,
    "g": 34, "h": 35, "j": 36, "k": 37, "l": 38, "z": 44, "x": 45,
    "c": 46, "v": 47, "b": 48, "n": 49, "m": 50,
}
# digits 1..9,0 = KEY_1..KEY_0 = 2..11
for _i, _ch in enumerate("1234567890"):
    _KEY_CODES[_ch] = 2 + _i

_MOD_CODES = {
    "control": (29, 97),    # LEFTCTRL, RIGHTCTRL
    "alt": (56, 100),       # LEFTALT, RIGHTALT
    "shift": (42, 54),      # LEFTSHIFT, RIGHTSHIFT
    "super": (125, 126),    # LEFTMETA, RIGHTMETA
}
_ALL_MOD_CODES = {c for pair in _MOD_CODES.values() for c in pair}

_EV_KEY = 1


def _ioc(dir_: int, typ: int, nr: int, size: int) -> int:
    return (dir_ << 30) | (size << 16) | (typ << 8) | nr


def _eviocgbit(ev: int, size: int) -> int:
    return _ioc(2, ord("E"), 0x20 + ev, size)  # _IOC_READ=2, 'E', EVIOCGBIT


class _EvdevBackend(_Backend):
    id = "evdev"

    def start(self) -> None:
        mods, key = _accel_parts(self.trigger)
        if len(key) == 1:
            key = key.lower()
        code = _KEY_CODES.get(key)
        if code is None:
            raise HotkeyError(f"key {key!r} not supported by the evdev backend")
        if code in _ALL_MOD_CODES:
            raise HotkeyError("a modifier cannot be the hotkey by itself")
        self._req_mods = mods
        self._target = code
        self._pressed: set[int] = set()
        self._fds: dict[int, object] = {}
        self._paths: set[str] = set()
        self._rbuf: dict[int, bytes] = {}
        opened, perm = self._scan()
        if opened == 0:
            self._close_all()
            if perm:
                raise HotkeyError(
                    "no access to /dev/input - run: "
                    "sudo usermod -aG input $USER, then log out and back in"
                )
            raise HotkeyError("no keyboard input devices found")
        self._stop_ev = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    @staticmethod
    def _is_keyboard(f) -> bool:
        import fcntl

        fd = f.fileno()
        try:
            g0 = bytearray(32)
            fcntl.ioctl(fd, _eviocgbit(_EV_KEY, 32), g0, True)
            # byte 0 bit 1 == EV_KEY present
            if not (g0[0] & (1 << _EV_KEY)):
                return False
            kb = bytearray(96)
            fcntl.ioctl(fd, _eviocgbit(_EV_KEY, 96), kb, True)
        except Exception:
            return False
        # Reference set across a QWERTY keyboard; >= 20 present => keyboard.
        ref = (30, 48, 46, 32, 18, 33, 34, 35, 23, 36, 37, 38, 50, 49,
               24, 25, 16, 19, 31, 20, 22, 47, 17, 45, 21, 44, 58, 28)
        hits = sum(1 for k in ref if kb[k >> 3] & (1 << (k & 7)))
        return hits >= 20

    def _scan(self) -> tuple[int, int]:
        """Open keyboard devices; returns (opened, permission_errors)."""
        opened = 0
        perm = 0
        for path in sorted(glob.glob("/dev/input/event*")):
            if path in self._paths:
                continue
            try:
                f = open(path, "rb", buffering=0)
            except PermissionError:
                perm += 1
                continue
            except OSError:
                continue
            try:
                if not self._is_keyboard(f):
                    f.close()
                    continue
                os.set_blocking(f.fileno(), False)
            except Exception:
                try:
                    f.close()
                except Exception:
                    pass
                continue
            self._fds[f.fileno()] = f
            self._paths.add(path)
            self._rbuf[f.fileno()] = b""
            opened += 1
        return opened, perm

    def _run(self) -> None:
        fmt = "llHHi"  # native input_event: timeval + type + code + value
        esz = struct.calcsize(fmt)
        last_rescan = time.monotonic()
        while not self._stop_ev.is_set():
            fds = list(self._fds)
            if not fds:
                time.sleep(0.5)
                continue
            try:
                r, _, _ = select.select(fds, [], [], 0.5)
            except Exception:
                r = []
            now = time.monotonic()
            if now - last_rescan > 5.0:  # hotplug: pick up new keyboards
                last_rescan = now
                try:
                    self._scan()
                except Exception:
                    pass
            for fd in r:
                f = self._fds.get(fd)
                if f is None:
                    continue
                try:
                    data = f.read(esz * 16)
                except BlockingIOError:
                    continue
                except OSError:
                    self._drop(fd)
                    continue
                if not data:
                    continue
                buf = self._rbuf.get(fd, b"") + data
                while len(buf) >= esz:
                    _t, _c, code, value = struct.unpack(fmt, buf[:esz])
                    buf = buf[esz:]
                    try:
                        self._handle(code, value)
                    except Exception:
                        pass
                self._rbuf[fd] = buf

    def _handle(self, code: int, value: int) -> None:
        if code in _ALL_MOD_CODES:
            if value == 0:
                self._pressed.discard(code)
            else:
                self._pressed.add(code)
            return
        if code != self._target or value != 1:
            return  # key repeats (value 2) and other keys are ignored
        for m in ("control", "alt", "shift", "super"):
            pair = _MOD_CODES[m]
            any_pressed = any(c in self._pressed for c in pair)
            if m in self._req_mods:
                if not any_pressed:
                    return
            elif any_pressed:
                return  # an unrequested modifier is held: not our combo
        if self.on_activate is not None:
            self.on_activate()

    def _drop(self, fd: int) -> None:
        f = self._fds.pop(fd, None)
        self._rbuf.pop(fd, None)
        if f is not None:
            try:
                self._paths.discard(getattr(f, "name", ""))
            except Exception:
                pass
            try:
                f.close()
            except Exception:
                pass

    def _close_all(self) -> None:
        for fd in list(self._fds):
            self._drop(fd)
        self._fds.clear()
        self._paths.clear()
        self._rbuf.clear()

    def stop(self) -> None:
        ev = getattr(self, "_stop_ev", None)
        if ev is not None:
            ev.set()
        t = getattr(self, "_thread", None)
        if t is not None and t.is_alive():
            t.join(timeout=2)
        self._thread = None
        self._close_all()


def _make_backend(bid: str, trigger: str, command: str, on_activate) -> _Backend | None:
    if bid == "portal":
        return _PortalBackend(trigger, command, on_activate)
    if bid == "gnome":
        return _GnomeBackend(trigger, command, on_activate)
    if bid == "x11":
        return _X11Backend(trigger, command, on_activate)
    if bid == "evdev":
        return _EvdevBackend(trigger, command, on_activate)
    return None


class HotkeyManager:
    """Binds the global hotkey through the first backend that works on this
    session. portal -> gnome -> (x11 on X11 sessions) -> evdev."""

    def __init__(self, trigger: str, command: str, on_status, on_activate=None):
        self.trigger = trigger
        self.command = command
        self.on_status = on_status
        self.on_activate = on_activate
        self.backend = "none"
        self._active: _Backend | None = None
        self._gen = 0

    def start(self) -> None:
        threading.Thread(target=self._chain, daemon=True).start()

    def _chain(self) -> None:
        gen = self._gen
        reasons: list[str] = []
        for bid in ORDER[session_type()]:
            if gen != self._gen:
                return  # superseded by rebind()/shutdown()
            be = _make_backend(bid, self.trigger, self.command, self.on_activate)
            if be is None:
                continue
            try:
                be.start()
            except HotkeyError as exc:
                reasons.append(f"{bid}: {exc}")
                continue
            except Exception as exc:
                reasons.append(f"{bid}: {exc.__class__.__name__}: {exc}")
                continue
            if gen != self._gen:
                try:
                    be.stop()
                except Exception:
                    pass
                return
            self._active = be
            self.backend = bid
            self.on_status(bid, BACKEND_MSGS[bid])
            return
        if gen != self._gen:
            return
        self.backend = "none"
        detail = "; ".join(reasons) or "no backend available"
        self.on_status(
            "none",
            f"No global hotkey ({detail}). Run: {self.command}",
        )

    def rebind(self, trigger: str) -> None:
        # Full re-run of the chain (same semantics as 0.0.1): tear the old
        # binding down FIRST - desktops keep the first registration - then
        # try every backend again with the new combo. This also lets a
        # previously-unbound session recover after the user fixes e.g. the
        # input-group permission.
        self.trigger = trigger
        self._gen += 1
        self._stop_active()
        threading.Thread(target=self._chain, daemon=True).start()

    def shutdown(self) -> None:
        self._gen += 1
        self._stop_active()

    def _stop_active(self) -> None:
        be = self._active
        self._active = None
        self.backend = "none"
        if be is not None:
            try:
                be.stop()
            except Exception:
                pass
