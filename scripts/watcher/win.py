"""Windows: windows and input through user32, pixels through gdi32, drawing
through GDI+. All of it comes with Windows."""

import ctypes as C
import os
import sys
from ctypes import wintypes as W

from . import NAME
from .desk import (BUTTON_PRESS, BUTTON_RELEASE, CURSOR_CROSSHAIR, CURSOR_HAND, ENTER, KEY_A, KEY_BACKSPACE,
                   KEY_ESCAPE, KEY_PRESS, KEY_RETURN, LEAVE, MOTION, STATE_CONTROL, Event, Missing, clean_title)

P, F, I, U = C.c_void_p, C.c_float, C.c_int, C.c_uint
LRESULT = C.c_ssize_t
WNDPROC = C.WINFUNCTYPE(LRESULT, P, U, C.c_size_t, C.c_ssize_t)
ENUMWINDOWS = C.WINFUNCTYPE(I, P, C.c_ssize_t)
ENUMMONITORS = C.WINFUNCTYPE(I, P, P, C.POINTER(W.RECT), C.c_ssize_t)

WM_PAINT, WM_ERASEBKGND, WM_ENDSESSION, WM_SETCURSOR, WM_MOUSEACTIVATE = 0x0F, 0x14, 0x16, 0x20, 0x21
WM_KEYDOWN, WM_CHAR, WM_MOUSEMOVE, WM_MOUSELEAVE, WM_HOTKEY = 0x100, 0x102, 0x200, 0x2A3, 0x312
BUTTONS = {0x201: (BUTTON_PRESS, 1), 0x202: (BUTTON_RELEASE, 1), 0x204: (BUTTON_PRESS, 3), 0x205: (BUTTON_RELEASE, 3)}
KEYS = {0x1B: KEY_ESCAPE, 0x0D: KEY_RETURN, 0x08: KEY_BACKSPACE}
NO_SIZE, NO_MOVE, NO_ACTIVATE, SHOW, TOPMOST = 1, 2, 0x10, 0x40, -1
FURNITURE = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Windows.UI.Core.CoreWindow"}


class WindowClass(C.Structure):
    _fields_ = [("size", U), ("style", U), ("proc", WNDPROC), ("class_extra", I), ("window_extra", I),
                ("instance", P), ("icon", P), ("cursor", P), ("background", P), ("menu", W.LPCWSTR),
                ("name", W.LPCWSTR), ("small_icon", P)]


class Paint(C.Structure):
    _fields_ = [("dc", P), ("erase", I), ("rect", W.RECT), ("restore", I), ("update", I), ("reserved", C.c_byte * 32)]


class Track(C.Structure):
    _fields_ = [("size", U), ("flags", U), ("window", P), ("hover", U)]


class BitmapHead(C.Structure):
    _fields_ = [("size", U), ("width", I), ("height", I), ("planes", C.c_ushort), ("bits", C.c_ushort),
                ("compression", U), ("bytes", U), ("xppm", I), ("yppm", I), ("used", U), ("important", U)]


def _bind(lib, table):
    for name, (result, args) in table.items():
        fn = getattr(lib, name)
        fn.restype, fn.argtypes = result, args


def cannot_watch():
    """Why watching is impossible here, or None."""
    if sys.getwindowsversion().major < 10:
        return f"{NAME} needs Windows 10 or later."
    if os.environ.get("SSH_CONNECTION"):
        return ("This session is running over SSH, so Claude is on a machine that cannot see your screen. "
                "Run Claude Code on the computer you are looking at.")
    return None


