
import json
import os
from pathlib import Path

from . import APP_NAME, __version__

DEFAULT_HOTKEY = "<Control><Alt>space"

DEFAULT_STYLE = "aurora"

CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / APP_NAME
CONFIG_FILE = CONFIG_DIR / "config.json"

DATA_DIR = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / APP_NAME
USER_MODELS_DIR = DATA_DIR / "models"

RUNTIME_DIR = Path(os.environ.get("XDG_RUNTIME_DIR", f"/tmp/{APP_NAME}-{os.getuid()}"))
SOCKET_PATH = RUNTIME_DIR / f"{APP_NAME}.sock"

BUNDLED_MODELS_DIR = Path(__file__).resolve().parent.parent / "models"

ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"

DEFAULTS = {
    "version": __version__,
    "model_id": "en-kroko-2025",
    "hotkey": DEFAULT_HOTKEY,
    "copy_to_clipboard": True,
    # STT decode threads. 2026-12-07 benchmark on this machine (32 cores):
    # parakeet-v3 6.6 s clip = 1.16 s decode @2 threads vs 0.50 s @8 threads;
    # whisper-base 1.44 s -> 0.86 s. The old default of 2 doubled every
    # decode for no reason. Capped at 8: beyond that ONNX Runtime gains flatten.
    "num_threads": 8,

    "popup_pos": None,

    "language": "auto",

    "punctuation": True,

    "model_idle_timeout": "0",

    "anim_style": "aurora",

    # Phase-1 audio cleaning pipeline (see .pipeline). Set "denoise": false to disable.
    "denoise": True,
    "audio_preset": "meeting",
}

ANIM_STYLES = {
    "aurora": "Aurora (RGB sweep)",
    "solid": "Solid Blue",
    "ember": "Warm Red",
    "neon": "Neon Green",
}

def load() -> dict:
    cfg = dict(DEFAULTS)
    try:
        if CONFIG_FILE.is_file():
            cfg.update(json.loads(CONFIG_FILE.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    # Migration: the pre-0.0.1 default of 2 decode threads was benchmarked at
    # ~2x slower than 8 on this machine. No UI ever exposed the setting, so a
    # stored value of exactly 2 is the old default - bump it once.
    if cfg.get("num_threads") == 2:
        cfg["num_threads"] = DEFAULTS["num_threads"]

    # Models that were removed from the catalog in 0.0.13 (R14). Migrate any of
    # them back to the bundled default instead of failing to load.
    removed_models = {
        "en-tiny-20m",
        "en-accurate-80m",
        "multi-8lang-2025",
        "zh-tiny-14m",
        "zh-multi-accurate",
        "zh-en-bilingual",
        "es-kroko",
        "fr-kroko",
        "de-kroko",
        "ru-small-int8",
    }
    if cfg.get("model_id") in removed_models:
        cfg["model_id"] = "en-kroko-2025"
        try:
            save(cfg)
        except OSError:
            pass
    # Leftover downloads of removed catalog models, plus broken install
    # directories with no token file, are deleted so they no longer show up
    # as installed models (one-time cleanup on upgrade to 0.0.13).
    import shutil

    if USER_MODELS_DIR.is_dir():
        for d in list(USER_MODELS_DIR.iterdir()):
            if not d.is_dir():
                continue
            has_tokens = False
            try:
                has_tokens = any(
                    f.is_file()
                    and (f.name == "tokens.txt" or f.name.endswith("-tokens.txt"))
                    for f in d.iterdir()
                )
            except OSError:
                pass
            if d.name in removed_models or not has_tokens:
                shutil.rmtree(d, ignore_errors=True)
    # Refresh the stored release version on upgrade (display/metadata only -
    # never resets any other setting).
    if cfg.get("version") != __version__:
        cfg["version"] = __version__
        try:
            save(cfg)
        except OSError:
            pass
    return cfg

def save(cfg: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(CONFIG_FILE)

def format_hotkey(accel: str) -> str:
    import re

    tokens = [a or b for a, b in re.findall(r"<([^>]+)>|([^<+]+)", accel)]
    parts = []
    for token in tokens:
        t = token.strip()
        if not t:
            continue
        low = t.lower()
        if low in ("control", "primary"):
            parts.append("Ctrl")
        elif low == "alt":
            parts.append("Alt")
        elif low == "shift":
            parts.append("Shift")
        elif low == "super":
            parts.append("Super")
        elif low == "space":
            parts.append("Space")
        elif len(t) == 1:
            parts.append(t.upper())
        else:
            parts.append(t.capitalize())
    return " + ".join(parts)


def parse_hotkey(text: str) -> str:
    """Turn what the Settings hotkey entry shows back into a GTK accelerator.

    Accepts the friendly display format ("Ctrl + Alt + Space") as well as the
    raw accelerator ("<Control><Alt>space"), so either can be pasted in.
    Returns "" when the text is not a valid combo.
    """
    import re

    s = (text or "").strip()
    if not s:
        return ""
    if "<" in s:
        return s  # already raw accelerator markup
    mods = {
        "ctrl": "Control", "control": "Control", "primary": "Control",
        "alt": "Alt", "shift": "Shift",
        "super": "Super", "win": "Super", "cmd": "Super", "command": "Super",
    }
    keys = {
        "space": "space", "return": "Return", "enter": "Return",
        "tab": "Tab", "escape": "Escape", "esc": "Escape",
        "backspace": "Backspace", "delete": "Delete",
        "home": "Home", "end": "End",
        "pageup": "Page_Up", "pagedown": "Page_Down",
        "left": "Left", "right": "Right", "up": "Up", "down": "Down",
    }
    tokens = [t.strip() for t in s.split("+") if t.strip()]
    if not tokens:
        return ""
    out = []
    for t in tokens[:-1]:
        m = mods.get(t.lower())
        if m is None:
            return ""  # a non-modifier before the key: not a valid combo
        out.append(f"<{m}>")
    last = tokens[-1]
    low = last.lower()
    if low in keys:
        out.append(keys[low])
    elif len(last) == 1:
        out.append(last.lower())
    elif re.fullmatch(r"f\d{1,2}", low):
        out.append(low.upper())
    else:
        return ""  # unknown key name
    return "".join(out)
