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

    def __init__(self, display, cairo, still, monitor=None, video=None):
        """still is (raw, width, height). With monitor set (Wayland), the picker
        is an ordinary fullscreen window there instead of covering everything."""
        self.dp, self.cairo, self.still = display, cairo, still
        self.managed = monitor is not None
        self.bounds = monitor or (0, 0) + display.size()
        self.start = self.end = self.hover = None
        self.windows = [] if self.managed else [rect for _win, rect in display.windows()]
        self.video = None           # the player, in window coordinates
        if video:
            fx, fy = self.bounds[2] / still[1], self.bounds[3] / still[2]
            self.video = tuple(round(v * f) for v, f in zip(video, (fx, fy, fx, fy)))
        self.kind = "drag"          # how the box was chosen: drag, window, video or screen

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
                        self.kind = "screen"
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
                    if not self._dragging():
                        self.hover = self._window_at(e.x, e.y)
                    box = self._box() if self._dragging() else self.hover
                    if box and min(box[2], box[3]) >= MIN_SIDE:
                        self.kind = ("drag" if self._dragging() else "video" if box == self.video else "window")
                        return (box[0] + self.bounds[0], box[1] + self.bounds[1], box[2], box[3]), self.bounds
                    self.start = self.end = None
                    dirty = True
            if dirty:
                self._draw()
                dirty = False
            select.select([dp.fd], [], [], 0.2)
        return None

    def _window_at(self, x, y):
        v = self.video
        if v and v[0] <= x < v[0] + v[2] and v[1] <= y < v[1] + v[3]:
            return v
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
        return self.hover or self.video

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
            self._tape(cr, box, t, s)
            if self._dragging():
                size = "too small" if min(bw, bh) < MIN_SIDE else f"{bw} × {bh}"
                self._label(cr, x, y + bh + t + 6 * s, size, s, h)
        if self.video and not self._dragging():
            # Point the video out even while the pointer is over something else.
            x, y = self.video[:2]
            s = scale_for(self.dp, monitor_at(mons, x, y))
            if box != self.video:
                self._tape(cr, self.video, round(3 * s), s)
            self._label(cr, x + 12 * s, y + 12 * s, "Click to watch this video", s, h)
        for m in mons:
            self._hint(cr, m, scale_for(self.dp, m))
        cairo.destroy(cr)
        cr = cairo.create(self.surface)
        cairo.set_source_surface(cr, self.back, 0, 0)
        cairo.paint(cr)
        cairo.destroy(cr)
        self.dp.x.XFlush(self.dp.d)

    def _tape(self, cr, box, t, s):
        x, y, bw, bh = box
        for strip in ((x - t, y - t, bw + 2 * t, t), (x - t, y + bh, bw + 2 * t, t),
                      (x - t, y, t, bh), (x + bw, y, t, bh)):
            tape(self.cairo, cr, *strip, 8 * s, 0, HIVIS)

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
        title = ("Click the video, or drag a box around what Claude may see" if self.video
                 else "Drag a box around what Claude may see")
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


class Panel:
    """A small dark window with text in it, next to the box."""

    def __init__(self, display, cairo, events, cursor=0, override=True):
        self.dp, self.cairo = display, cairo
        self.win = display.window((0, 0, 1, 1), events, override=override, cursor=cursor)
        self.surface = cairo.xlib_surface_create(display.d, self.win, display.visual, 1, 1)
        self.managed = not override
        self.rect = None        # where it is while it can be seen

    def show(self, rect):
        if self.managed:
            self.dp.place(self.win, rect)
        self.dp.x.XMoveResizeWindow(self.dp.d, self.win, *rect)
        self.cairo.xlib_surface_set_size(self.surface, rect[2], rect[3])
        self.dp.x.XMapRaised(self.dp.d, self.win)
        if self.managed:        # some desktops only listen once it is there
            self.dp.x.XMoveResizeWindow(self.dp.d, self.win, *rect)
        self.rect = rect

    def hide(self):
        if self.rect:
            self.dp.x.XUnmapWindow(self.dp.d, self.win)
            self.rect = None

    def lift(self):
        if self.rect:
            self.dp.x.XRaiseWindow(self.dp.d, self.win)

    def close(self):
        self.cairo.surface_destroy(self.surface)
        self.dp.x.XDestroyWindow(self.dp.d, self.win)