class Display:
    """The Windows desktop."""

    fd = None               # Windows has nothing to wait on together with sockets

    def __init__(self, on_lost=None):
        self.user, self.gdi = C.WinDLL("user32", use_last_error=True), C.WinDLL("gdi32")
        self.dwm = C.WinDLL("dwmapi")
        user, gdi = self.user, self.gdi
        _bind(user, {
            "RegisterClassExW": (C.c_ushort, [C.POINTER(WindowClass)]),
            "CreateWindowExW": (P, [U, W.LPCWSTR, W.LPCWSTR, U, I, I, I, I, P, P, P, P]),
            "DefWindowProcW": (LRESULT, [P, U, C.c_size_t, C.c_ssize_t]),
            "DestroyWindow": (I, [P]), "ShowWindow": (I, [P, I]), "IsWindow": (I, [P]),
            "GetWindowLongW": (I, [P, I]), "SetWindowLongW": (I, [P, I, I]),
            "IsWindowVisible": (I, [P]), "IsIconic": (I, [P]),
            "SetWindowPos": (I, [P, P, I, I, I, I, U]),
            "PeekMessageW": (I, [C.POINTER(W.MSG), P, U, U, U]), "TranslateMessage": (I, [C.POINTER(W.MSG)]),
            "DispatchMessageW": (LRESULT, [C.POINTER(W.MSG)]),
            "MsgWaitForMultipleObjects": (U, [U, P, I, U, U]),
            "BeginPaint": (P, [P, C.POINTER(Paint)]), "EndPaint": (I, [P, C.POINTER(Paint)]),
            "GetDC": (P, [P]), "ReleaseDC": (I, [P, P]), "LoadCursorW": (P, [P, P]), "SetCursor": (P, [P]),
            "SetCapture": (P, [P]), "ReleaseCapture": (I, []), "GetCursorPos": (I, [C.POINTER(W.POINT)]),
            "GetKeyState": (C.c_short, [I]), "TrackMouseEvent": (I, [C.POINTER(Track)]),
            "SetForegroundWindow": (I, [P]), "SetFocus": (P, [P]), "GetForegroundWindow": (P, []),
            "RegisterHotKey": (I, [P, I, U, U]), "UnregisterHotKey": (I, [P, I]),
            "EnumWindows": (I, [ENUMWINDOWS, C.c_ssize_t]),
            "GetWindowThreadProcessId": (U, [P, C.POINTER(U)]),
            "GetWindowTextW": (I, [P, W.LPWSTR, I]), "GetClassNameW": (I, [P, W.LPWSTR, I]),
            "GetWindowRect": (I, [P, C.POINTER(W.RECT)]), "GetSystemMetrics": (I, [I]),
            "EnumDisplayMonitors": (I, [P, P, ENUMMONITORS, C.c_ssize_t]),
            "MonitorFromPoint": (P, [W.POINT, U]),
        })
        _bind(gdi, {
            "CreateCompatibleDC": (P, [P]), "DeleteDC": (I, [P]), "DeleteObject": (I, [P]),
            "SelectObject": (P, [P, P]), "GdiFlush": (I, []),
            "CreateDIBSection": (P, [P, C.POINTER(BitmapHead), U, C.POINTER(P), P, U]),
            "BitBlt": (I, [P, I, I, I, I, P, I, I, U]),
        })
        self.dwm.DwmGetWindowAttribute.argtypes = [P, U, P, U]
        try:                # real pixels on every monitor, whatever its scale
            user.SetProcessDpiAwarenessContext.argtypes = [P]
            user.SetProcessDpiAwarenessContext(-4) or user.SetProcessDPIAware()
        except AttributeError:
            user.SetProcessDPIAware()
        self.on_lost = on_lost
        self.queue, self.surfaces, self.cursors = [], {}, {}
        self.inside = None          # our window under the pointer
        self.half = ""              # the first half of a character that came in two
        self.picking = None         # the window that gets Esc and Ctrl+A from everywhere
        self.kind = f"SpectaclesFrame{id(self)}"
        self.unseen = True          # until a window of ours turns out to be visible in captures
        self.shot = None
        self._proc = WNDPROC(self._happened)
        instance = C.WinDLL("kernel32").GetModuleHandleW
        instance.restype, instance.argtypes = P, [P]
        self.instance = instance(None)
        kind = WindowClass(C.sizeof(WindowClass), 0, self._proc, 0, 0, self.instance, None, None, None, None,
                           self.kind, None)
        if not user.RegisterClassExW(C.byref(kind)):
            raise Missing(f"Windows did not allow a window (error {C.get_last_error()}).")

    # where things are

    @property
    def origin(self):
        """The top left of the desktop, which is negative with a monitor left of the main one."""
        return self.user.GetSystemMetrics(76), self.user.GetSystemMetrics(77)

    def size(self):
        return self.user.GetSystemMetrics(78), self.user.GetSystemMetrics(79)

    def _ours(self, r):
        ox, oy = self.origin
        return r.left - ox, r.top - oy, r.right - r.left, r.bottom - r.top

    def monitors(self):
        found = []

        def each(_monitor, _dc, rect, _extra):
            found.append(self._ours(rect.contents))
            return 1
        self.user.EnumDisplayMonitors(None, None, ENUMMONITORS(each), 0)
        return found or [(0, 0) + self.size()]

    def scale(self, monitor):
        ox, oy = self.origin
        handle = self.user.MonitorFromPoint(W.POINT(monitor[0] + ox + 1, monitor[1] + oy + 1), 2)
        x, y = U(96), U(96)
        try:
            C.WinDLL("shcore").GetDpiForMonitor(P(handle), 0, C.byref(x), C.byref(y))
        except (OSError, AttributeError):
            pass
        return min(4.0, max(1.0, x.value / 96))

    # other people's windows

    def attributes(self, win):
        return bool(self.user.IsWindow(win) and self.user.IsWindowVisible(win))

    def rect(self, win):
        """Window rectangle without its invisible borders, or None."""
        r = W.RECT()
        if not self.user.IsWindow(win) or self.user.IsIconic(win):
            return None
        if self.dwm.DwmGetWindowAttribute(win, 9, C.byref(r), C.sizeof(r)) and \
                not self.user.GetWindowRect(win, C.byref(r)):
            return None
        return self._ours(r)

    def title(self, win):
        text = C.create_unicode_buffer(512)
        self.user.GetWindowTextW(win, text, 512)
        return clean_title(text.value)

    def windows(self):
        """Application windows the user can see now, topmost first, as (id, rect)."""
        out, me = [], os.getpid()

        def each(win, _extra):
            owner, cloaked, name = U(), U(), C.create_unicode_buffer(64)
            if not self.user.IsWindowVisible(win) or self.user.IsIconic(win):
                return 1
            self.user.GetWindowThreadProcessId(win, C.byref(owner))
            self.dwm.DwmGetWindowAttribute(win, 14, C.byref(cloaked), 4)
            self.user.GetClassNameW(win, name, 64)
            if owner.value == me or cloaked.value or name.value in FURNITURE or not self.title(win):
                return 1
            rect = self.rect(win)
            if rect and min(rect[2:]) > 1:
                out.append((win, rect))
            return 1
        self.user.EnumWindows(ENUMWINDOWS(each), 0)
        return out

    # our own windows

    def window(self, rect, _events, override=True, cursor=0):
        ox, oy = self.origin
        x, y, w, h = rect
        # A tool window on top of the others that a click does not bring to the front.
        win = self.user.CreateWindowExW(0x08000088, self.kind, NAME, 0x80000000, x + ox, y + oy,
                                        max(1, w), max(1, h), None, None, self.instance, None)
        if not win:
            raise Missing(f"Windows did not allow a window (error {C.get_last_error()}).")
        self.cursors[win] = cursor
        try:                # Windows 10 2004 and later leave these out of every capture
            affinity = self.user.SetWindowDisplayAffinity
            affinity.argtypes, affinity.restype = [P, U], I
            hidden = affinity(win, 0x11)
        except AttributeError:
            hidden = False
        self.unseen = bool(self.unseen and hidden)
        return win

    def cursor(self, shape):
        name = {CURSOR_CROSSHAIR: 32515, CURSOR_HAND: 32649}.get(shape, 32512)
        return self.user.LoadCursorW(None, name)

    def map(self, win):
        self.user.ShowWindow(win, 4)
        self.lift(win)

    def unmap(self, win):
        self.user.ShowWindow(win, 0)

    def lift(self, win):
        self.user.SetWindowPos(win, TOPMOST, 0, 0, 0, 0, NO_SIZE | NO_MOVE | NO_ACTIVATE)

    def move(self, win, rect):
        ox, oy = self.origin
        self.user.SetWindowPos(win, TOPMOST, rect[0] + ox, rect[1] + oy, max(1, rect[2]), max(1, rect[3]), NO_ACTIVATE)

    def destroy(self, win):
        self.surfaces.pop(win, None)
        self.cursors.pop(win, None)
        self.inside = None if self.inside == win else self.inside
        self.user.DestroyWindow(win)

    def flush(self):
        """Show what was drawn."""
        for win, surface in list(self.surfaces.items()):
            if surface.dirty:
                dc = self.user.GetDC(win)
                self._show(surface, dc)
                self.user.ReleaseDC(win, dc)

    def _show(self, surface, dc):
        surface.dirty = False
        self.gdi.BitBlt(dc, 0, 0, surface.width, surface.height, surface.dc, 0, 0, 0xCC0020)

    def sync(self):
        self.flush()
        self._pump()

    def focus(self, win):
        """Let the user type into a window of ours. Clicks alone never take the keyboard away from theirs."""
        style = self.user.GetWindowLongW(win, -20)
        self.user.SetWindowLongW(win, -20, style & ~0x08000000)
        self.user.SetForegroundWindow(win)
        self.user.SetFocus(win)

    def grab_input(self, win):
        """Windows lets nobody take the keyboard, so ask for just the two keys that matter."""
        self.picking = win
        self.focus(win)
        self.user.RegisterHotKey(None, 1, 0x4000, 0x1B)
        self.user.RegisterHotKey(None, 2, 0x4002, 0x41)

    def release_input(self):
        self.picking = None
        self.user.UnregisterHotKey(None, 1)
        self.user.UnregisterHotKey(None, 2)

    # what the user does

    def wait(self, seconds):
        if not self.queue:
            self.user.MsgWaitForMultipleObjects(0, None, 0, int(seconds * 1000), 0x04FF)

    def _pump(self):
        message = W.MSG()
        while self.user.PeekMessageW(C.byref(message), None, 0, 0, 1):
            if message.message == WM_HOTKEY:
                if self.picking:
                    at = W.POINT()
                    self.user.GetCursorPos(C.byref(at))
                    ox, oy = self.origin
                    key, state = (KEY_ESCAPE, 0) if message.wParam == 1 else (KEY_A, STATE_CONTROL)
                    self.queue.append(Event(KEY_PRESS, self.picking, key, state=state, x_root=at.x - ox,
                                            y_root=at.y - oy))
                continue
            self.user.TranslateMessage(C.byref(message))
            self.user.DispatchMessageW(C.byref(message))

    def events(self):
        self._pump()
        self.flush()
        while self.queue:
            yield self.queue.pop(0)

    def _happened(self, win, message, wide, long):
        try:
            answer = self._handle(win, message, wide, long)
        except Exception as error:      # Windows can't take it from here
            print(f"window: {error!r}", file=sys.stderr)
            answer = None
        return self.user.DefWindowProcW(win, message, wide, long) if answer is None else answer

    def _handle(self, win, message, wide, long):
        """What a message to one of our windows gets back, or None for the usual."""
        if message == WM_PAINT:
            paint = Paint()
            dc = self.user.BeginPaint(win, C.byref(paint))
            if win in self.surfaces:
                self._show(self.surfaces[win], dc)
            self.user.EndPaint(win, C.byref(paint))
            return 0
        if message == WM_ERASEBKGND:
            return 1
        if message == WM_MOUSEACTIVATE:
            return 3
        if message == WM_SETCURSOR:
            self.user.SetCursor(self.cursors.get(win) or self.cursor(0))
            return 1
        if message == WM_ENDSESSION and wide and self.on_lost:
            self.on_lost()
        if message in BUTTONS or message == WM_MOUSEMOVE:
            x, y = C.c_short(long & 0xFFFF).value, C.c_short(long >> 16 & 0xFFFF).value
            kind, button = BUTTONS.get(message, (MOTION, 0))
            if kind == BUTTON_PRESS:
                self.user.SetCapture(win)
            elif kind == BUTTON_RELEASE:
                self.user.ReleaseCapture()
            elif self.inside != win:
                self.inside = win
                self.user.TrackMouseEvent(C.byref(Track(C.sizeof(Track), 2, win, 0)))
                self.queue.append(Event(ENTER, win))
            self.queue.append(Event(kind, win, x=x, y=y, detail=button))
            return 0
        if message == WM_MOUSELEAVE:
            self.inside = None
            self.queue.append(Event(LEAVE, win))
            return 0
        if message == WM_KEYDOWN and wide in KEYS:
            self.queue.append(Event(KEY_PRESS, win, KEYS[wide]))
            return 0
        if message == WM_KEYDOWN and wide == 0x41 and self.user.GetKeyState(0x11) < 0:
            self.queue.append(Event(KEY_PRESS, win, KEY_A, state=STATE_CONTROL))
            return 0
        if message == WM_CHAR:
            letter = chr(wide & 0xFFFF)
            if 0xD800 <= wide < 0xDC00:
                self.half = letter
                return 0
            if 0xDC00 <= wide < 0xE000:
                letter = (self.half + letter).encode("utf-16-le", "surrogatepass").decode("utf-16-le", "ignore")
            self.half = ""
            if letter.isprintable():
                self.queue.append(Event(KEY_PRESS, win, text=letter))
            return 0
        return None

    def keysym(self, event):
        return event.key

    def typing(self, _win):
        return self

    def end_typing(self, _context):
        pass

    def typed(self, _context, event):
        return event.text

    # pixels

    def grab_pixels(self, rect):
        """Tightly packed BGRX bytes for a rectangle of the desktop, or None if it failed."""
        x, y, w, h = rect
        if w < 1 or h < 1:
            return None
        if not self.shot or (self.shot.width, self.shot.height) != (w, h):
            if self.shot:
                self.shot.free()
            self.shot = Bitmap(self, w, h)
        ox, oy = self.origin
        screen = self.user.GetDC(None)
        done = self.gdi.BitBlt(self.shot.dc, 0, 0, w, h, screen, x + ox, y + oy, 0xCC0020)
        self.user.ReleaseDC(None, screen)
        self.gdi.GdiFlush()
        return C.string_at(self.shot.bits, w * h * 4) if done else None


