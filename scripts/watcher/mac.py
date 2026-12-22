"""macOS: windows and input through AppKit, pixels through ScreenCaptureKit,
drawing through Core Graphics and Core Text. All of it comes with macOS."""

import ctypes as C
import os
import time

from . import NAME, objc
from .desk import (BUTTON_PRESS, BUTTON_RELEASE, CURSOR_CROSSHAIR, ENTER, KEY_A, KEY_BACKSPACE, KEY_ESCAPE,
                   KEY_KEYPAD_ENTER, KEY_PRESS, KEY_RETURN, LEAVE, MOTION, STATE_CONTROL, Event, Missing, clean_title)
from .objc import P, Matrix, Point, Pool, Rect, bind, cls, release, send, string, text

D = C.c_double
KEYS = {53: KEY_ESCAPE, 36: KEY_RETURN, 76: KEY_KEYPAD_ENTER, 51: KEY_BACKSPACE}
BUTTONS = {1: (BUTTON_PRESS, 1), 2: (BUTTON_RELEASE, 1), 3: (BUTTON_PRESS, 3), 4: (BUTTON_RELEASE, 3)}
KEY_DOWN, KEY_UP = 10, 11
MOVES = {5, 6, 7, 8, 9}         # the pointer is followed another way
CONTROL_OR_COMMAND = 1 << 18 | 1 << 20
ON_SCREEN, WITHOUT_DESKTOP, THIS_ONE = 1, 16, 8
ABOVE_ALL = 1000                # where the screen saver goes
EVERYWHERE = 1 | 1 << 4 | 1 << 6 | 1 << 8       # on every space, also next to a full screen app


def cannot_watch():
    """Why watching is impossible here, or None."""
    if os.environ.get("SSH_CONNECTION"):
        return ("This session is running over SSH, so Claude is on a machine that cannot see your screen. "
                "Run Claude Code on the computer you are looking at.")
    if objc.version() < (12, 3):
        return f"{NAME} needs macOS 12.3 or later."
    return None


