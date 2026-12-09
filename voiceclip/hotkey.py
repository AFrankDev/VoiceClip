
import asyncio
import shutil
import subprocess
import threading
import time

from . import APP_NAME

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

class HotkeyManager:

    def __init__(self, trigger: str, command: str, on_status, on_activate=None):
        self.trigger = trigger
        self.command = command
        self.on_status = on_status
        self.on_activate = on_activate
        self.backend = "none"
        self._loop: asyncio.AbstractEventLoop | None = None

    def start(self) -> None:
        self._run_thread = threading.Thread(target=self._run, daemon=True)
        self._run_thread.start()

    def _run(self) -> None:
        try:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            self._loop = loop
            loop.run_until_complete(self._portal_setup())
        except Exception as exc:
            if self._loop is not loop:
                return
            self._fallback(str(exc))

    def _fallback(self, reason: str) -> None:
        if gsettings_available() and gsettings_install(self.trigger, self.command):
            self.backend = "gnome"
            self.on_status("gnome", "Hotkey active (system settings)")
        else:
            self.backend = "none"
            self.on_status("none", f"No global hotkey ({reason}). Run: {self.command}")

    def rebind(self, trigger: str) -> None:
        self.trigger = trigger
        old_loop = self._loop
        if old_loop is not None and old_loop.is_running():
            # Stop the portal loop; then wait for its _run thread to finish so the
            # previous GlobalShortcuts session fully releases. GNOME keeps the first
            # binding, so rebinding before teardown would leave the OLD key active.
            old_loop.call_soon_threadsafe(old_loop.stop)
            t = getattr(self, "_run_thread", None)
            if t is not None and t.is_alive():
                t.join(timeout=3.0)

        def work():
            time.sleep(0.2)
            if self.backend == "gnome":
                gsettings_install(trigger, self.command)
                self.on_status("gnome", "Hotkey updated")
                return
            self._run()

        threading.Thread(target=work, daemon=True).start()

    def shutdown(self) -> None:
        loop = self._loop
        if loop is not None and loop.is_running():
            try:
                loop.call_soon_threadsafe(loop.stop)
            except Exception:
                pass

    async def _portal_setup(self) -> None:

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
            return await fut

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
            reply = await bus.call(portal_call(member, signature, body))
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

        self.backend = "portal"
        self.on_status("portal", "Hotkey active")

        await asyncio.Event().wait()