class Bitmap:
    """Pixels that Windows can draw on and we can read."""

    def __init__(self, display, width, height):
        self.display, self.dirty = display, False
        self.dc = self.handle = self.image = None
        self.make(width, height)

    def make(self, width, height):
        self.free()
        self.width, self.height = max(1, width), max(1, height)
        gdi, self.bits = self.display.gdi, P()
        head = BitmapHead(C.sizeof(BitmapHead), self.width, -self.height, 1, 32)
        self.dc = gdi.CreateCompatibleDC(None)
        self.handle = gdi.CreateDIBSection(self.dc, C.byref(head), 0, C.byref(self.bits), None, 0)
        if not self.handle:
            raise Missing("Windows has no memory left for a picture of the screen.")
        self.before = gdi.SelectObject(self.dc, self.handle)

    def free(self):
        if self.handle:
            self.display.gdi.SelectObject(self.dc, self.before)
            self.display.gdi.DeleteObject(self.handle)
        if self.dc:
            self.display.gdi.DeleteDC(self.dc)
        self.dc = self.handle = None


class Surface:
    """Something to draw on: a window's bitmap, or pixels in memory."""

    def __init__(self, image, bitmap=None, pixels=None):
        self.image, self.bitmap, self.pixels = image, bitmap, pixels


