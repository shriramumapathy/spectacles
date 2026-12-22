"""Decide when the picture has changed enough to be worth a look.

The box is divided into tiles. A tile that keeps changing on its own (a text
cursor, a spinner, a clock with seconds) is treated as fidgeting and ignored,
unless so much of the box is moving that the motion is the content.
"""

import zlib
from collections import deque

TILE = 32
FIDGET_CHANGES = 4      # this many changes...
FIDGET_WINDOW = 6.0     # ...within this many seconds is fidgeting
BUSY_SHARE = 0.04       # above this share of tiles, motion is the content
BUSY_MIN_TILES = 12
KNOWN_STATES = 8


class Change:
    """What moved since the last look: a pixel box and a share of the area."""

    def __init__(self, box, share):
        self.box = box
        self.share = share


class Detector:
    def __init__(self, width, height, settle=0.8, gap=5.0, busy=20.0):
        self.width, self.height = width, height
        self.settle, self.gap, self.busy = settle, gap, busy
        self.cols = (width + TILE - 1) // TILE
        self.rows = (height + TILE - 1) // TILE
        self.prev = None
        self.cur = {}
        self.sent = {}
        self.dirty = set()
        self.times = {}
        self.known = {}
        self.fidgeting = set()
        self.last_change = 0.0
        self.first_dirty = None
        self.last_sent = None
        self.share = 0.0        # of the box that changed in the newest frame

    def _crc(self, raw, tile):
        col, row = tile
        stride = self.width * 4
        a, b = col * TILE * 4, min((col + 1) * TILE, self.width) * 4
        crc = 0
        for y in range(row * TILE, min((row + 1) * TILE, self.height)):
            crc = zlib.crc32(raw[y * stride + a:y * stride + b], crc)
        return crc

    def _changed(self, raw):
        """Tiles whose pixels differ from the previous frame."""
        prev = self.prev
        if prev is None:
            return {(c, r) for r in range(self.rows) for c in range(self.cols)}
        if raw == prev:
            return set()
        out = set()
        stride = self.width * 4
        for row in range(self.rows):
            top, bottom = row * TILE, min((row + 1) * TILE, self.height)
            if raw[top * stride:bottom * stride] == prev[top * stride:bottom * stride]:
                continue
            pending = list(range(self.cols))
            for y in range(top, bottom):
                base = y * stride
                if raw[base:base + stride] == prev[base:base + stride]:
                    continue
                still = []
                for col in pending:
                    a = base + col * TILE * 4
                    b = min(a + TILE * 4, base + stride)
                    if raw[a:b] != prev[a:b]:
                        out.add((col, row))
                    else:
                        still.append(col)
                pending = still
                if not pending:
                    break
        return out

    def feed(self, now, raw):
        """Take in a frame."""
        first = self.prev is None
        changed = self._changed(raw)
        self.prev = raw
        self.share = 0.0 if first else len(changed) / (self.cols * self.rows)
        for tile in changed:
            crc = self._crc(raw, tile)
            self.cur[tile] = crc
            if first:
                continue
            times = self.times.setdefault(tile, deque(maxlen=FIDGET_CHANGES))
            times.append(now)
            known = self.known.setdefault(tile, deque(maxlen=KNOWN_STATES))
            if len(times) == FIDGET_CHANGES and now - times[0] <= FIDGET_WINDOW:
                self.fidgeting.add(tile)
                if crc not in known:
                    known.append(crc)
            else:
                self.last_change = now
        for tile in [t for t in self.fidgeting if now - self.times[t][0] > FIDGET_WINDOW]:
            self.fidgeting.discard(tile)
        if self.last_sent is not None:
            for tile in changed:
                if self.cur[tile] != self.sent.get(tile):
                    self.dirty.add(tile)
                else:
                    self.dirty.discard(tile)
        if self._news() or self._is_busy():
            if self.first_dirty is None:
                self.first_dirty = now
        else:
            self.first_dirty = None

    def _is_busy(self):
        return len(self.fidgeting) >= max(BUSY_MIN_TILES, BUSY_SHARE * self.cols * self.rows)

    def _news(self):
        """Tiles that differ from the last look and are not just fidgeting."""
        out = set()
        for tile in self.dirty:
            if tile in self.fidgeting:
                continue
            known = self.known.get(tile, ())
            if self.cur[tile] in known and self.sent.get(tile) in known:
                continue
            out.add(tile)
        return out

    def ready(self, now):
        """True when a look is worthwhile right now."""
        if self.prev is None:
            return False
        if self.last_sent is None:
            return True
        if now - self.last_sent < self.gap or self.first_dirty is None:
            return False
        if self._news() and now - self.last_change >= self.settle:
            return True
        return now - self.first_dirty >= self.busy

    def differs(self):
        return bool(self.dirty)

    def take(self, now):
        """Mark the current frame as looked at, and say what changed."""
        change = None
        if self.last_sent is not None:
            tiles = self._news()
            if self._is_busy():
                tiles |= self.dirty & self.fidgeting
            tiles = tiles or self.dirty
            if tiles:
                left = min(c for c, _ in tiles) * TILE
                top = min(r for _, r in tiles) * TILE
                right = min((max(c for c, _ in tiles) + 1) * TILE, self.width)
                bottom = min((max(r for _, r in tiles) + 1) * TILE, self.height)
                change = Change((left, top, right - left, bottom - top),
                                len(tiles) / (self.cols * self.rows))
        self.sent = dict(self.cur)
        self.dirty.clear()
        self.first_dirty = None
        self.last_sent = now
        return change


def describe(change, width, height):
    """Plain words for where and how much."""
    if change is None:
        return "no visible change"
    x, y, w, h = change.box
    percent = max(1, round(change.share * 100))
    if w > width * 0.7 and h > height * 0.7:
        return f"changed across the box ({percent}%)"
    cx, cy = (x + w / 2) / width, (y + h / 2) / height
    across = "left" if cx < 0.36 else "right" if cx > 0.64 else ""
    down = "top" if cy < 0.36 else "bottom" if cy > 0.64 else ""
    where = " ".join(p for p in (down, across) if p) or "middle"
    return f"changed at the {where} ({percent}%)"
