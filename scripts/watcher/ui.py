"""What the user sees: the picker, then the taped-off frame around the box.

The frame is barrier tape. Its stripes step along once each time Claude gets a
frame, and lose their color whenever Claude cannot see.
"""

import math
import select
import time

from . import xlib as X

HIVIS = (0.82, 1.0, 0.10)
INK = (0.07, 0.08, 0.08)
GREY = (0.62, 0.64, 0.64)
WHITE = (1.0, 1.0, 1.0)
MIN_SIDE = 48


def scale_for(display, monitor):
    """Desktop scale, or a guess from the monitor height when none is set."""
    scale = display.scale()
    return scale if scale > 1 else max(1.0, round(monitor[3] / 1200 * 2) / 2)


def tape(cairo, cr, x, y, w, h, pitch, phase, light):
    """Fill a rectangle with diagonal stripes; x and y keep corners continuous."""
    cairo.save(cr)
    cairo.rectangle(cr, x, y, w, h)
    cairo.clip(cr)
    cairo.set_source_rgba(cr, *INK, 1)
    cairo.paint(cr)
    cairo.set_source_rgba(cr, *light, 1)
    start = math.floor((x - y - h) / (pitch * 2)) * pitch * 2 + (phase % 2) * pitch
    at = start - pitch * 2
    while at < x + w - y:
        cairo.move_to(cr, at + y, y)
        cairo.line_to(cr, at + pitch + y, y)
        cairo.line_to(cr, at + pitch + y + h, y + h)
        cairo.line_to(cr, at + y + h, y + h)
        cairo.close_path(cr)
        at += pitch * 2
    cairo.fill(cr)
    cairo.restore(cr)


def monitor_at(monitors, x, y):
    for m in monitors:
        if m[0] <= x < m[0] + m[2] and m[1] <= y < m[1] + m[3]:
            return m
    return monitors[0]


def clamp(rect, bounds):
    x, y = max(rect[0], bounds[0]), max(rect[1], bounds[1])
    right = min(rect[0] + rect[2], bounds[0] + bounds[2])
    bottom = min(rect[1] + rect[3], bounds[1] + bounds[3])
    return x, y, right - x, bottom - y