class Pen:
    """The state of one round of drawing, as cairo keeps it."""

    def __init__(self, graphics, path, brush, surface):
        self.graphics, self.path, self.brush, self.surface = graphics, path, brush, surface
        self.at, self.picture, self.font, self.fill = (0.0, 0.0), None, None, 1
        self.states = []


class RectF(C.Structure):
    _fields_ = [("x", F), ("y", F), ("w", F), ("h", F)]


class Canvas:
    """GDI+ under the names cairo uses. See xlib.py for the original."""

    FORMAT = 0x22009            # 32 bits, blue green red and one unused

    def __init__(self):
        self.g = g = C.WinDLL("gdiplus")
        out = C.POINTER(P)
        _bind(g, {
            "GdiplusStartup": (I, [C.POINTER(C.c_size_t), P, P]),
            "GdipCreateBitmapFromScan0": (I, [I, I, I, I, P, out]), "GdipDisposeImage": (I, [P]),
            "GdipGetImageGraphicsContext": (I, [P, out]), "GdipDeleteGraphics": (I, [P]),
            "GdipFlush": (I, [P, I]), "GdipSetSmoothingMode": (I, [P, I]), "GdipSetPixelOffsetMode": (I, [P, I]),
            "GdipSetInterpolationMode": (I, [P, I]), "GdipSetTextRenderingHint": (I, [P, I]),
            "GdipSaveGraphics": (I, [P, C.POINTER(U)]), "GdipRestoreGraphics": (I, [P, U]),
            "GdipTranslateWorldTransform": (I, [P, F, F, I]), "GdipScaleWorldTransform": (I, [P, F, F, I]),
            "GdipCreateSolidFill": (I, [U, out]), "GdipSetSolidFillColor": (I, [P, U]), "GdipDeleteBrush": (I, [P]),
            "GdipCreatePath": (I, [I, out]), "GdipDeletePath": (I, [P]), "GdipResetPath": (I, [P]),
            "GdipSetPathFillMode": (I, [P, I]), "GdipAddPathRectangle": (I, [P, F, F, F, F]),
            "GdipAddPathLine": (I, [P, F, F, F, F]), "GdipStartPathFigure": (I, [P]),
            "GdipClosePathFigure": (I, [P]), "GdipFillPath": (I, [P, P, P]),
            "GdipSetClipPath": (I, [P, P, I]), "GdipGetVisibleClipBounds": (I, [P, C.POINTER(RectF)]),
            "GdipFillRectangle": (I, [P, P, F, F, F, F]),
            "GdipCreateImageAttributes": (I, [out]), "GdipSetImageAttributesWrapMode": (I, [P, I, U, I]),
            "GdipDrawImageRectRect": (I, [P, P] + [F] * 8 + [I, P, P, P]),
            "GdipCreateFontFamilyFromName": (I, [W.LPCWSTR, P, out]),
            "GdipGetGenericFontFamilySansSerif": (I, [out]), "GdipCreateFont": (I, [P, F, I, I, out]),
            "GdipGetEmHeight": (I, [P, I, C.POINTER(C.c_uint16)]),
            "GdipGetCellAscent": (I, [P, I, C.POINTER(C.c_uint16)]),
            "GdipStringFormatGetGenericTypographic": (I, [out]), "GdipCloneStringFormat": (I, [P, out]),
            "GdipSetStringFormatFlags": (I, [P, I]),
            "GdipDrawString": (I, [P, W.LPCWSTR, I, P, C.POINTER(RectF), P, P]),
            "GdipMeasureString": (I, [P, W.LPCWSTR, I, P, C.POINTER(RectF), P, C.POINTER(RectF), P, P]),
        })
        token, start = C.c_size_t(), (C.c_uint64 * 3)(1, 0, 0)
        if g.GdiplusStartup(C.byref(token), start, None):
            raise Missing("Windows could not start its drawing library (GDI+).")
        self.edges = self._new("CreateImageAttributes")
        g.GdipSetImageAttributesWrapMode(self.edges, 3, 0, 0)       # no dark seam around scaled pictures
        plain = self._new("StringFormatGetGenericTypographic")
        self.format = self._new("CloneStringFormat", plain)
        g.GdipSetStringFormatFlags(self.format, 0x4 | 0x800 | 0x1000 | 0x4000)     # as wide as it is, on one line
        try:
            self.family = self._new("CreateFontFamilyFromName", "Segoe UI", None)
        except Missing:
            self.family = self._new("GetGenericFontFamilySansSerif")
        self.fonts = {}

    def _new(self, name, *args):
        made = P()
        if getattr(self.g, "Gdip" + name)(*args, C.byref(made)):
            raise Missing(f"Windows could not draw ({name}).")
        return made

    # surfaces

    def window_surface(self, display, win, width, height):
        bitmap = Bitmap(display, width, height)
        display.surfaces[win] = bitmap
        return self._over(bitmap)

    def _over(self, bitmap):
        return Surface(self._new("CreateBitmapFromScan0", bitmap.width, bitmap.height, bitmap.width * 4, self.FORMAT,
                                 bitmap.bits), bitmap)

    def window_resize(self, surface, width, height):
        if (surface.bitmap.width, surface.bitmap.height) != (max(1, width), max(1, height)):
            self.g.GdipDisposeImage(surface.image)
            surface.bitmap.make(width, height)
            surface.image = self._over(surface.bitmap).image

    def similar(self, _surface, width, height):
        return self.image(bytearray(width * height * 4), width, height)

    def image(self, pixels, width, height):
        """A surface over BGRX pixels. A bytearray can be drawn on; bytes are only read."""
        address = (C.addressof((C.c_char * len(pixels)).from_buffer(pixels)) if isinstance(pixels, bytearray)
                   else C.cast(C.c_char_p(pixels), P))
        return Surface(self._new("CreateBitmapFromScan0", width, height, width * 4, self.FORMAT, address),
                       pixels=pixels)

    def surface_flush(self, _surface):
        pass

    def surface_destroy(self, surface):
        self.g.GdipDisposeImage(surface.image)
        if surface.bitmap:
            surface.bitmap.free()
            for win, bitmap in list(surface.bitmap.display.surfaces.items()):
                if bitmap is surface.bitmap:
                    del surface.bitmap.display.surfaces[win]

    # drawing

    def create(self, surface):
        graphics = self._new("GetImageGraphicsContext", surface.image)
        self.g.GdipSetSmoothingMode(graphics, 4)
        self.g.GdipSetPixelOffsetMode(graphics, 4)
        self.g.GdipSetInterpolationMode(graphics, 6)
        self.g.GdipSetTextRenderingHint(graphics, 4)
        return Pen(graphics, self._new("CreatePath", 1), self._new("CreateSolidFill", 0xFF000000), surface)

    def destroy(self, cr):
        self.g.GdipFlush(cr.graphics, 1)
        self.g.GdipDeletePath(cr.path)
        self.g.GdipDeleteBrush(cr.brush)
        self.g.GdipDeleteGraphics(cr.graphics)
        if cr.surface.bitmap:
            cr.surface.bitmap.dirty = True

    def save(self, cr):
        state = U()
        self.g.GdipSaveGraphics(cr.graphics, C.byref(state))
        cr.states.append(state)

    def restore(self, cr):
        self.g.GdipRestoreGraphics(cr.graphics, cr.states.pop())

    def translate(self, cr, x, y):
        self.g.GdipTranslateWorldTransform(cr.graphics, x, y, 0)

    def scale(self, cr, x, y):
        self.g.GdipScaleWorldTransform(cr.graphics, x, y, 0)

    def set_source_rgba(self, cr, r, g, b, a):
        a, r, g, b = (round(v * 255) for v in (a, r, g, b))
        cr.picture = None
        self.g.GdipSetSolidFillColor(cr.brush, a << 24 | r << 16 | g << 8 | b)

    def set_source_surface(self, cr, surface, x, y):
        cr.picture = (surface, x, y)

    def set_fill_rule(self, cr, rule):
        cr.fill = 0 if rule else 1

    def rectangle(self, cr, x, y, w, h):
        self.g.GdipAddPathRectangle(cr.path, x, y, w, h)

    def move_to(self, cr, x, y):
        self.g.GdipStartPathFigure(cr.path)
        cr.at = (x, y)

    def line_to(self, cr, x, y):
        self.g.GdipAddPathLine(cr.path, *cr.at, x, y)
        cr.at = (x, y)

    def close_path(self, cr):
        self.g.GdipClosePathFigure(cr.path)

    def clip(self, cr):
        self.g.GdipSetClipPath(cr.graphics, cr.path, 1)
        self.g.GdipResetPath(cr.path)

    def fill(self, cr):
        self.g.GdipSetPathFillMode(cr.path, cr.fill)
        self.g.GdipFillPath(cr.graphics, cr.brush, cr.path)
        self.g.GdipResetPath(cr.path)

    def paint(self, cr):
        if cr.picture:
            surface, x, y = cr.picture
            w, h = I(), I()
            self.g.GdipGetImageWidth(surface.image, C.byref(w))
            self.g.GdipGetImageHeight(surface.image, C.byref(h))
            self.g.GdipDrawImageRectRect(cr.graphics, surface.image, x, y, w.value, h.value, 0, 0, w.value, h.value, 2,
                                         self.edges, None, None)
            return
        all_of_it = RectF()
        self.g.GdipGetVisibleClipBounds(cr.graphics, C.byref(all_of_it))
        # These bounds can lie half a pixel inside. The clip keeps the extra pixel off everything else.
        self.g.GdipFillRectangle(cr.graphics, cr.brush, all_of_it.x - 1, all_of_it.y - 1, all_of_it.w + 2,
                                 all_of_it.h + 2)

    # text

    def font(self, cr, size, bold=False):
        key = (round(size, 1), int(bold))
        if key not in self.fonts:
            em, up = C.c_uint16(1), C.c_uint16(1)
            self.g.GdipGetEmHeight(self.family, key[1], C.byref(em))
            self.g.GdipGetCellAscent(self.family, key[1], C.byref(up))
            self.fonts[key] = self._new("CreateFont", self.family, key[0], key[1], 2), key[0] * up.value / em.value
        cr.font = self.fonts[key]

    def text_width(self, cr, text):
        room, out = RectF(0, 0, 1e6, 1e6), RectF()
        self.g.GdipMeasureString(cr.graphics, text, -1, cr.font[0], C.byref(room), self.format, C.byref(out), None, None)
        return out.w

    def text(self, cr, x, y, text, rgb, alpha=1.0):
        self.set_source_rgba(cr, *rgb, alpha)
        room = RectF(x, y - cr.font[1], 1e6, 1e6)
        self.g.GdipDrawString(cr.graphics, text, -1, cr.font[0], C.byref(room), self.format, cr.brush)
