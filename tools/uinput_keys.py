"""Inject real key events through /dev/uinput (used for end-to-end hotkey tests).

Usage: python uinput_keys.py "<Control><Alt>space"
"""

import fcntl
import os
import struct
import sys
import time

UI_SET_EVBIT = 0x40045564
UI_SET_KEYBIT = 0x40045565
UI_DEV_SETUP = 0x405C5503
UI_DEV_CREATE = 0x5501
UI_DEV_DESTROY = 0x5502

EV_SYN = 0
EV_KEY = 1
SYN_REPORT = 0

KEY_LEFTCTRL = 29
KEY_LEFTALT = 56
KEY_SPACE = 57
KEY_A = 30

# name -> key code for the tokens we support
NAMES = {
    "ctrl": KEY_LEFTCTRL,
    "control": KEY_LEFTCTRL,
    "alt": KEY_LEFTALT,
    "shift": 42,
    "space": KEY_SPACE,
    "a": KEY_A,
}


def key_codes(accel: str) -> list[int]:
    import re

    tokens = [a or b for a, b in re.findall(r"<([^>]+)>|([^<+]+)", accel)]
    codes = []
    for tok in tokens:
        t = tok.strip().lower()
        if not t:
            continue
        if t in NAMES:
            codes.append(NAMES[t])
        elif len(t) == 1 and t.isalpha():
            # letter key: KEY_A=30 for 'a', contiguous for a-z
            codes.append(KEY_A + (ord(t) - ord("a")))
        else:
            raise ValueError(f"unsupported key token: {tok}")
    if not codes:
        raise ValueError(f"no keys parsed from: {accel}")
    return codes


def emit(fd, etype, code, value):
    event = struct.pack("qqHHi", 0, 0, etype, code, value)
    os.write(fd, event)


def press_combo(accel: str) -> None:
    codes = key_codes(accel)
    fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
    try:
        fcntl.ioctl(fd, UI_SET_EVBIT, EV_KEY)
        for c in codes:
            fcntl.ioctl(fd, UI_SET_KEYBIT, c)
        setup = struct.pack("HHHH80sI", 0x03, 0x1234, 0x5678, 1, b"voiceclip-keytest", 0)
        fcntl.ioctl(fd, UI_DEV_SETUP, setup)
        fcntl.ioctl(fd, UI_DEV_CREATE)
        time.sleep(0.4)  # let the compositor pick up the new device
        for c in codes:
            emit(fd, EV_KEY, c, 1)
            emit(fd, EV_SYN, SYN_REPORT, 0)
            time.sleep(0.02)
        time.sleep(0.05)
        for c in reversed(codes):
            emit(fd, EV_KEY, c, 0)
            emit(fd, EV_SYN, SYN_REPORT, 0)
            time.sleep(0.02)
        time.sleep(0.2)
    finally:
        fcntl.ioctl(fd, UI_DEV_DESTROY)
        os.close(fd)


if __name__ == "__main__":
    accel = sys.argv[1] if len(sys.argv) > 1 else "<Control><Alt>space"
    press_combo(accel)
    print("injected", accel)
