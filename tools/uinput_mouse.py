"""Inject real pointer movement and clicks through /dev/uinput.

Usage:
  python uinput_mouse.py move <x> <y>       # absolute move (via X pointer query)
  python uinput_mouse.py click <x> <y>      # move to x,y then left click
"""

import fcntl
import os
import struct
import sys
import time
from Xlib import display

UI_SET_EVBIT = 0x40045564
UI_SET_KEYBIT = 0x40045565
UI_SET_RELBIT = 0x40045566
UI_DEV_SETUP = 0x405C5503
UI_DEV_CREATE = 0x5501
UI_DEV_DESTROY = 0x5502

EV_SYN, EV_KEY, EV_REL = 0, 1, 2
SYN_REPORT = 0
REL_X, REL_Y = 0, 1
BTN_LEFT = 0x110


def pointer_pos() -> tuple[int, int]:
    d = display.Display(":0")
    q = d.screen().root.query_pointer()
    return q.root_x, q.root_y


def _open_device() -> int:
    fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
    fcntl.ioctl(fd, UI_SET_EVBIT, EV_KEY)
    fcntl.ioctl(fd, UI_SET_EVBIT, EV_REL)
    fcntl.ioctl(fd, UI_SET_KEYBIT, BTN_LEFT)
    fcntl.ioctl(fd, UI_SET_RELBIT, REL_X)
    fcntl.ioctl(fd, UI_SET_RELBIT, REL_Y)
    setup = struct.pack("HHHH80sI", 0x03, 0x1234, 0x5679, 1, b"voiceclip-mousetest", 0)
    fcntl.ioctl(fd, UI_DEV_SETUP, setup)
    fcntl.ioctl(fd, UI_DEV_CREATE)
    time.sleep(0.4)
    return fd


def _emit(fd, etype, code, value):
    os.write(fd, struct.pack("qqHHi", 0, 0, etype, code, value))


def click_at(tx: int, ty: int) -> None:
    cx, cy = pointer_pos()
    dx, dy = tx - cx, ty - cy
    fd = _open_device()
    try:
        # move in small steps so the compositor tracks smoothly
        while abs(dx) > 2 or abs(dy) > 2:
            sx = max(-80, min(80, dx))
            sy = max(-80, min(80, dy))
            _emit(fd, EV_REL, REL_X, sx)
            _emit(fd, EV_REL, REL_Y, sy)
            _emit(fd, EV_SYN, SYN_REPORT, 0)
            dx -= sx
            dy -= sy
            time.sleep(0.015)
        if dx or dy:
            _emit(fd, EV_REL, REL_X, dx)
            _emit(fd, EV_REL, REL_Y, dy)
            _emit(fd, EV_SYN, SYN_REPORT, 0)
        time.sleep(0.35)  # hover settles
        _emit(fd, EV_KEY, BTN_LEFT, 1)
        _emit(fd, EV_SYN, SYN_REPORT, 0)
        time.sleep(0.06)
        _emit(fd, EV_KEY, BTN_LEFT, 0)
        _emit(fd, EV_SYN, SYN_REPORT, 0)
        time.sleep(0.25)
    finally:
        fcntl.ioctl(fd, UI_DEV_DESTROY)
        os.close(fd)
    print(f"clicked at ({tx},{ty}) from ({cx},{cy})")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "click"
    x, y = int(sys.argv[2]), int(sys.argv[3])
    click_at(x, y)
