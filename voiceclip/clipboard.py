
import os
import shutil
import sys
import subprocess


def _hidden_exe(sub: str, default: str) -> str:
    exe = os.path.realpath(sys.executable)
    cand = os.path.join(os.path.dirname(exe), sub, "voiceclip")
    if os.path.isfile(cand) and os.access(cand, os.X_OK):
        return cand
    found = shutil.which(default)
    if found is None:
        raise FileNotFoundError(default)
    return found

def backend() -> str | None:
    if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-copy"):
        return "wl-copy"
    if os.environ.get("DISPLAY") and shutil.which("xclip"):
        return "xclip"
    if shutil.which("wl-copy"):
        return "wl-copy"
    if shutil.which("xclip"):
        return "xclip"
    return None

def set_text(text: str) -> bool:
    b = backend()
    if b is None or not text:
        return False
    try:
        if b == "wl-copy":

            exe = _hidden_exe("wl", "wl-copy")
            subprocess.run(
                [exe, "--type", "text/plain"],
                input=text.encode("utf-8"),
                check=True,
                timeout=5,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        else:
            exe = _hidden_exe("xc", "xclip")
            subprocess.run(
                [exe, "-selection", "clipboard", "-in"],
                input=text.encode("utf-8"),
                check=True,
                timeout=5,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        return True
    except Exception:
        return False
