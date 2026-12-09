"""Find a widget in the running VoiceClip by accessible name and print its
screen extents (used by click tests)."""

import asyncio
import sys

from dbus_next import Message
from dbus_next.aio import MessageBus

ADDR = "unix:path=/run/user/1000/at-spi/bus"
ROOT = ("/org/a11y/atspi/accessible/root",)
ROOTDEST = None  # resolved by app_dest()


async def app_dest(bus) -> str:
    """Find the a11y bus name of the running VoiceClip instance."""
    m = await bus.call(
        Message(destination="org.freedesktop.DBus", path="/org/freedesktop/DBus",
                interface="org.freedesktop.DBus", member="ListNames")
    )
    for name in m.body[0]:
        if not name.startswith(":"):
            continue
        r = await bus.call(
            Message(destination=name, path="/org/a11y/atspi/accessible/root",
                    interface="org.freedesktop.DBus.Properties", member="GetAll",
                    signature="s", body=["org.a11y.atspi.Accessible"])
        )
        if r.message_type.name != "RETURN" or not r.body:
            continue
        props = {k: v.value for k, v in r.body[0].items()}
        if props.get("AccessibleId") == "local.voiceclip":
            return name
    raise RuntimeError("VoiceClip a11y connection not found")


async def _call(bus, dest, path, iface, member, sig="", body=None):
    m = await bus.call(
        Message(destination=dest, path=path, interface=iface, member=member,
                signature=sig, body=body or [])
    )
    if m.message_type.name == "ERROR":
        return None
    return m.body[0] if len(m.body) == 1 else m.body


def _unwrap(child, dest=":1.55"):
    if isinstance(child, (list, tuple)) and len(child) == 2 and str(child[1]).startswith("/"):
        return child[0], child[1]
    return dest, child


async def find(bus, dest, path, target, depth=0):
    if depth > 14:
        return None
    name = await _call(bus, dest, path, "org.freedesktop.DBus.Properties", "Get",
                       "ss", ["org.a11y.atspi.Accessible", "Name"])
    name = name.value if hasattr(name, "value") else name
    role = await _call(bus, dest, path, "org.a11y.atspi.Accessible", "GetRoleName")
    if name == target:
        return dest, path, role
    kids = await _call(bus, dest, path, "org.a11y.atspi.Accessible", "GetChildren")
    if kids:
        for k in kids:
            d, p = _unwrap(k, dest)
            r = await find(bus, d, p, target, depth + 1)
            if r:
                return r
    return None


async def extents(bus, dest, path):
    # coord_type 1 (WINDOW) is reliable on this bridge; 0 returns zeros
    return await _call(bus, dest, path, "org.a11y.atspi.Component", "GetExtents", "u", [1])


def _window_origin() -> tuple[int, int]:
    from Xlib import display

    d = display.Display(":0")
    root = d.screen().root

    def walk(win):
        try:
            if win.get_wm_name() == "VoiceClip":
                g = win.get_geometry()
                # mutter does not reparent: parent is root, so geometry is absolute
                return g.x, g.y
        except Exception:
            return None
        for w in win.query_tree().children:
            r = walk(w)
            if r:
                return r
        return None

    return walk(root) or (0, 0)


async def main():
    target = sys.argv[1] if len(sys.argv) > 1 else "Start dictation"
    bus = await MessageBus(bus_address=ADDR).connect()
    dest = await app_dest(bus)
    found = await find(bus, dest, ROOT[0], target)
    if not found:
        print("NOT FOUND:", target)
        return 1
    dest, path, role = found
    ext = await extents(bus, dest, path)
    print(f"found [{role}] {target!r} extents={ext}")
    if ext:
        x, y, w, h = ext
        ox, oy = _window_origin()
        cx = ox + x + w // 2
        cy = oy + y + h // 2
        print(f"CENTER {cx} {cy}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