class Display:
    """The Mac desktop. Counted in points, from the top left of all displays together."""

    fd = None               # clicks arrive in a queue of AppKit's own
    unseen = False          # set by MacSource, once it knows

    def __init__(self, on_lost=None):
        self.kit, self.cg = objc.framework("AppKit"), objc.framework("CoreGraphics")
        self.cf = objc.framework("CoreFoundation")
        objc.framework("QuartzCore")
        bind(self.cg, {
            "CGGetActiveDisplayList": (C.c_int32, [C.c_uint32, C.POINTER(C.c_uint32), C.POINTER(C.c_uint32)]),
            "CGDisplayBounds": (Rect, [C.c_uint32]), "CGMainDisplayID": (C.c_uint32, []),
            "CGWindowListCopyWindowInfo": (P, [C.c_uint32, C.c_uint32]),
            "CGRectMakeWithDictionaryRepresentation": (C.c_bool, [P, C.POINTER(Rect)]),
            "CGEventCreate": (P, [P]), "CGEventGetLocation": (Point, [P]),
        })
        bind(self.cf, {"CFRelease": (None, [P])})
        self.surfaces, self.rects, self.shapes, self.queue = {}, {}, {}, []
        self.pointer, self.inside, self.picking, self.listed = None, None, None, (0.0, [])
        with Pool():
            self.app = send(cls("NSApplication"), "sharedApplication")
            send(self.app, "setActivationPolicy:", 1, res=C.c_bool, kinds=(C.c_long,))      # no icon in the Dock
            send(self.app, "finishLaunching", res=None)
            # Without this, macOS slows us down as soon as nobody looks at us.
            send(send(send(cls("NSProcessInfo"), "processInfo"), "beginActivityWithOptions:reason:", 0x00EFFFFF,
                      string("Watching the box you chose"), kinds=(C.c_uint64, P)), "retain")
            self.mode = send(string("kCFRunLoopDefaultMode"), "retain")
            self.names = {n: send(string("kCGWindow" + n), "retain")
                          for n in ("Number", "Bounds", "OwnerPID", "Layer", "Name", "Alpha")}
        self.kind = objc.make_class(f"SpectaclesPanel{id(self)}", "NSPanel", {
            "canBecomeKeyWindow": (C.c_bool, [], b"B@:", lambda _me: True),
            "canBecomeMainWindow": (C.c_bool, [], b"B@:", lambda _me: False)})

    # where things are

    def displays(self):
        """[(number, rectangle)], with positions as macOS counts them."""
        found, count = (C.c_uint32 * 16)(), C.c_uint32()
        self.cg.CGGetActiveDisplayList(16, found, C.byref(count))
        out = []
        for number in list(found)[:count.value] or [self.cg.CGMainDisplayID()]:
            r = self.cg.CGDisplayBounds(number)
            out.append((number, (round(r.x), round(r.y), round(r.w), round(r.h))))
        return out

    @property
    def origin(self):
        """The top left of the desktop, which is negative with a display left of the main one."""
        rects = [rect for _number, rect in self.displays()]
        return min(r[0] for r in rects), min(r[1] for r in rects)

    def size(self):
        rects, (ox, oy) = self.monitors(), (0, 0)
        return max(r[0] + r[2] for r in rects) - ox, max(r[1] + r[3] for r in rects) - oy

    def monitors(self):
        ox, oy = self.origin
        return [(x - ox, y - oy, w, h) for _number, (x, y, w, h) in self.displays()]

    def scale(self, _monitor):
        return 1.0              # points are the same size everywhere

    def at(self):
        """Where the pointer is."""
        event = self.cg.CGEventCreate(None)
        where = self.cg.CGEventGetLocation(event)
        self.cf.CFRelease(event)
        ox, oy = self.origin
        return int(where.x - ox), int(where.y - oy)

    # other people's windows

    def _info(self, options, win=0):
        """[(number, rectangle, owner, layer, alpha, title)], topmost first."""
        found = self.cg.CGWindowListCopyWindowInfo(options, win)
        if not found:
            return []
        out, (ox, oy) = [], self.origin
        with Pool():
            for one in objc.items(found):
                def number(name, res=C.c_long, how="integerValue"):
                    value = send(one, "objectForKey:", self.names[name])
                    return send(value, how, res=res) if value else 0
                r = Rect()
                bounds = send(one, "objectForKey:", self.names["Bounds"])
                if bounds and self.cg.CGRectMakeWithDictionaryRepresentation(bounds, C.byref(r)):
                    out.append((number("Number"), (round(r.x) - ox, round(r.y) - oy, round(r.w), round(r.h)),
                                number("OwnerPID"), number("Layer"), number("Alpha", D, "doubleValue"),
                                text(send(one, "objectForKey:", self.names["Name"]))))
        self.cf.CFRelease(found)
        return out

    def attributes(self, win):
        return bool(self._info(THIS_ONE, win))

    def rect(self, win):
        found = self._info(THIS_ONE, win)
        return found[0][1] if found else None

    def title(self, win):
        found = self._info(THIS_ONE, win)
        return clean_title(found[0][5]) if found else ""

    def windows(self):
        """Application windows the user can see now, topmost first, as (id, rect)."""
        now = time.monotonic()
        if now - self.listed[0] > 0.05:
            self.listed = now, [(win, rect) for win, rect, owner, layer, alpha, _title
                                in self._info(ON_SCREEN | WITHOUT_DESKTOP)
                                if layer == 0 and owner != os.getpid() and alpha > 0 and min(rect[2:]) > 40]
        return self.listed[1]

    # our own windows

    def _frame(self, rect):
        """AppKit counts from the bottom left of the main display."""
        ox, oy = self.origin
        x, y, w, h = rect
        w, h = max(1, w), max(1, h)
        return Rect(x + ox, self.cg.CGDisplayBounds(self.cg.CGMainDisplayID()).h - (y + oy + h), w, h)

    def window(self, rect, _events, override=True, cursor=0):
        with Pool():
            # No border, and it takes the keyboard without bringing us to the front.
            win = send(send(self.kind, "alloc"), "initWithContentRect:styleMask:backing:defer:", self._frame(rect),
                       1 << 7, 2, False, kinds=(Rect, C.c_ulong, C.c_ulong, C.c_bool))
            if not win:
                raise Missing("macOS did not allow a window.")
            for name, value in (("setReleasedWhenClosed:", False), ("setHidesOnDeactivate:", False),
                                ("setHasShadow:", False), ("setOpaque:", True)):
                send(win, name, value, res=None, kinds=(C.c_bool,))
            send(win, "setLevel:", ABOVE_ALL, res=None, kinds=(C.c_long,))
            send(win, "setCollectionBehavior:", EVERYWHERE, res=None, kinds=(C.c_ulong,))
            send(win, "setAnimationBehavior:", 2, res=None, kinds=(C.c_long,))
            send(win, "setBackgroundColor:", send(cls("NSColor"), "blackColor"), res=None)
            send(win, "setTitle:", string(NAME), res=None)
            send(send(win, "contentView"), "setWantsLayer:", True, res=None, kinds=(C.c_bool,))
        self.shapes[win] = cursor
        self.rects[win] = [tuple(rect), False]          # where, and can it be seen
        return win

    def cursor(self, shape):
        return "crosshairCursor" if shape == CURSOR_CROSSHAIR else "pointingHandCursor"

    def map(self, win):
        self.rects[win][1] = True
        send(win, "orderFrontRegardless", res=None)

    def lift(self, win):
        if self.rects[win][1]:
            self.map(win)

    def unmap(self, win):
        self.rects[win][1] = False
        send(win, "orderOut:", None, res=None)

    def move(self, win, rect):
        self.rects[win][0] = tuple(rect)
        send(win, "setFrame:display:", self._frame(rect), False, res=None, kinds=(Rect, C.c_bool))

    def destroy(self, win):
        for known in (self.rects, self.shapes, self.surfaces):
            known.pop(win, None)
        self.inside = None if self.inside == win else self.inside
        with Pool():
            send(win, "orderOut:", None, res=None)
            send(win, "close", res=None)
            release(win)

    def flush(self):
        """Show what was drawn."""
        dirty = [(win, s) for win, s in self.surfaces.items() if s.dirty]
        if not dirty:
            return
        with Pool():
            change = cls("CATransaction")
            send(change, "begin", res=None)
            send(change, "setDisableActions:", True, res=None, kinds=(C.c_bool,))
            for win, surface in dirty:
                surface.dirty = False
                layer = send(send(win, "contentView"), "layer")
                image = surface.picture()
                send(layer, "setContentsScale:", surface.density, res=None, kinds=(D,))
                send(layer, "setContents:", image, res=None)
                surface.cg.CGImageRelease(image)
            send(change, "commit", res=None)
            send(change, "flush", res=None)

    def sync(self):
        self.flush()
        self._pump()

    def focus(self, win):
        send(win, "makeKeyAndOrderFront:", None, res=None)

    def grab_input(self, win):
        self.picking = win
        self.focus(win)

    def release_input(self):
        self.picking = None

    # what the user does

    def wait(self, seconds):
        end = time.monotonic() + min(seconds, 0.03)     # the pointer moves without telling us
        while not self.queue and time.monotonic() < end:
            time.sleep(0.01)
            self._pump()

    def _pump(self):
        with Pool():
            while True:
                event = send(self.app, "nextEventMatchingMask:untilDate:inMode:dequeue:", C.c_ulong(-1).value, None,
                             self.mode, True, kinds=(C.c_ulong, P, P, C.c_bool))
                if not event:
                    break
                kind = send(event, "type", res=C.c_ulong)
                win = send(event, "window")
                if kind in BUTTONS and win in self.rects:
                    self._clicked(event, win, *BUTTONS[kind])
                elif kind == KEY_DOWN and win in self.rects:
                    self._typed(event, win)
                elif kind not in MOVES and kind != KEY_UP:
                    send(self.app, "sendEvent:", event, res=None)
        self._follow_pointer()

    def _clicked(self, event, win, kind, button):
        where = send(event, "locationInWindow", res=Point)
        x, y, _w, h = self.rects[win][0]
        inside = int(where.x), int(h - where.y)
        self.queue.append(Event(kind, win, x=inside[0], y=inside[1], x_root=x + inside[0], y_root=y + inside[1],
                                detail=button))

    def _typed(self, event, win):
        held = send(event, "modifierFlags", res=C.c_ulong) & CONTROL_OR_COMMAND
        key = KEYS.get(send(event, "keyCode", res=C.c_ushort), 0)
        plain = text(send(event, "charactersIgnoringModifiers")).lower()
        x, y = self.at()
        if held:
            key = KEY_A if plain == "a" else key
            self.queue.append(Event(KEY_PRESS, win, key, state=STATE_CONTROL, x_root=x, y_root=y))
        else:
            said = "" if key else "".join(c for c in text(send(event, "characters"))
                                          if c.isprintable() and not 0xF700 <= ord(c) <= 0xF8FF)       # arrows and such
            self.queue.append(Event(KEY_PRESS, win, key, said, x_root=x, y_root=y))

    def _follow_pointer(self):
        """macOS only reports moves to the app in front, so look where the pointer is."""
        x, y = self.at()
        if (x, y) == self.pointer:
            return
        self.pointer = x, y
        over = None
        for win, ((wx, wy, w, h), seen) in self.rects.items():
            if seen and wx <= x < wx + w and wy <= y < wy + h:
                over = win                  # the newest is on top
        if self.picking:
            over = self.picking
        if over != self.inside:
            if self.inside:
                self.queue.append(Event(LEAVE, self.inside))
            if over:
                self.queue.append(Event(ENTER, over))
            self.inside = over
        if over:
            if self.shapes.get(over):
                send(send(cls("NSCursor"), self.shapes[over]), "set", res=None)
            wx, wy = self.rects[over][0][:2]
            self.queue.append(Event(MOTION, over, x=x - wx, y=y - wy, x_root=x, y_root=y))

    def events(self):
        self._pump()
        self.flush()
        while self.queue:
            yield self.queue.pop(0)

    def keysym(self, event):
        return event.key

    def typing(self, _win):
        return self

    def end_typing(self, _context):
        pass

    def typed(self, _context, event):
        return event.text


