"""The desktop, whichever one this is. Every system offers the same two things:
a Display (windows, input, pixels) and a Canvas (drawing). xlib.py has them for
Linux, win.py for Windows and mac.py for macOS.

All of them speak in rectangles of (x, y, width, height), counted from the top
left of the whole desktop. Drawing follows cairo's names.
"""

import re
import sys

KEY_PRESS, BUTTON_PRESS, BUTTON_RELEASE, MOTION, ENTER, LEAVE, EXPOSE, CONFIGURE = 2, 4, 5, 6, 7, 8, 12, 22
MASK_KEY, MASK_PRESS, MASK_RELEASE, MASK_MOTION = 1, 4, 8, 64
MASK_ENTER, MASK_LEAVE, MASK_EXPOSE, MASK_STRUCTURE = 16, 32, 1 << 15, 1 << 17
CURSOR_CROSSHAIR, CURSOR_HAND = 34, 60
KEY_ESCAPE, KEY_A, STATE_CONTROL = 0xFF1B, 0x61, 4
KEY_RETURN, KEY_KEYPAD_ENTER, KEY_BACKSPACE = 0xFF0D, 0xFF8D, 0xFF08


class Missing(Exception):
    """Something the system should offer is not there."""


class Any:
    def __init__(self, window):
        self.window = window


class Input:
    def __init__(self, x=0, y=0, x_root=0, y_root=0, state=0, detail=0):
        self.x, self.y, self.x_root, self.y_root, self.state, self.detail = x, y, x_root, y_root, state, detail


class Event:
    """Something the user did, in the shape Xlib gives it."""

    def __init__(self, kind, window, key=0, text="", **where):
        self.type, self.any, self.input, self.key, self.text = kind, Any(window), Input(**where), key, text


def clean_title(text):
    """A window title without counters and symbols at the front."""
    text = " ".join("".join(c if c.isprintable() else " " for c in text).split())
    return re.sub(r"^(?:\(\d+\+?\)|[^\w(\[\"'\u201c])+\s*", "", text)[:200]


def system():
    """The module for this system."""
    if sys.platform == "win32":
        from . import win as module
    elif sys.platform == "darwin":
        from . import mac as module
    else:
        from . import xlib as module
    return module
