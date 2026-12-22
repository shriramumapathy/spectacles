"""The small part of Xlib and cairo this plugin needs, through ctypes."""

import ctypes as C
import ctypes.util
import select
import time

from . import NAME
from .desk import MASK_MOTION, MASK_PRESS, MASK_RELEASE, Missing, clean_title
from .packages import advice

ulong, long_, uint, int_ = C.c_ulong, C.c_long, C.c_uint, C.c_int
P = C.c_void_p


def _load(name, soname, part):
    for candidate in (soname, ctypes.util.find_library(name)):
        if candidate:
            try:
                return C.CDLL(candidate)
            except OSError:
                pass
    raise Missing(f"{soname} is missing. {advice(part)}")


def on_screen(monitors, width, height):
    """Only what the screen really has. Xvfb 26 reports a monitor taller than its screen."""
    out = [(x, y, min(w, width - x), min(h, height - y)) for x, y, w, h in monitors]
    return [m for m in out if m[2] > 0 and m[3] > 0] or [(0, 0, width, height)]


class SetWindowAttributes(C.Structure):
    _fields_ = [
        ("background_pixmap", ulong), ("background_pixel", ulong), ("border_pixmap", ulong),
        ("border_pixel", ulong), ("bit_gravity", int_), ("win_gravity", int_),
        ("backing_store", int_), ("backing_planes", ulong), ("backing_pixel", ulong),
        ("save_under", int_), ("event_mask", long_), ("do_not_propagate_mask", long_),
        ("override_redirect", int_), ("colormap", ulong), ("cursor", ulong),
    ]


class WindowAttributes(C.Structure):
    _fields_ = [
        ("x", int_), ("y", int_), ("width", int_), ("height", int_), ("border_width", int_),
        ("depth", int_), ("visual", P), ("root", ulong), ("klass", int_), ("bit_gravity", int_),
        ("win_gravity", int_), ("backing_store", int_), ("backing_planes", ulong),
        ("backing_pixel", ulong), ("save_under", int_), ("colormap", ulong),
        ("map_installed", int_), ("map_state", int_), ("all_event_masks", long_),
        ("your_event_mask", long_), ("do_not_propagate_mask", long_), ("override_redirect", int_),
        ("screen", P),
    ]


class InputEvent(C.Structure):
    """Key, button and motion events share this layout; detail is keycode or button."""
    _fields_ = [
        ("type", int_), ("serial", ulong), ("send_event", int_), ("display", P), ("window", ulong),
        ("root", ulong), ("subwindow", ulong), ("time", ulong), ("x", int_), ("y", int_),
        ("x_root", int_), ("y_root", int_), ("state", uint), ("detail", uint), ("same_screen", int_),
    ]


class AnyEvent(C.Structure):
    _fields_ = [("type", int_), ("serial", ulong), ("send_event", int_), ("display", P), ("window", ulong)]


class ClientMessage(C.Structure):
    _fields_ = AnyEvent._fields_ + [("message", ulong), ("format", int_), ("data", long_ * 5)]


class Event(C.Union):
    _fields_ = [("type", int_), ("any", AnyEvent), ("input", InputEvent), ("client", ClientMessage), ("pad", long_ * 24)]


class ErrorEvent(C.Structure):
    _fields_ = [("type", int_), ("display", P), ("resourceid", ulong), ("serial", ulong),
                ("error_code", C.c_ubyte), ("request_code", C.c_ubyte), ("minor_code", C.c_ubyte)]


class ImageHead(C.Structure):
    """The leading public fields of XImage."""
    _fields_ = [
        ("width", int_), ("height", int_), ("xoffset", int_), ("format", int_), ("data", P),
        ("byte_order", int_), ("bitmap_unit", int_), ("bitmap_bit_order", int_), ("bitmap_pad", int_),
        ("depth", int_), ("bytes_per_line", int_), ("bits_per_pixel", int_), ("red_mask", ulong),
        ("green_mask", ulong), ("blue_mask", ulong), ("obdata", P), ("create_image", P),
        ("destroy_image", C.CFUNCTYPE(int_, P)),
    ]


class MonitorInfo(C.Structure):
    _fields_ = [("name", ulong), ("primary", int_), ("automatic", int_), ("noutput", int_),
                ("x", int_), ("y", int_), ("width", int_), ("height", int_), ("mwidth", int_),
                ("mheight", int_), ("outputs", P)]


class TextExtents(C.Structure):
    _fields_ = [(n, C.c_double) for n in
                ("x_bearing", "y_bearing", "width", "height", "x_advance", "y_advance")]