class MacSource:
    """Reads the box from the display it is on. See sources.py for what a source does."""

    monitor = None

    def __init__(self, display):
        from .mac_capture import CaptureError, Stream, scale_of
        from .sources import SourceError
        self.dp, self.canvas = display, Canvas()
        self.Stream, self.scale_of, self.CaptureError, self.SourceError = Stream, scale_of, CaptureError, SourceError
        self.stream, self.number, self.box = None, None, None
        # macOS only knows us as an app to leave out of the picture once we have a window.
        self.window = display.window((0, 0, 1, 1), 0)
        send(self.window, "setAlphaValue:", 0.01, res=None, kinds=(D,))
        display.map(self.window)
        display.sync()
        time.sleep(0.1)
        self._open(display.at())

    def _open(self, point):
        """Record the display this point is on."""
        found = list(zip([number for number, _rect in self.dp.displays()], self.dp.monitors()))
        number, area = next(((n, r) for n, r in found if r[0] <= point[0] < r[0] + r[2]
                             and r[1] <= point[1] < r[1] + r[3]), found[0])
        if number == self.number and self.area == area:
            return
        if self.stream:
            self.stream.close()
        self.number, self.area, self.scale = number, area, self.scale_of(number)
        try:
            self.stream = self.Stream(number)
        except self.CaptureError as error:
            raise self.SourceError(str(error)) from error
        self.dp.unseen = self.stream.hides_us
        if not self.stream.wait():
            raise self.SourceError("macOS agreed to record the screen, but no picture arrived.")

    def _pixels(self, rect):
        """A rectangle of the desktop in the pixels of this display."""
        return tuple(round(v * self.scale) for v in (rect[0] - self.area[0], rect[1] - self.area[1], rect[2], rect[3]))

    def fine(self):
        """The whole display, as sharp as it is."""
        return self.stream.read()

    def still(self):
        return self.look_at(self.area), self.area[2], self.area[3]

    def look_at(self, rect):
        """A part of the desktop with one pixel for each point."""
        got = self.stream.read(self._pixels(rect))
        if not got:
            return None
        raw, w, h = got
        if (w, h) == tuple(rect[2:]):
            return raw
        out = bytearray(rect[2] * rect[3] * 4)
        source, target = self.canvas.image(raw, w, h), self.canvas.image(out, rect[2], rect[3])
        cr = self.canvas.create(target)
        self.canvas.scale(cr, rect[2] / w, rect[3] / h)
        self.canvas.set_source_surface(cr, source, 0, 0)
        self.canvas.paint(cr)
        self.canvas.destroy(cr)
        self.canvas.surface_destroy(target)
        self.canvas.surface_destroy(source)
        return bytes(out)

    def choose(self, box, bounds):
        self.box = box
        self._open((box[0] + box[2] // 2, box[1] + box[3] // 2))
        if bounds and not self.dp.unseen:       # let pictures that still show the picker go by
            time.sleep(0.5)
        return self._pixels(box)[2:]

    def grab(self):
        got = self.stream.read(self._pixels(self.box))
        return got and got[0]

    def closed(self):
        return self.stream.ended

    def close(self):
        if self.stream:
            self.stream.close()
        self.dp.destroy(self.window)


class Surface:
    """A bitmap to draw on. density is pixels per point."""

    def __init__(self, cg, space, width, height, density=1.0, address=None, keep=None):
        self.cg, self.space, self.density = cg, space, density
        self.keep, self.address, self.context, self.dirty = keep, address, None, False
        self.make(width, height)

    def make(self, width, height):
        self.free()
        self.width, self.height = max(1, width), max(1, height)
        w, h = round(self.width * self.density), round(self.height * self.density)
        self.context = self.cg.CGBitmapContextCreate(self.address, w, h, 8, w * 4, self.space, 6 | 2 << 12)
        if not self.context:
            raise Missing("macOS could not make a picture to draw on.")
        # Core Graphics counts from the bottom. Turn it over, once and for all.
        self.cg.CGContextTranslateCTM(self.context, 0, h)
        self.cg.CGContextScaleCTM(self.context, self.density, -self.density)

    def picture(self):
        return self.cg.CGBitmapContextCreateImage(self.context)

    def free(self):
        if self.context:
            self.cg.CGContextRelease(self.context)
            self.context = None


class Pixels:
    """A picture to draw from, over bytes that stay where they are."""

    def __init__(self, cg, space, data, width, height):
        self.cg, self.keep, self.width, self.height = cg, data, width, height
        source = cg.CGDataProviderCreateWithData(None, C.cast(C.c_char_p(data), P), len(data), None)
        self.image = cg.CGImageCreate(width, height, 8, 32, width * 4, space, 6 | 2 << 12, source, None, False, 0)
        cg.CGDataProviderRelease(source)

    def picture(self):
        return self.cg.CGImageRetain(self.image)

    def free(self):
        self.cg.CGImageRelease(self.image)


class Pen:
    def __init__(self, surface):
        self.surface, self.context = surface, surface.context
        self.source, self.font, self.even = None, None, False


class Canvas:
    """Core Graphics under the names cairo uses. See xlib.py for the original."""

    def __init__(self):
        self.cg, self.ct = objc.framework("CoreGraphics"), objc.framework("CoreText")
        self.cf = objc.framework("CoreFoundation")
        size = C.c_size_t
        bind(self.cg, {
            "CGColorSpaceCreateDeviceRGB": (P, []),
            "CGBitmapContextCreate": (P, [P, size, size, size, size, P, C.c_uint32]),
            "CGBitmapContextCreateImage": (P, [P]), "CGContextRelease": (None, [P]),
            "CGDataProviderCreateWithData": (P, [P, P, size, P]), "CGDataProviderRelease": (None, [P]),
            "CGImageCreate": (P, [size, size, size, size, size, P, C.c_uint32, P, P, C.c_bool, C.c_int]),
            "CGImageRetain": (P, [P]), "CGImageRelease": (None, [P]),
            "CGContextSaveGState": (None, [P]), "CGContextRestoreGState": (None, [P]),
            "CGContextTranslateCTM": (None, [P, D, D]), "CGContextScaleCTM": (None, [P, D, D]),
            "CGContextSetRGBFillColor": (None, [P, D, D, D, D]), "CGContextAddRect": (None, [P, Rect]),
            "CGContextMoveToPoint": (None, [P, D, D]), "CGContextAddLineToPoint": (None, [P, D, D]),
            "CGContextClosePath": (None, [P]), "CGContextClip": (None, [P]), "CGContextFillPath": (None, [P]),
            "CGContextEOFillPath": (None, [P]), "CGContextFillRect": (None, [P, Rect]),
            "CGContextGetClipBoundingBox": (Rect, [P]), "CGContextDrawImage": (None, [P, Rect, P]),
            "CGContextSetInterpolationQuality": (None, [P, C.c_int]),
            "CGContextSetTextMatrix": (None, [P, Matrix]), "CGContextSetTextPosition": (None, [P, D, D]),
            "CGContextFlush": (None, [P]),
        })
        bind(self.ct, {
            "CTFontCreateUIFontForLanguage": (P, [C.c_uint32, D, P]),
            "CTLineCreateWithAttributedString": (P, [P]), "CTLineDraw": (None, [P, P]),
            "CTLineGetTypographicBounds": (D, [P, P, P, P]),
        })
        bind(self.cf, {
            "CFRelease": (None, [P]), "CFStringCreateWithBytes": (P, [P, C.c_char_p, C.c_long, C.c_uint32, C.c_bool]),
            "CFDictionaryCreate": (P, [P, P, P, C.c_long, P, P]),
            "CFAttributedStringCreate": (P, [P, P, P]),
        })
        self.space = self.cg.CGColorSpaceCreateDeviceRGB()
        self.fonts = {}
        self.keys = [P.in_dll(self.ct, n).value for n in ("kCTFontAttributeName",
                                                          "kCTForegroundColorFromContextAttributeName")]
        self.true = P.in_dll(self.cf, "kCFBooleanTrue").value
        self.calls = [C.addressof(C.c_char.in_dll(self.cf, n)) for n in ("kCFTypeDictionaryKeyCallBacks",
                                                                          "kCFTypeDictionaryValueCallBacks")]

    # surfaces

    def window_surface(self, display, win, width, height):
        screens = objc.items(send(cls("NSScreen"), "screens"))
        density = max([send(s, "backingScaleFactor", res=D) for s in screens] or [1.0])
        display.surfaces[win] = surface = Surface(self.cg, self.space, width, height, density)
        surface.owner = display
        return surface

    def window_resize(self, surface, width, height):
        if (surface.width, surface.height) != (max(1, width), max(1, height)):
            surface.make(width, height)

    def similar(self, surface, width, height):
        return Surface(self.cg, self.space, width, height, surface.density)

    def image(self, pixels, width, height):
        """A surface over BGRX pixels. A bytearray can be drawn on; bytes are only read."""
        if isinstance(pixels, bytearray):
            held = (C.c_char * len(pixels)).from_buffer(pixels)
            return Surface(self.cg, self.space, width, height, 1.0, C.addressof(held), held)
        return Pixels(self.cg, self.space, pixels, width, height)

    def surface_flush(self, surface):
        self.cg.CGContextFlush(surface.context)

    def surface_destroy(self, surface):
        surface.free()
        surface.keep = None
        owner = getattr(surface, "owner", None)
        for win, known in list(owner.surfaces.items()) if owner else ():
            if known is surface:
                del owner.surfaces[win]

    # drawing

    def create(self, surface):
        self.cg.CGContextSaveGState(surface.context)
        self.cg.CGContextSetInterpolationQuality(surface.context, 3)
        return Pen(surface)

    def destroy(self, cr):
        self.cg.CGContextRestoreGState(cr.context)
        self.cg.CGContextFlush(cr.context)
        cr.surface.dirty = True

    def save(self, cr):
        self.cg.CGContextSaveGState(cr.context)

    def restore(self, cr):
        self.cg.CGContextRestoreGState(cr.context)

    def translate(self, cr, x, y):
        self.cg.CGContextTranslateCTM(cr.context, x, y)

    def scale(self, cr, x, y):
        self.cg.CGContextScaleCTM(cr.context, x, y)

    def set_source_rgba(self, cr, r, g, b, a):
        cr.source = None
        self.cg.CGContextSetRGBFillColor(cr.context, r, g, b, a)

    def set_source_surface(self, cr, surface, x, y):
        cr.source = (surface, x, y)

    def set_fill_rule(self, cr, rule):
        cr.even = bool(rule)

    def rectangle(self, cr, x, y, w, h):
        self.cg.CGContextAddRect(cr.context, Rect(x, y, w, h))

    def move_to(self, cr, x, y):
        self.cg.CGContextMoveToPoint(cr.context, x, y)

    def line_to(self, cr, x, y):
        self.cg.CGContextAddLineToPoint(cr.context, x, y)

    def close_path(self, cr):
        self.cg.CGContextClosePath(cr.context)

    def clip(self, cr):
        self.cg.CGContextClip(cr.context)

    def fill(self, cr):
        (self.cg.CGContextEOFillPath if cr.even else self.cg.CGContextFillPath)(cr.context)

    def paint(self, cr):
        if not cr.source:
            return self.cg.CGContextFillRect(cr.context, self.cg.CGContextGetClipBoundingBox(cr.context))
        surface, x, y = cr.source
        image = surface.picture()
        self.cg.CGContextSaveGState(cr.context)
        self.cg.CGContextTranslateCTM(cr.context, x, y + surface.height)
        self.cg.CGContextScaleCTM(cr.context, 1, -1)
        self.cg.CGContextDrawImage(cr.context, Rect(0, 0, surface.width, surface.height), image)
        self.cg.CGContextRestoreGState(cr.context)
        self.cg.CGImageRelease(image)

    # text

    def font(self, cr, size, bold=False):
        key = (round(size, 1), bool(bold))
        if key not in self.fonts:
            self.fonts[key] = self.ct.CTFontCreateUIFontForLanguage(3 if bold else 2, key[0], None)
        cr.font = self.fonts[key]

    def _line(self, cr, words):
        data = words.encode("utf-8", "replace")
        said = self.cf.CFStringCreateWithBytes(None, data, len(data), 0x08000100, False)
        look = self.cf.CFDictionaryCreate(None, (P * 2)(*self.keys), (P * 2)(cr.font, self.true), 2, *self.calls)
        rich = self.cf.CFAttributedStringCreate(None, said, look)
        line = self.ct.CTLineCreateWithAttributedString(rich)
        for thing in (said, look, rich):
            self.cf.CFRelease(thing)
        return line

    def text_width(self, cr, words):
        line = self._line(cr, words)
        wide = self.ct.CTLineGetTypographicBounds(line, None, None, None)
        self.cf.CFRelease(line)
        return wide

    def text(self, cr, x, y, words, rgb, alpha=1.0):
        self.set_source_rgba(cr, *rgb, alpha)
        line = self._line(cr, words)
        self.cg.CGContextSetTextMatrix(cr.context, Matrix(1, 0, 0, -1, 0, 0))
        self.cg.CGContextSetTextPosition(cr.context, x, y)
        self.ct.CTLineDraw(line, cr.context)
        self.cf.CFRelease(line)
