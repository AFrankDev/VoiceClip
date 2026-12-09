
import sys

def _set_process_name() -> None:
    try:
        import ctypes

        libc = ctypes.CDLL("libc.so.6")
        libc.prctl(15, b"voiceclip", 0, 0, 0)
    except Exception:
        pass
    sys.argv[0] = "voiceclip"

_set_process_name()

from .cli import main

def run_gui(start_recording: bool = False) -> int:
    from .app import VoiceClipApp

    app = VoiceClipApp(start_recording=start_recording)
    return app.run()

def _entry() -> int:
    argv = sys.argv[1:]
    if "--start-recording" in argv:
        argv.remove("--start-recording")
        sys.argv = [sys.argv[0]] + argv
        return run_gui(start_recording=True)
    if argv and argv[0] in (
        "toggle",
        "show",
        "status",
        "quit",
        "selftest",
        "--version",
    ):
        return main(argv)
    return run_gui()

if __name__ == "__main__":
    from .cli import main

    raise SystemExit(_entry())