CW_BACK_PIXEL, CW_OVERRIDE, CW_EVENTS, CW_CURSOR = 2, 1 << 9, 1 << 11, 1 << 14
ZPIXMAP, ALL_PLANES, VIEWABLE = 2, 0xFFFFFFFFFFFFFFFF, 2

_ERROR_HANDLER = C.CFUNCTYPE(int_, P, C.POINTER(ErrorEvent))
_IO_HANDLER = C.CFUNCTYPE(int_, P)


def _bind(lib, table):
    for name, (res, args) in table.items():
        fn = getattr(lib, name)
        fn.restype, fn.argtypes = res, args


class Display:
    """A connection to the X server (or to XWayland)."""

    unseen = False          # our own windows show up in what we capture

    def __init__(self, on_lost=None):
        self.x = x = _load("X11", "libX11.so.6", "x11")
        self.rr = _load("Xrandr", "libXrandr.so.2", "xrandr")
        d, w = P, ulong
        _bind(x, {
            "XOpenDisplay": (P, [C.c_char_p]), "XDefaultRootWindow": (w, [d]),
            "XDefaultScreen": (int_, [d]), "XDefaultVisual": (P, [d, int_]),
            "XConnectionNumber": (int_, [d]), "XPending": (int_, [d]),
            "XNextEvent": (int_, [d, C.POINTER(Event)]), "XFlush": (int_, [d]),
            "XSync": (int_, [d, int_]), "XMapWindow": (int_, [d, w]), "XMapRaised": (int_, [d, w]),
            "XUnmapWindow": (int_, [d, w]), "XDestroyWindow": (int_, [d, w]),
            "XRaiseWindow": (int_, [d, w]),
            "XSendEvent": (int_, [d, w, int_, long_, C.POINTER(Event)]),
            "XMoveResizeWindow": (int_, [d, w, int_, int_, uint, uint]),
            "XCreateWindow": (w, [d, w, int_, int_, uint, uint, uint, int_, uint, P, ulong,
                                  C.POINTER(SetWindowAttributes)]),
            "XGetWindowAttributes": (int_, [d, w, C.POINTER(WindowAttributes)]),
            "XTranslateCoordinates": (int_, [d, w, w, int_, int_, C.POINTER(int_), C.POINTER(int_),
                                             C.POINTER(w)]),
            "XGetImage": (C.POINTER(ImageHead), [d, w, int_, int_, uint, uint, ulong, int_]),
            "XGrabPointer": (int_, [d, w, int_, uint, int_, int_, w, w, ulong]),
            "XGrabKeyboard": (int_, [d, w, int_, int_, int_, ulong]),
            "XUngrabPointer": (int_, [d, ulong]), "XUngrabKeyboard": (int_, [d, ulong]),
            "XCreateFontCursor": (w, [d, uint]),
            "XLookupKeysym": (ulong, [C.POINTER(InputEvent), int_]),
            "XInternAtom": (ulong, [d, C.c_char_p, int_]),
            "XGetWindowProperty": (int_, [d, w, ulong, long_, long_, int_, ulong, C.POINTER(ulong),
                                          C.POINTER(int_), C.POINTER(ulong), C.POINTER(ulong),
                                          C.POINTER(P)]),
            "XChangeProperty": (int_, [d, w, ulong, ulong, int_, int_, P, int_]),
            "XStoreName": (int_, [d, w, C.c_char_p]), "XFree": (int_, [P]),
            "XResourceManagerString": (C.c_char_p, [d]),
            "XSetErrorHandler": (P, [_ERROR_HANDLER]), "XSetIOErrorHandler": (P, [_IO_HANDLER]),
            "XCloseDisplay": (int_, [d]),
            "XSetInputFocus": (int_, [d, w, int_, ulong]),
            "XSetLocaleModifiers": (C.c_char_p, [C.c_char_p]),
            "XOpenIM": (P, [d, P, P, P]), "XFilterEvent": (int_, [C.POINTER(Event), w]),
            "XSetICFocus": (None, [P]), "XDestroyIC": (None, [P]),
            "Xutf8LookupString": (int_, [P, C.POINTER(InputEvent), P, int_, C.POINTER(ulong), C.POINTER(int_)]),
        })
        _bind(self.rr, {
            "XRRGetMonitors": (C.POINTER(MonitorInfo), [d, w, int_, C.POINTER(int_)]),
            "XRRFreeMonitors": (None, [C.POINTER(MonitorInfo)]),
        })
        self.d = x.XOpenDisplay(None)
        if not self.d:
            raise ConnectionError("no X display")
        # A window can vanish between listing and asking about it. That is
        # normal, so errors are counted rather than fatal.
        self.errors = 0
        self._on_error = _ERROR_HANDLER(self._count_error)
        x.XSetErrorHandler(self._on_error)
        self._on_io = _IO_HANDLER(lambda _d: (on_lost and on_lost(), 0)[1])
        x.XSetIOErrorHandler(self._on_io)
        self.root = x.XDefaultRootWindow(self.d)
        self.screen = x.XDefaultScreen(self.d)
        self.visual = x.XDefaultVisual(self.d, self.screen)
        self.fd = x.XConnectionNumber(self.d)

    def _count_error(self, _display, _event):
        self.errors += 1
        return 0

    def size(self):
        a = self.attributes(self.root)
        return a.width, a.height

    def attributes(self, win):
        a = WindowAttributes()
        return a if self.x.XGetWindowAttributes(self.d, win, C.byref(a)) else None

    def rect(self, win):
        """Window rectangle in root coordinates, or None."""
        a = self.attributes(win)
        if not a:
            return None
        x, y, child = int_(), int_(), ulong()
        if not self.x.XTranslateCoordinates(self.d, win, self.root, 0, 0, C.byref(x), C.byref(y),
                                            C.byref(child)):
            return None
        return x.value, y.value, a.width, a.height

    def monitors(self):
        n = int_()
        found = self.rr.XRRGetMonitors(self.d, self.root, 1, C.byref(n))
        out = [(m.x, m.y, m.width, m.height) for m in found[:n.value]] if found else []
        if found:
            self.rr.XRRFreeMonitors(found)
        return on_screen(out, *self.size())

    def atom(self, name):
        return self.x.XInternAtom(self.d, name.encode(), 0)

    def numbers(self, win, name):
        """A window property made of numbers (atoms, windows, counts)."""
        kind, fmt, count, rest, data = ulong(), int_(), ulong(), ulong(), P()
        self.x.XGetWindowProperty(self.d, win, self.atom(name), 0, 4096, 0, 0, C.byref(kind), C.byref(fmt),
                                  C.byref(count), C.byref(rest), C.byref(data))
        if not data:
            return []
        found = C.cast(data, C.POINTER(ulong))[:count.value] if fmt.value == 32 else []
        self.x.XFree(data)
        return found

    def title(self, win):
        """The title of a window, without counters and symbols at the front."""
        kind, fmt, count, rest, data = ulong(), int_(), ulong(), ulong(), P()
        self.x.XGetWindowProperty(self.d, win, self.atom("_NET_WM_NAME"), 0, 256, 0, 0, C.byref(kind),
                                  C.byref(fmt), C.byref(count), C.byref(rest), C.byref(data))
        if not data:
            return ""
        raw = C.string_at(data, count.value) if fmt.value == 8 else b""
        self.x.XFree(data)
        return clean_title(raw.decode("utf-8", "ignore"))

    def windows(self):
        """Application windows the user can see now, topmost first, as (id, rect)."""
        desktop = self.numbers(self.root, "_NET_CURRENT_DESKTOP")
        hidden = self.atom("_NET_WM_STATE_HIDDEN")
        out = []
        for win in reversed(self.numbers(self.root, "_NET_CLIENT_LIST_STACKING")):
            a = self.attributes(win)
            if not a or a.map_state != VIEWABLE or hidden in self.numbers(win, "_NET_WM_STATE"):
                continue
            on = self.numbers(win, "_NET_WM_DESKTOP")
            if desktop and on and on[0] not in (desktop[0], 0xFFFFFFFF, 0xFFFFFFFFFFFFFFFF):
                continue
            rect = self.rect(win)
            if rect:
                out.append((win, rect))
        return out

    def scale(self, monitor):
        """UI scale from the desktop's font DPI, or a guess from the monitor height when none is set."""
        scale = self._font_scale()
        return scale if scale > 1 else max(1.0, round(monitor[3] / 1200 * 2) / 2)

    def _font_scale(self):
        text = self.x.XResourceManagerString(self.d) or b""
        for line in text.decode("latin-1").splitlines():
            if line.lower().startswith("xft.dpi:"):
                try:
                    return min(4.0, max(1.0, float(line.split(":")[1]) / 96))
                except ValueError:
                    break
        return 1.0

    def window(self, rect, events, override=True, cursor=0):
        x, y, w, h = rect
        attrs = SetWindowAttributes(background_pixel=0, override_redirect=int(override),
                                    event_mask=events, cursor=cursor)
        mask = CW_BACK_PIXEL | CW_OVERRIDE | CW_EVENTS | (CW_CURSOR if cursor else 0)
        win = self.x.XCreateWindow(self.d, self.root, x, y, max(1, w), max(1, h), 0, 0, 1, None,
                                   mask, C.byref(attrs))
        self.x.XStoreName(self.d, win, NAME.encode())
        return win

    def map(self, win):
        self.x.XMapRaised(self.d, win)

    def unmap(self, win):
        self.x.XUnmapWindow(self.d, win)

    def lift(self, win):
        self.x.XRaiseWindow(self.d, win)

    def move(self, win, rect):
        self.x.XMoveResizeWindow(self.d, win, *rect)

    def destroy(self, win):
        self.x.XDestroyWindow(self.d, win)

    def flush(self):
        self.x.XFlush(self.d)

    def sync(self):
        self.x.XSync(self.d, 0)

    def wait(self, seconds):
        """Until something happens, or that long."""
        select.select([self.fd], [], [], seconds)

    def focus(self, win):
        self.x.XSetInputFocus(self.d, win, 1, 0)

    def grab_input(self, win):
        """All clicks and keys go to this window."""
        for _ in range(40):
            mouse = self.x.XGrabPointer(self.d, win, 0, MASK_PRESS | MASK_RELEASE | MASK_MOTION, 1, 1, 0, 0, 0)
            keys = self.x.XGrabKeyboard(self.d, win, 0, 1, 1, 0)
            if mouse == 0 and keys == 0:
                return
            time.sleep(0.05)

    def release_input(self):
        self.x.XUngrabPointer(self.d, 0)
        self.x.XUngrabKeyboard(self.d, 0)

    def make_fullscreen(self, win):
        """Before the window is on the screen."""
        self._state(win, "_NET_WM_STATE_FULLSCREEN")

    def ask_fullscreen(self, win):
        """Once it is on the screen. Some Wayland desktops only listen then."""
        event = Event()
        event.client.type, event.client.window, event.client.format = 33, win, 32
        event.client.message = self.atom("_NET_WM_STATE")
        event.client.data[:] = 1, self.atom("_NET_WM_STATE_FULLSCREEN"), 0, 1, 0      # 1: add, 1: from a program
        self.x.XSendEvent(self.d, self.root, 0, 1 << 19 | 1 << 20, C.byref(event))    # what window managers read

    def make_floating(self, win):
        """A small window without a title bar that the desktop leaves where we put it."""
        self._state(win, "_NET_WM_STATE_ABOVE")
        self._numbers(win, "_NET_WM_WINDOW_TYPE", 4, self.atom("_NET_WM_WINDOW_TYPE_DIALOG"))
        self._numbers(win, "_MOTIF_WM_HINTS", self.atom("_MOTIF_WM_HINTS"), 2, 0, 0, 0, 0)

    def place(self, win, rect):
        """Ask the window manager to respect this position and size."""
        x, y, w, h = rect
        position, size, fixed = 1 | 4, 2 | 8, 16 | 32       # by the user and the program, no resizing
        self._numbers(win, "WM_NORMAL_HINTS", 41, position | size | fixed, x, y, w, h, w, h, w, h,
                      0, 0, 0, 0, 0, 0, 0, 0, 1)

    def _state(self, win, name):
        self._numbers(win, "_NET_WM_STATE", 4, self.atom(name))

    def _numbers(self, win, name, kind, *values):
        """Set a property. Kind 4 is ATOM, 41 is WM_SIZE_HINTS."""
        self.x.XChangeProperty(self.d, win, self.atom(name), kind, 32, 0,
                               (ulong * len(values))(*values), len(values))

    def cursor(self, shape):
        return self.x.XCreateFontCursor(self.d, shape)

    def grab_pixels(self, rect):
        """Tightly packed BGRX bytes for a root rectangle, or None if it failed."""
        x, y, w, h = rect
        image = self.x.XGetImage(self.d, self.root, x, y, w, h, ALL_PLANES, ZPIXMAP)
        if not image:
            return None
        head = image.contents
        try:
            if (head.bits_per_pixel, head.byte_order, head.red_mask) != (32, 0, 0xFF0000):
                raise Missing(f"This display uses an unsupported color format ({head.depth}-bit). "
                              "A standard 24-bit desktop is needed.")
            raw = C.string_at(head.data, head.bytes_per_line * h)
            if head.bytes_per_line != w * 4:
                raw = b"".join(raw[r * head.bytes_per_line:r * head.bytes_per_line + w * 4]
                               for r in range(h))
            return raw
        finally:
            head.destroy_image(C.cast(image, P))

    def events(self):
        while self.x.XPending(self.d):
            event = Event()
            self.x.XNextEvent(self.d, C.byref(event))
            if getattr(self, "im", None) and self.x.XFilterEvent(C.byref(event), 0):
                continue
            yield event

    def typing(self, win):
        """Start text input on a window, with the user's own input method where possible."""
        import locale
        try:
            locale.setlocale(locale.LC_CTYPE, "")
        except locale.Error:
            pass
        self.x.XSetLocaleModifiers(b"")
        if not getattr(self, "im", None):
            self.im = self.x.XOpenIM(self.d, None, None, None)
        if not self.im:
            return None
        make = self.x.XCreateIC
        make.restype = P
        context = make(P(self.im), C.c_char_p(b"inputStyle"), ulong(0x0408), C.c_char_p(b"clientWindow"),
                       ulong(win), P(None))
        if context:
            self.x.XSetICFocus(context)
        return context

    def end_typing(self, context):
        self.x.XDestroyIC(context)

    def typed(self, context, event):
        """The text of a key press."""
        if not context:
            key = self.keysym(event)
            return chr(key) if 0x20 <= key < 0x100 else ""
        buffer, key, status = C.create_string_buffer(256), ulong(), int_()
        size = self.x.Xutf8LookupString(context, C.byref(event.input), buffer, 255, C.byref(key), C.byref(status))
        text = buffer.raw[:max(0, size)].decode("utf-8", "ignore")
        return "".join(c for c in text if c.isprintable())

    def keysym(self, event):
        return self.x.XLookupKeysym(C.byref(event.input), 0)


