
import gi

gi.require_version("GdkX11", "4.0")

try:
    from gi.repository import GdkX11
except Exception:
    GdkX11 = None

def _xid(window) -> int | None:
    if GdkX11 is None:
        return None
    try:
        surface = window.get_surface()
        if isinstance(surface, GdkX11.X11Surface):
            return GdkX11.X11Surface.get_xid(surface)
    except Exception:
        pass
    return None

def _client_state(xid: int, add_atoms: list[str]) -> None:
    from Xlib import X, protocol

    d = _display()
    win = d.create_resource_object("window", xid)
    root = d.screen().root
    atoms = [d.intern_atom(name) for name in add_atoms]
    ev = protocol.event.ClientMessage(
        window=win,
        client_type=d.intern_atom("_NET_WM_STATE"),
        data=(32, [1, atoms[0], atoms[1] if len(atoms) > 1 else 0,
                   atoms[2] if len(atoms) > 2 else 0, 0]),
    )
    root.send_event(
        ev, event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask
    )
    d.flush()

def make_floating(window) -> bool:
    xid = _xid(window)
    if xid is None:
        return False
    ok = True
    try:
        _client_state(
            xid,
            [
                "_NET_WM_STATE_ABOVE",
                "_NET_WM_STATE_SKIP_TASKBAR",
                "_NET_WM_STATE_SKIP_PAGER",
            ],
        )
    except Exception:
        ok = False
    try:
        from Xlib import Xutil

        d = _display()
        win = d.create_resource_object("window", xid)
        win.set_wm_hints(
            flags=Xutil.InputHint | Xutil.StateHint,
            input=0,
            initial_state=Xutil.NormalState,
        )
        d.flush()
    except Exception:
        pass
    return ok

def _display():
    global _DISP
    d = _DISP
    if d is None:
        from Xlib import display

        d = display.Display()
        _DISP = d
    return d

def _drop_display() -> None:
    global _DISP
    try:
        if _DISP is not None:
            _DISP.close()
    except Exception:
        pass
    _DISP = None

_DISP = None

def move(window, x: int, y: int) -> bool:
    xid = _xid(window)
    if xid is None:
        return False
    for attempt in (0, 1):
        try:
            d = _display()
            win = d.create_resource_object("window", xid)
            win.configure(x=int(x), y=int(y))
            d.flush()
            return True
        except Exception:
            _drop_display()
            if attempt:
                return False
    return False

def position(window) -> tuple[int, int] | None:
    xid = _xid(window)
    if xid is None:
        return None
    for attempt in (0, 1):
        try:
            d = _display()
            root_id = d.screen().root.id
            win = d.create_resource_object("window", xid)
            g = win.get_geometry()
            x, y = g.x, g.y
            parent = win.query_tree().parent
            for _ in range(6):
                if parent is None or parent.id == root_id:
                    break
                pg = parent.get_geometry()
                x += pg.x
                y += pg.y
                parent = parent.query_tree().parent
            return int(x), int(y)
        except Exception:
            _drop_display()
            if attempt:
                return None
    return None

def raise_window(window) -> bool:
    xid = _xid(window)
    if xid is None:
        return False
    for attempt in (0, 1):
        try:
            from Xlib import X

            d = _display()
            win = d.create_resource_object("window", xid)
            win.configure(stack_mode=X.Above)
            d.flush()
            return True
        except Exception:
            _drop_display()
            if attempt:
                return False
    return False

def screen_size() -> tuple[int, int]:
    # Physical size of the primary monitor, from portable Gdk geometry
    # (screeninfo) instead of the old X11-only read with a hardcoded
    # 1920x1080 fallback: correct on Wayland, HiDPI (logical x scale),
    # multi-monitor, and when python-xlib/XWayland are absent. Not cached -
    # resolution changes must be picked up live.
    from . import screeninfo

    _x, _y, w, h, scale = screeninfo.primary_rect()
    return w * scale, h * scale