class Picker:
    """Shows a still of the screen and returns the box the user cuts out of it."""

    def __init__(self, display, cairo, still, monitor=None):
        """still is (raw, width, height). With monitor set (Wayland), the picker
        is an ordinary fullscreen window there instead of covering everything."""
        self.dp, self.cairo, self.still = display, cairo, still
        self.managed = monitor is not None
        self.bounds = monitor or (0, 0) + display.size()
        self.start = self.end = self.hover = None
        self.windows = [] if self.managed else display.windows()

    def run(self, timeout=180, cancelled=lambda: False):
        """Returns (box, picker_bounds) in root coordinates, or None."""
        dp, x = self.dp, self.dp.x
        mask = X.MASK_KEY | X.MASK_PRESS | X.MASK_RELEASE | X.MASK_MOTION | X.MASK_EXPOSE | X.MASK_STRUCTURE
        self.win = dp.window(self.bounds, mask, override=not self.managed,
                             cursor=dp.cursor(X.CURSOR_CROSSHAIR))
        if self.managed:
            dp.make_fullscreen(self.win)
        x.XMapRaised(dp.d, self.win)
        x.XSync(dp.d, 0)
        try:
            if not self.managed:
                self._grab()
            self._build()
            return self._loop(time.monotonic() + timeout, cancelled)
        finally:
            x.XUngrabPointer(dp.d, 0)
            x.XUngrabKeyboard(dp.d, 0)
            self._drop()
            x.XDestroyWindow(dp.d, self.win)
            x.XSync(dp.d, 0)

    def _grab(self):
        dp = self.dp
        for _ in range(40):
            mouse = dp.x.XGrabPointer(dp.d, self.win, 0, X.MASK_PRESS | X.MASK_RELEASE | X.MASK_MOTION,
                                      1, 1, 0, 0, 0)
            keys = dp.x.XGrabKeyboard(dp.d, self.win, 0, 1, 1, 0)
            if mouse == 0 and keys == 0:
                return
            time.sleep(0.05)

    def _build(self):
        """Copy the still to the X server once, so dragging stays quick."""
        cairo, dp = self.cairo, self.dp
        raw, sw, sh = self.still
        w, h = self.bounds[2], self.bounds[3]
        self.surface = cairo.xlib_surface_create(dp.d, self.win, dp.visual, w, h)
        self.picture = cairo.surface_create_similar(self.surface, 0x1000, w, h)
        self.back = cairo.surface_create_similar(self.surface, 0x1000, w, h)
        image = cairo.image_surface_create_for_data(raw, 1, sw, sh, sw * 4)
        cr = cairo.create(self.picture)
        cairo.scale(cr, w / sw, h / sh)
        cairo.set_source_surface(cr, image, 0, 0)
        cairo.paint(cr)
        cairo.destroy(cr)
        cairo.surface_destroy(image)

    def _drop(self):
        for name in ("back", "picture", "surface"):
            if getattr(self, name, None):
                self.cairo.surface_destroy(getattr(self, name))
                setattr(self, name, None)

    def _loop(self, deadline, cancelled):
        dp = self.dp
        dirty = True
        while time.monotonic() < deadline and not cancelled():
            for event in dp.events():
                kind, e = event.type, event.input
                if event.any.window != self.win:
                    continue
                if kind == X.EXPOSE:
                    dirty = True
                elif kind == X.CONFIGURE:
                    rect = dp.rect(self.win)
                    if rect and rect != self.bounds:
                        self.bounds = rect
                        self._drop()
                        self._build()
                        dirty = True
                elif kind == X.KEY_PRESS:
                    key = dp.keysym(event)
                    if key == X.KEY_ESCAPE:
                        return None
                    # Not Enter: one meant for the terminal could share everything.
                    if key == X.KEY_A and e.state & X.STATE_CONTROL:
                        monitor = self.bounds
                        if not self.managed:
                            monitor = monitor_at(dp.monitors(), e.x_root, e.y_root)
                        return monitor, self.bounds
                elif kind == X.BUTTON_PRESS:
                    if e.detail == 3:
                        return None
                    if e.detail == 1:
                        self.start = self.end = (e.x, e.y)
                elif kind == X.MOTION:
                    if self.start:
                        self.end = (e.x, e.y)
                    else:
                        self.hover = self._window_at(e.x, e.y)
                    dirty = True
                elif kind == X.BUTTON_RELEASE and e.detail == 1 and self.start:
                    self.end = (e.x, e.y)
                    box = self._box()
                    if box and min(box[2], box[3]) >= MIN_SIDE:
                        return (box[0] + self.bounds[0], box[1] + self.bounds[1], box[2], box[3]), self.bounds
                    self.start = self.end = None
                    dirty = True
            if dirty:
                self._draw()
                dirty = False
            select.select([dp.fd], [], [], 0.2)
        return None

    def _window_at(self, x, y):
        for rect in self.windows:
            if rect[0] <= x < rect[0] + rect[2] and rect[1] <= y < rect[1] + rect[3]:
                return clamp(rect, (0, 0) + self.bounds[2:])
        return None

    def _dragging(self):
        return self.start and max(abs(self.end[0] - self.start[0]), abs(self.end[1] - self.start[1])) > 6

    def _box(self):
        if self._dragging():
            (ax, ay), (bx, by) = self.start, self.end
            rect = (min(ax, bx), min(ay, by), abs(ax - bx), abs(ay - by))
            return clamp(rect, (0, 0) + self.bounds[2:])
        return self.hover

    def _draw(self):
        cairo = self.cairo
        w, h = self.bounds[2], self.bounds[3]
        cr = cairo.create(self.back)
        cairo.set_source_surface(cr, self.picture, 0, 0)
        cairo.paint(cr)
        box = self._box()
        cairo.set_fill_rule(cr, 1)
        cairo.rectangle(cr, 0, 0, w, h)
        if box:
            cairo.rectangle(cr, *box)
        cairo.set_source_rgba(cr, *INK, 0.62)
        cairo.fill(cr)
        mons = [(0, 0, w, h)] if self.managed else self.dp.monitors()
        if box:
            x, y, bw, bh = box
            s = scale_for(self.dp, monitor_at(mons, x, y))
            t = round(6 * s)
            for strip in ((x - t, y - t, bw + 2 * t, t), (x - t, y + bh, bw + 2 * t, t),
                          (x - t, y, t, bh), (x + bw, y, t, bh)):
                tape(cairo, cr, *strip, 8 * s, 0, HIVIS)
            if self._dragging():
                size = "too small" if min(bw, bh) < MIN_SIDE else f"{bw} × {bh}"
                self._label(cr, x, y + bh + t + 6 * s, size, s, h)
        for m in mons:
            self._hint(cr, m, scale_for(self.dp, m))
        cairo.destroy(cr)
        cr = cairo.create(self.surface)
        cairo.set_source_surface(cr, self.back, 0, 0)
        cairo.paint(cr)
        cairo.destroy(cr)
        self.dp.x.XFlush(self.dp.d)

    def _label(self, cr, x, y, text, s, height):
        cairo = self.cairo
        cairo.font(cr, 13 * s, True)
        width = cairo.text_width(cr, text) + 16 * s
        y = min(y, height - 24 * s)
        cairo.set_source_rgba(cr, *INK, 1)
        cairo.rectangle(cr, x, y, width, 24 * s)
        cairo.fill(cr)
        cairo.text(cr, x + 8 * s, y + 17 * s, text, HIVIS)

    def _hint(self, cr, monitor, s):
        """Instructions, out of the way once the user is dragging."""
        if self._dragging():
            return
        cairo = self.cairo
        mx, my, mw, _ = monitor
        title = "Drag a box around what Claude may see"
        rest = "Click a window to use all of it.   Ctrl+A: whole screen.   Esc: cancel."
        if self.managed:
            rest = "Ctrl+A: whole screen.   Esc: cancel."
        cairo.font(cr, 24 * s, True)
        a = cairo.text_width(cr, title)
        cairo.font(cr, 14 * s)
        b = cairo.text_width(cr, rest)
        width = max(a, b) + 48 * s
        x, y = mx + (mw - width) / 2, my + 40 * s
        cairo.set_source_rgba(cr, *INK, 1)
        cairo.rectangle(cr, x, y, width, 86 * s)
        cairo.fill(cr)
        cairo.font(cr, 24 * s, True)
        cairo.text(cr, x + 24 * s, y + 38 * s, title, HIVIS)
        cairo.font(cr, 14 * s)
        cairo.text(cr, x + 24 * s, y + 64 * s, rest, WHITE)


