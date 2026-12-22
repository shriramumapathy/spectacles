"""Find the video on a screen, so the user can pick it with one click.

A few stills taken a moment apart show what is moving. The biggest moving patch
is then widened to the straight edges around it, which is where a player ends
and the page begins.
"""

from .detect import TILE, Detector

SMALLEST = 0.03         # of the screen
JUMP = 18               # brightness step that counts as an edge
ALONG = 0.45            # share of an edge that must show the step
SAMPLES = 48


def paint_out(raw, width, height, rects, box):
    """Replace what we drew around the box with whatever is next to it on the far side,
    so that our own frame is never taken for the edge of the video."""
    out = bytearray(raw)
    bx, by, bw, bh = box
    for x, y, w, h in rects:
        left, top, right, bottom = max(0, x), max(0, y), min(width, x + w), min(height, y + h)
        if left >= right or top >= bottom:
            continue
        if y + h <= by or y >= by + bh:
            row = top - 1 if y + h <= by else bottom
            if 0 <= row < height:
                line = bytes(out[(row * width + left) * 4:(row * width + right) * 4])
                for at in range(top, bottom):
                    out[(at * width + left) * 4:(at * width + right) * 4] = line
        elif x + w <= bx or x >= bx + bw:
            col = left - 1 if x + w <= bx else right
            if 0 <= col < width:
                for at in range(top, bottom):
                    pixel = bytes(out[(at * width + col) * 4:(at * width + col) * 4 + 4])
                    out[(at * width + left) * 4:(at * width + right) * 4] = pixel * (right - left)
    return bytes(out)


def moving_patch(stills, width, height):
    """Bounding box of the biggest patch that changes from still to still."""
    grid = Detector(width, height)
    grid.prev = stills[0]
    counts = {}
    for still in stills[1:]:
        for tile in grid._changed(still):
            counts[tile] = counts.get(tile, 0) + 1
        grid.prev = still
    left = {t for t, n in counts.items() if n >= min(2, len(stills) - 1)}
    best, most = None, 0
    while left:
        stack, patch = [left.pop()], []
        while stack:
            col, row = stack.pop()
            patch.append((col, row))
            for dc in (-2, -1, 0, 1, 2):
                for dr in (-2, -1, 0, 1, 2):
                    near = (col + dc, row + dr)
                    if near in left:
                        left.discard(near)
                        stack.append(near)
        if len(patch) > most:
            cols, rows = [c for c, _ in patch], [r for _, r in patch]
            x, y = min(cols) * TILE, min(rows) * TILE
            best = (x, y, min(width, (max(cols) + 1) * TILE) - x, min(height, (max(rows) + 1) * TILE) - y)
            most = len(patch)
    if not best or best[2] * best[3] < SMALLEST * width * height or min(best[2], best[3]) < 3 * TILE:
        return None
    return best


class _Edges:
    def __init__(self, raw, width, height):
        self.raw, self.width, self.height = raw, width, height

    def _line(self, upright, at, a, b):
        """Brightness along one column (upright) or row, sampled between a and b."""
        raw, w = self.raw, self.width
        out = []
        for i in range(SAMPLES):
            along = a + (2 * i + 1) * (b - a) // (2 * SAMPLES)
            p = ((along * w + at) if upright else (at * w + along)) * 4
            out.append(raw[p] + 2 * raw[p + 1] + raw[p + 2] >> 2)
        return out

    def is_edge(self, upright, inside, step, a, b):
        """Does the picture end between line `inside` and the next one outwards?"""
        limit = self.width if upright else self.height
        if not 0 <= inside + 3 * step < limit:
            return False
        one, two, far = (self._line(upright, inside + n * step, a, b) for n in (0, 1, 3))
        jumps = sum(abs(p - q) > JUMP for p, q in zip(one, two))
        rough = sum(abs(p - q) > 6 for p, q in zip(two, far))
        return jumps >= ALONG * SAMPLES and rough <= 0.2 * SAMPLES

    def outward(self, upright, start, step, a, b):
        """First edge from start outwards, as the last line inside. None at the border."""
        limit = self.width if upright else self.height
        at = max(0, min(limit - 1, start))
        while 0 <= at < limit:
            if self.is_edge(upright, at, step, a, b):
                return at
            at += step
        return None


def find(stills, width, height, whole=False):
    """The player as (x, y, w, h), or None when there is no clear one.

    whole says the window fills the screen, so a video with no edges is all of it."""
    box = moving_patch(stills, width, height)
    if not box:
        return None
    edges = _Edges(stills[-1], width, height)
    x, y, w, h = box
    left, top, right, bottom = x, y, x + w - 1, y + h - 1
    for _ in range(2):
        # Motion is found in tiles, so the real edge may be up to a tile inside.
        found = (edges.outward(True, left + TILE, -1, top, bottom), edges.outward(False, top + TILE, -1, left, right),
                 edges.outward(True, right - TILE, 1, top, bottom), edges.outward(False, bottom - TILE, 1, left, right))
        left = 0 if found[0] is None else found[0]
        top = 0 if found[1] is None else found[1]
        right = width - 1 if found[2] is None else found[2]
        bottom = height - 1 if found[3] is None else found[3]
    if all(f is None for f in found):
        return (0, 0, width, height) if whole else None
    # A wide player may run from side to side. Any other missing edge is a guess, so give up.
    if (found[0] is None) != (found[2] is None) or (found[3] is None and not whole):
        return None
    out = (left, top, right - left + 1, bottom - top + 1)
    return out if min(out[2:]) >= 3 * TILE else None


def still_there(raw, width, height, box):
    """Do at least three sides of the box still look like the edge of a player?"""
    edges = _Edges(raw, width, height)
    x, y, w, h = box
    right, bottom = x + w - 1, y + h - 1
    sides = ((True, x, -1, y, bottom), (False, y, -1, x, right), (True, right, 1, y, bottom),
             (False, bottom, 1, x, right))
    return sum(edges.is_edge(*side) for side in sides) >= 3