def wrap(cairo, cr, text, width, most):
    """Break text into at most `most` lines that fit, with an ellipsis if it runs over."""
    lines, line = [], ""
    for word in text.split():
        while cairo.text_width(cr, word) > width and len(word) > 1:
            cut = len(word)
            while cut > 1 and cairo.text_width(cr, word[:cut]) > width:
                cut -= 1
            if line:
                lines.append(line)
                line = ""
            lines.append(word[:cut])
            word = word[cut:]
        trial = f"{line} {word}".strip()
        if line and cairo.text_width(cr, trial) > width:
            lines.append(line)
            line = word
        else:
            line = trial
    if line:
        lines.append(line)
    if len(lines) > most:
        last = lines[most - 1]
        while last and cairo.text_width(cr, last + "…") > width:
            last = last[:-1]
        lines = lines[:most - 1] + [last.rstrip() + "…"]
    return lines


class Frame:
    """The tape around the box, a tab that says what is going on, a caption with
    Claude's latest remark, and a field to ask it something."""

    LIVE, PAUSED, WAITING, AWAY = "live", "paused", "waiting", "away"
    WORDS = {LIVE: "Claude can see this box", PAUSED: "Paused. Claude can't see",
             WAITING: "Waiting for Claude", AWAY: "Hidden. Claude can't see"}
    HEARING = {LIVE: "Claude can see this and hear your computer", PAUSED: "Paused. Claude can't see or hear",
               WAITING: "Waiting for Claude", AWAY: "Hidden. Claude can only hear"}
    FOLD = 4            # seconds before a tab that sits on the picture folds away
    LINES = 5

    def __init__(self, display, cairo, box, mode, sound=False, managed=False):
        self.dp, self.cairo, self.box = display, cairo, box
        self.sound, self.managed, self.note = sound, managed, ""
        self.state, self.looks, self.phase, self.mode = self.WAITING, 0, 0, mode
        self._measure()
        self.strips = []
        for rect in self._strip_rects():
            self.strips.append((rect,) + self._make(rect, X.MASK_EXPOSE, 0))
        self.tab_rect = self._place_tab()
        hand = display.cursor(X.CURSOR_HAND)
        self.tab = self._make(self.tab_rect, X.MASK_EXPOSE | X.MASK_PRESS | X.MASK_ENTER | X.MASK_LEAVE, hand)
        self.folded, self.hovered, self.touched = False, False, time.monotonic()
        self.caption = Panel(display, cairo, X.MASK_EXPOSE | X.MASK_PRESS, hand)
        self.ask = Panel(display, cairo, X.MASK_EXPOSE | X.MASK_KEY | X.MASK_PRESS, override=not managed)
        if managed:
            display.make_floating(self.ask.win)
        self.words, self.until, self.draft, self.context = "", 0.0, "", None
        self.buttons = []
        self.raised = 0.0
        self.draw()

    # placing things

    def _measure(self):
        box = self.box
        self.monitor = monitor_at(self.dp.monitors(), box[0] + box[2] // 2, box[1] + box[3] // 2)
        self.s = scale_for(self.dp, self.monitor)
        self.t = max(4, round(6 * self.s))

    def _strip_rects(self):
        x, y, w, h = self.box
        t = self.t
        return ((x - t, y - t, w + 2 * t, t), (x - t, y + h, w + 2 * t, t), (x - t, y, t, h), (x + w, y, t, h))

    def _make(self, rect, events, cursor):
        win = self.dp.window(rect, events, cursor=cursor)
        surface = self.cairo.xlib_surface_create(self.dp.d, win, self.dp.visual, rect[2], rect[3])
        self.dp.x.XMapRaised(self.dp.d, win)
        return win, surface

    def _place_tab(self):
        """Above the box, else below it, else inside its top right corner."""
        x, y, w, h = self.box
        mx, my, mw, mh = self.monitor
        tw, th = round((580 if self.sound else 444) * self.s), round(30 * self.s)
        left = max(mx, min(x - self.t, mx + mw - tw))
        if y - self.t - th >= my:
            return left, y - self.t - th, tw, th
        if y + h + self.t + th <= my + mh:
            return left, y + h + self.t, tw, th
        return max(mx, min(x + w, mx + mw) - tw), max(my, y), tw, th

    def _place_panel(self, height, wide=440):
        """Beside the box where there is room, so it covers none of the picture."""
        x, y, w, h = self.box
        mx, my, mw, mh = self.monitor
        width, gap = min(round(wide * self.s), mw), round(8 * self.s)
        tab = self.tab_rect
        below = max(y + h + self.t, tab[1] + tab[3] if tab[1] >= y + h else 0) + gap
        above = min(y - self.t, tab[1] if tab[1] < y else y) - gap
        left = max(mx, min(x - self.t, mx + mw - width))
        if below + height <= my + mh:
            return left, below, width, height
        if x + w + self.t + gap + width <= mx + mw:
            return x + w + self.t + gap, max(my, y), width, height
        if x - self.t - gap - width >= mx:
            return x - self.t - gap - width, max(my, y), width, height
        if above - height >= my:
            return left, above - height, width, height
        # On the picture: under the tab at the top right, clear of subtitles.
        return max(mx, min(x + w, mx + mw) - width - gap), tab[1] + tab[3] + gap, width, height

    def place(self, box):
        """Move everything to a new box."""
        self.box = box
        self._measure()
        strips = []
        for rect, (_old, win, surface) in zip(self._strip_rects(), self.strips):
            self.dp.x.XMoveResizeWindow(self.dp.d, win, *rect)
            self.cairo.xlib_surface_set_size(surface, rect[2], rect[3])
            strips.append((rect, win, surface))
        self.strips = strips
        self.tab_rect = self._place_tab()
        self._shape()
        if self.caption.rect:
            self.say(self.words, self.until - time.monotonic())
        if self.ask.rect:
            self._show_ask()

    def shown(self):
        """Every part of the frame on the screen now, outermost first."""
        tab = self._folded_rect() if self.folded else self.tab_rect
        return [r for r in (self.ask.rect, self.caption.rect, tab) if r] + [s[0] for s in reversed(self.strips)]

    def covered(self):
        """Parts of the box our own windows hide, relative to the box."""
        out = []
        for rect in (self._folded_rect() if self.folded else self.tab_rect, self.caption.rect, self.ask.rect):
            if rect:
                x, y, w, h = clamp(rect, self.box)
                if w > 0 and h > 0:
                    out.append((x - self.box[0], y - self.box[1], w, h))
        return out

    # what it says

    def set_sound(self, sound):
        if sound != self.sound:
            self.sound = sound
            self.tab_rect = self._place_tab()
            self._shape()

    def set_note(self, note):
        """A few words in place of the look count, such as download progress."""
        if note != self.note:
            self.note = note
            self.draw()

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
        inside = min(clamp(self.tab_rect, self.box)[2:]) > 0
        fold = (inside and self.state == self.LIVE and not self.hovered and not self.ask.rect
                and not self.note and now - self.touched > self.FOLD)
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
            for _rect, win, _surface in self.strips:
                (self.dp.x.XUnmapWindow if state == self.AWAY else self.dp.x.XMapRaised)(self.dp.d, win)
        self.state, self.looks, self.mode = state, looks, mode
        self.draw()

    def say(self, words, seconds=None):
        """Show a remark next to the box for as long as it takes to read."""
        self.words = " ".join(words.split())
        if not self.words:
            return self.caption.hide()
        s, cairo = self.s, self.cairo
        cr = cairo.create(self.caption.surface)
        cairo.font(cr, 15 * s)
        width = min(round(440 * s), self.monitor[2])
        self.lines = wrap(cairo, cr, self.words, width - 28 * s, self.LINES)
        cairo.destroy(cr)
        self.until = time.monotonic() + (seconds or max(6, 2 + 0.4 * len(self.words.split())))
        self.caption.show(self._place_panel(round((len(self.lines) * 21 + 20) * s)))
        self._draw_caption()

    # asking

    def open_ask(self):
        self.draft = ""
        self.caption.hide()
        self._show_ask()
        self.dp.x.XSync(self.dp.d, 0)
        self.dp.x.XSetInputFocus(self.dp.d, self.ask.win, 1, 0)
        self.context = self.context or self.dp.typing(self.ask.win)

    def close_ask(self):
        self.ask.hide()
        self.touched = time.monotonic()

    def _show_ask(self):
        self.ask.show(self._place_panel(round(44 * self.s)))
        self._draw_ask()

    def _key(self, event):
        """Returns the question once the user presses Enter."""
        key = self.dp.keysym(event)
        if key == X.KEY_ESCAPE:
            self.close_ask()
        elif key in (X.KEY_RETURN, X.KEY_KEYPAD_ENTER):
            text = self.draft.strip()
            self.close_ask()
            return text or None
        elif key == X.KEY_BACKSPACE:
            self.draft = self.draft[:-1]
            self._draw_ask()
        elif not event.input.state & X.STATE_CONTROL:
            self.draft = (self.draft + self.dp.typed(self.context, event))[:400]
            self._draw_ask()
        return None

    # drawing

    def draw(self):
        light = HIVIS if self.state == self.LIVE else GREY
        for rect, _win, surface in self.strips:
            cr = self.cairo.create(surface)
            self.cairo.translate(cr, -rect[0], -rect[1])
            tape(self.cairo, cr, *rect, 8 * self.s, self.phase, light)
            self.cairo.destroy(cr)
        self._draw_tab(light)
        self.dp.x.XFlush(self.dp.d)

    def _draw_caption(self):
        if not self.caption.rect:
            return
        cairo, s = self.cairo, self.s
        cr = cairo.create(self.caption.surface)
        cairo.set_source_rgba(cr, *INK, 1)
        cairo.paint(cr)
        cairo.set_source_rgba(cr, *HIVIS, 1)
        cairo.rectangle(cr, 0, 0, 4 * s, self.caption.rect[3])
        cairo.fill(cr)
        cairo.font(cr, 15 * s)
        for i, line in enumerate(self.lines):
            cairo.text(cr, 16 * s, (25 + i * 21) * s, line, WHITE)
        cairo.destroy(cr)
        self.dp.x.XFlush(self.dp.d)

    def _draw_ask(self):
        if not self.ask.rect:
            return
        cairo, s = self.cairo, self.s
        w, h = self.ask.rect[2:]
        cr = cairo.create(self.ask.surface)
        cairo.set_source_rgba(cr, *HIVIS, 1)
        cairo.paint(cr)
        cairo.set_source_rgba(cr, *INK, 1)
        cairo.rectangle(cr, 2 * s, 2 * s, w - 4 * s, h - 4 * s)
        cairo.fill(cr)
        cairo.font(cr, 15 * s)
        if self.draft:
            shown = self.draft
            while cairo.text_width(cr, shown) > w - 40 * s:
                shown = shown[1:]
            cairo.text(cr, 14 * s, 27 * s, shown, WHITE)
            at = 16 * s + cairo.text_width(cr, shown)
        else:
            at = 14 * s
            cairo.text(cr, at + 6 * s, 27 * s, "Ask about this. Enter sends, Esc closes.", WHITE, 0.6)
        cairo.set_source_rgba(cr, *HIVIS, 1)
        cairo.rectangle(cr, at, 12 * s, 2 * s, 20 * s)
        cairo.fill(cr)
        cairo.destroy(cr)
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
        cairo.text(cr, at, 20 * s, self.note or f"{self.looks} look{'' if self.looks == 1 else 's'}", WHITE, 0.75)
        self.buttons = []
        right = w - 4 * s
        toggle = "Resume" if self.state == self.PAUSED else "Pause"
        cairo.font(cr, 12 * s, True)
        for label, action, bw in (("Stop", "stop", 48), (toggle, "toggle", 66), ("Ask", "ask", 48)):
            bw *= s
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

    # events

    def handle(self, event):
        """Returns "toggle", "stop" or ("ask", question) when the user did something."""
        win = event.any.window
        if event.type == X.EXPOSE:
            if win == self.caption.win:
                self._draw_caption()
            elif win == self.ask.win:
                self._draw_ask()
            else:
                self.draw()
        elif event.type in (X.ENTER, X.LEAVE) and win == self.tab[0]:
            self.hovered, self.touched = event.type == X.ENTER, time.monotonic()
            self._fold(self.touched)
        elif event.type == X.KEY_PRESS and win == self.ask.win and self.ask.rect:
            question = self._key(event)
            return ("ask", question) if question else None
        elif event.type == X.BUTTON_PRESS and event.input.detail == 1:
            if win == self.caption.win:
                self.open_ask()
            elif win == self.ask.win:
                self.dp.x.XSetInputFocus(self.dp.d, self.ask.win, 1, 0)
            elif win == self.tab[0]:
                for left, right, action in self.buttons:
                    if left <= event.input.x < right:
                        if action == "ask":
                            return self.close_ask() if self.ask.rect else self.open_ask()
                        return action
        return None

    def keep_on_top(self, now):
        self._fold(now)
        if self.ask.rect and self.managed:      # the desktop decides where it ends up
            self.ask.rect = self.dp.rect(self.ask.win) or self.ask.rect
        if self.caption.rect and now > self.until:
            self.caption.hide()
        if now - self.raised > 2:
            self.raised = now
            for win in [strip[1] for strip in self.strips] + [self.tab[0]]:
                self.dp.x.XRaiseWindow(self.dp.d, win)
            self.caption.lift()
            self.ask.lift()
            self.dp.x.XFlush(self.dp.d)

    def close(self):
        if self.context:
            self.dp.x.XDestroyIC(self.context)
        self.caption.close()
        self.ask.close()
        for _rect, win, surface in self.strips + [(None,) + self.tab]:
            self.cairo.surface_destroy(surface)
            self.dp.x.XDestroyWindow(self.dp.d, win)
        self.dp.x.XSync(self.dp.d, 0)