class Frame:
    """The tape around the box, plus a tab that says what is going on."""

    LIVE, PAUSED, WAITING = "live", "paused", "waiting"
    WORDS = {LIVE: "Claude can see this box", PAUSED: "Paused. Claude can't see",
             WAITING: "Waiting for Claude"}
    HEARING = {LIVE: "Claude can see this and hear your computer", PAUSED: "Paused. Claude can't see or hear",
               WAITING: "Waiting for Claude"}
    FOLD = 4            # seconds before a tab that sits on the picture folds away

    def __init__(self, display, cairo, box, mode, sound=False):
        self.sound = sound
        self.dp, self.cairo, self.box = display, cairo, box
        self.state, self.looks, self.phase, self.mode = self.WAITING, 0, 0, mode
        self.monitor = monitor_at(display.monitors(), box[0] + box[2] // 2, box[1] + box[3] // 2)
        self.s = s = scale_for(display, self.monitor)
        self.t = t = max(4, round(6 * s))
        x, y, w, h = box
        self.strips = []
        for rect in ((x - t, y - t, w + 2 * t, t), (x - t, y + h, w + 2 * t, t),
                     (x - t, y, t, h), (x + w, y, t, h)):
            self.strips.append((rect,) + self._make(rect, X.MASK_EXPOSE, 0))
        self.tab_rect = self._place_tab()
        self.tab = self._make(self.tab_rect, X.MASK_EXPOSE | X.MASK_PRESS | X.MASK_ENTER | X.MASK_LEAVE,
                              display.cursor(X.CURSOR_HAND))
        self.folded, self.hovered, self.touched = False, False, time.monotonic()
        self.buttons = []
        self.raised = 0.0
        self.draw()

    def _make(self, rect, events, cursor):
        win = self.dp.window(rect, events, cursor=cursor)
        surface = self.cairo.xlib_surface_create(self.dp.d, win, self.dp.visual, rect[2], rect[3])
        self.dp.x.XMapRaised(self.dp.d, win)
        return win, surface

    def _place_tab(self):
        """Above the box, else below it, else inside its top right corner."""
        x, y, w, h = self.box
        mx, my, mw, mh = self.monitor
        tw, th = round((528 if self.sound else 392) * self.s), round(30 * self.s)
        left = max(mx, min(x - self.t, mx + mw - tw))
        if y - self.t - th >= my:
            return left, y - self.t - th, tw, th
        if y + h + self.t + th <= my + mh:
            return left, y + h + self.t, tw, th
        return max(mx, min(x + w, mx + mw) - tw), max(my, y), tw, th

    def covered(self, exact=False):
        """The part of the box the tab hides, relative to the box, or None.
        Unless exact, a folded tab counts as open, so folding never looks like news."""
        rect = clamp(self._folded_rect() if exact and self.folded else self.tab_rect, self.box)
        if rect[2] <= 0 or rect[3] <= 0:
            return None
        return rect[0] - self.box[0], rect[1] - self.box[1], rect[2], rect[3]

    def set_sound(self, sound):
        if sound != self.sound:
            self.sound = sound
            self.tab_rect = self._place_tab()
            self._shape()

    def _folded_rect(self):
        x, y, w, h = self.tab_rect
        small = round(38 * self.s)
        return x + w - small, y, small, h

    def _shape(self):
        """Fit the tab window to its open or folded size."""
        x, y, w, h = self._folded_rect() if self.folded else self.tab_rect
        self.dp.x.XMoveResizeWindow(self.dp.d, self.tab[0], x, y, w, h)
        self.cairo.xlib_surface_set_size(self.tab[1], w, h)
        self.draw()

    def _fold(self, now):
        """A tab on top of the picture gets out of the way until it is needed."""
        inside = self.covered() is not None
        fold = (inside and self.state == self.LIVE and not self.hovered and now - self.touched > self.FOLD)
        if fold != self.folded:
            self.folded = fold
            self._shape()

    def update(self, state=None, looks=None, mode=None):
        state = state or self.state
        looks = self.looks if looks is None else looks
        mode = mode or self.mode
        if (state, looks, mode) == (self.state, self.looks, self.mode):
            return
        if looks != self.looks:
            self.phase += 1
        if state != self.state:
            self.touched = time.monotonic()
        self.state, self.looks, self.mode = state, looks, mode
        self.draw()

    def draw(self):
        light = HIVIS if self.state == self.LIVE else GREY
        for rect, _win, surface in self.strips:
            cr = self.cairo.create(surface)
            self.cairo.translate(cr, -rect[0], -rect[1])
            tape(self.cairo, cr, *rect, 8 * self.s, self.phase, light)
            self.cairo.destroy(cr)
        self._draw_tab(light)
        self.dp.x.XFlush(self.dp.d)

    def _draw_tab(self, light):
        cairo, s = self.cairo, self.s
        w, h = self.tab_rect[2], self.tab_rect[3]
        cr = cairo.create(self.tab[1])
        if self.folded:
            self.buttons = []
            tape(cairo, cr, 0, 0, self._folded_rect()[2], h, 8 * s, self.phase, light)
            cairo.destroy(cr)
            return
        cairo.set_source_rgba(cr, *INK, 1)
        cairo.paint(cr)
        cairo.font(cr, 13 * s, True)
        words = (self.HEARING if self.sound else self.WORDS)[self.state]
        cairo.text(cr, 10 * s, 20 * s, words, light if self.state == self.LIVE else WHITE)
        at = 10 * s + cairo.text_width(cr, words) + 10 * s
        cairo.font(cr, 12 * s)
        cairo.text(cr, at, 20 * s, f"{self.looks} look{'' if self.looks == 1 else 's'}", WHITE, 0.75)
        self.buttons = []
        right = w - 4 * s
        toggle = "Resume" if self.state == self.PAUSED else "Pause"
        cairo.font(cr, 12 * s, True)
        for label, action in (("Stop", "stop"), (toggle, "toggle")):
            bw = (48 if action == "stop" else 66) * s
            right -= bw
            solid = action == "stop"
            cairo.set_source_rgba(cr, *(WHITE if solid else (0.28, 0.30, 0.30)), 1)
            cairo.rectangle(cr, right, 4 * s, bw, h - 8 * s)
            cairo.fill(cr)
            cairo.text(cr, right + (bw - cairo.text_width(cr, label)) / 2, 19.5 * s, label,
                       INK if solid else WHITE)
            self.buttons.append((right, right + bw, action))
            right -= 4 * s
        cairo.destroy(cr)

    def handle(self, event):
        """Returns "toggle" or "stop" when a button was pressed."""
        if event.type == X.EXPOSE:
            self.draw()
        elif event.type in (X.ENTER, X.LEAVE) and event.any.window == self.tab[0]:
            self.hovered, self.touched = event.type == X.ENTER, time.monotonic()
            self._fold(self.touched)
        elif event.type == X.BUTTON_PRESS and event.any.window == self.tab[0] and event.input.detail == 1:
            for left, right, action in self.buttons:
                if left <= event.input.x < right:
                    return action
        return None

    def keep_on_top(self, now):
        self._fold(now)
        if now - self.raised > 2:
            self.raised = now
            for _rect, win, _surface in self.strips:
                self.dp.x.XRaiseWindow(self.dp.d, win)
            self.dp.x.XRaiseWindow(self.dp.d, self.tab[0])
            self.dp.x.XFlush(self.dp.d)

    def close(self):
        for _rect, win, surface in self.strips + [(None,) + self.tab]:
            self.cairo.surface_destroy(surface)
            self.dp.x.XDestroyWindow(self.dp.d, win)
        self.dp.x.XSync(self.dp.d, 0)