class Canvas:
    """Thin wrapper: cairo.fn(cr, ...) calls cairo_fn with the right types."""

    def __init__(self):
        self.lib = lib = _load("cairo", "libcairo.so.2", "cairo")
        f = C.c_double
        _bind(lib, {
            "cairo_xlib_surface_create": (P, [P, ulong, P, int_, int_]),
            "cairo_xlib_surface_set_size": (None, [P, int_, int_]),
            "cairo_image_surface_create_for_data": (P, [P, int_, int_, int_, int_]),
            "cairo_surface_create_similar": (P, [P, int_, int_, int_]),
            "cairo_surface_destroy": (None, [P]), "cairo_surface_flush": (None, [P]),
            "cairo_create": (P, [P]), "cairo_destroy": (None, [P]),
            "cairo_save": (None, [P]), "cairo_restore": (None, [P]),
            "cairo_set_source_rgba": (None, [P, f, f, f, f]),
            "cairo_set_source_surface": (None, [P, P, f, f]),
            "cairo_scale": (None, [P, f, f]), "cairo_translate": (None, [P, f, f]),
            "cairo_rectangle": (None, [P, f, f, f, f]), "cairo_clip": (None, [P]),
            "cairo_move_to": (None, [P, f, f]), "cairo_line_to": (None, [P, f, f]),
            "cairo_close_path": (None, [P]), "cairo_fill": (None, [P]), "cairo_paint": (None, [P]),
            "cairo_set_fill_rule": (None, [P, int_]),
            "cairo_select_font_face": (None, [P, C.c_char_p, int_, int_]),
            "cairo_set_font_size": (None, [P, f]), "cairo_show_text": (None, [P, C.c_char_p]),
            "cairo_text_extents": (None, [P, C.c_char_p, C.POINTER(TextExtents)]),
        })

    def __getattr__(self, name):
        return getattr(self.lib, "cairo_" + name)

    def window_surface(self, display, win, width, height):
        return self.xlib_surface_create(display.d, win, display.visual, width, height)

    def window_resize(self, surface, width, height):
        self.xlib_surface_set_size(surface, width, height)

    def similar(self, surface, width, height):
        """Somewhere to draw before it is shown."""
        return self.surface_create_similar(surface, 0x1000, width, height)

    def image(self, pixels, width, height):
        """A surface over BGRX pixels. A bytearray can be drawn on; bytes are only read.
        The caller keeps the pixels alive until the surface is destroyed."""
        if isinstance(pixels, bytearray):
            address = C.addressof((C.c_char * len(pixels)).from_buffer(pixels))
        else:
            address = C.cast(C.c_char_p(pixels), P)
        return self.image_surface_create_for_data(address, 1, width, height, width * 4)

    def font(self, cr, size, bold=False):
        self.select_font_face(cr, b"sans-serif", 0, int(bold))
        self.set_font_size(cr, size)

    def text_width(self, cr, text):
        e = TextExtents()
        self.text_extents(cr, text.encode(), C.byref(e))
        return e.x_advance

    def text(self, cr, x, y, text, rgb, alpha=1.0):
        self.set_source_rgba(cr, *rgb, alpha)
        self.move_to(cr, x, y)
        self.show_text(cr, text.encode())
