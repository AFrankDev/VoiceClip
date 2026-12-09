
import asyncio
import os
import threading

from .config import ASSETS_DIR

ITEM_PATH = "/StatusNotifierItem"
MENU_PATH = "/StatusNotifierItem/Menu"

def _menu_items(recording: bool) -> list:
    toggle = "Stop dictation" if recording else "Start dictation"
    return [
        (1, "VoiceClip", False, False),
        (2, "", True, True),
        (4, toggle, True, False),
        (3, "Show VoiceClip", True, False),
        (5, "Model Manager", True, False),
        (6, "Settings", True, False),
        (9, "About", True, False),
        (7, "", True, True),
        (8, "Quit", True, False),
    ]

def _item_props(iid: int, recording: bool = False) -> dict | None:
    from dbus_next import Variant

    for item_id, label, enabled, separator in _menu_items(recording):
        if item_id == iid:
            return {
                "label": Variant("s", label),
                "enabled": Variant("b", enabled),
                "visible": Variant("b", True),
                "type": Variant("s", "separator" if separator else "standard"),
            }
    return None

class Indicator:
    def __init__(
        self, on_show, on_toggle, on_models, on_settings, on_quit,
        on_about=None, on_status=None,
    ):
        self.on_show = on_show
        self.on_toggle = on_toggle
        self.on_models = on_models
        self.on_settings = on_settings
        self.on_quit = on_quit
        self.on_about = on_about
        self.on_status = on_status
        self.registered = False
        self.recording = False

    def set_recording(self, recording: bool) -> None:
        self.recording = bool(recording)

    def start(self) -> None:
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        try:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            loop.run_until_complete(self._setup())
        except Exception as exc:
            import traceback

            traceback.print_exc()
            if self.on_status:
                self.on_status(False, f"Top-bar indicator unavailable: {exc}")

    async def _setup(self) -> None:
        from dbus_next import BusType, Message, Variant
        from dbus_next.aio import MessageBus
        from dbus_next.constants import PropertyAccess
        from dbus_next.service import ServiceInterface, dbus_property, method

        outer = self

        class Sni(ServiceInterface):
            def __init__(self):
                super().__init__("org.kde.StatusNotifierItem")

            @staticmethod
            def _icon_path() -> str:
                # Tray/panel icons are rendered at ~22-32 px; start there so hosts
                # never have to downscale the 256 px artwork (blurry / oversized).
                for size in (32, 24, 22, 48, 64, 128, 256, 16):
                    p = ASSETS_DIR / f"logo-{size}.png"
                    if p.is_file():
                        return str(p)
                return ""

            @dbus_property(access=PropertyAccess.READ)
            def Category(self) -> "s":
                return "ApplicationStatus"

            @dbus_property(access=PropertyAccess.READ)
            def Id(self) -> "s":
                return "local.voiceclip"

            @dbus_property(access=PropertyAccess.READ)
            def Title(self) -> "s":
                return "VoiceClip"

            @dbus_property(access=PropertyAccess.READ)
            def Status(self) -> "s":
                return "Active"

            @dbus_property(access=PropertyAccess.READ)
            def IconName(self) -> "s":
                return self._icon_path()

            @dbus_property(access=PropertyAccess.READ)
            def IconThemePath(self) -> "s":
                return str(ASSETS_DIR)

            @dbus_property(access=PropertyAccess.READ)
            def Menu(self) -> "o":
                return MENU_PATH

            @dbus_property(access=PropertyAccess.READ)
            def Pid(self) -> "u":
                return os.getpid()

            @method()
            def Activate(self, x: "i", y: "i"):
                outer.on_show()

            @method()
            def SecondaryActivate(self, x: "i", y: "i"):
                outer.on_toggle()

            @method()
            def ContextMenu(self, x: "i", y: "i"):
                outer.on_show()

            @method()
            def Scroll(self, delta: "i", orientation: "s"):
                pass

        class Menu(ServiceInterface):

            def __init__(self, name: str):
                super().__init__(name)
                self._rev = 1

            @dbus_property(access=PropertyAccess.READ)
            def Version(self) -> "u":
                return 3

            @dbus_property(access=PropertyAccess.READ)
            def TextDirection(self) -> "s":
                return "ltr"

            @dbus_property(access=PropertyAccess.READ)
            def Status(self) -> "s":
                return "normal"

            @dbus_property(access=PropertyAccess.READ)
            def IconThemePath(self) -> "as":
                return []

            @method()
            def GetLayout(
                self, parent_id: "i", recursion_depth: "i", property_names: "as"
            ) -> "u(ia{sv}av)":

                children = [
                    Variant("(ia{sv}av)", [iid, _item_props(iid, outer.recording), []])
                    for iid, _label, _enabled, _sep in _menu_items(outer.recording)
                ]
                root = [0, {"children-display": Variant("s", "submenu")}, children]
                return [self._rev, root]

            @method()
            def GetGroupProperties(
                self, ids: "ai", requested: "as"
            ) -> "a(ia{sv})":
                out = []
                for iid in ids:
                    if iid == 0:
                        out.append(
                            [0, {"children-display": Variant("s", "submenu")}]
                        )
                        continue
                    props = _item_props(iid, outer.recording)
                    if props is not None:
                        out.append([iid, props])
                return out

            @method()
            def GetProperty(self, id: "i", name: "s") -> "v":
                if id == 0:
                    props = {"children-display": Variant("s", "submenu")}
                else:
                    props = _item_props(id, outer.recording) or {}
                return props.get(name, Variant("s", ""))

            @method()
            def AboutToShow(self, id: "i") -> "b":
                return True

            @method()
            def Event(self, id: "i", event: "s", data: "v", timestamp: "u"):
                if event != "clicked":
                    return
                handlers = {
                    3: outer.on_show,
                    4: outer.on_toggle,
                    5: outer.on_models,
                    6: outer.on_settings,
                    8: outer.on_quit,
                    9: outer.on_about,
                }
                handler = handlers.get(id)
                if handler is not None:
                    handler()

        bus = await MessageBus(bus_type=BusType.SESSION).connect()
        sni = Sni()
        bus.export(ITEM_PATH, sni)

        bus.export(MENU_PATH, Menu("com.canonical.dbusmenu"))
        bus.export(MENU_PATH, Menu("org.kde.dbus.Menu"))

        reply = await bus.call(
            Message(
                destination="org.kde.StatusNotifierWatcher",
                path="/StatusNotifierWatcher",
                interface="org.kde.StatusNotifierWatcher",
                member="RegisterStatusNotifierItem",
                signature="s",
                body=[ITEM_PATH],
            )
        )
        if reply is not None and reply.message_type.name == "ERROR":
            raise RuntimeError(reply.error_name)

        items = []
        host = False
        for _ in range(24):
            await asyncio.sleep(0.5)
            check = await bus.call(
                Message(
                    destination="org.kde.StatusNotifierWatcher",
                    path="/StatusNotifierWatcher",
                    interface="org.freedesktop.DBus.Properties",
                    member="Get",
                    signature="ss",
                    body=["org.kde.StatusNotifierWatcher", "RegisteredStatusNotifierItems"],
                )
            )
            items = []
            if check is not None and check.message_type.name == "RETURN":
                items = check.body[0].value
            host = any(ITEM_PATH in str(i) for i in items)
            if host:
                break
        self.registered = host
        if self.on_status:

            self.on_status(
                True,
                "VoiceClip is in the top bar" if host else "Top-bar icon registered",
            )
        await asyncio.Event().wait()
