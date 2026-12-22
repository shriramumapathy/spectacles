"""Turn a stretch of video into one picture: a few stills, in order.

Stills are chosen where the picture differs most, so a car chase gets six and
a talking head gets one or two.
"""

SMALL = (24, 14)        # samples per still, for telling scenes apart
MOST = 6                # stills in one picture
KEPT = 40               # candidates held between looks
WIDE = 1536             # width of the finished picture
SAME = 5.0              # average difference (0 to 255) below which two stills are alike
GAP = 4
# Film has noise in its finest shades. Dropping them halves the file and shows no difference.
FEWER = bytes(min(255, (v + 2) // 4 * 4) if v < 254 else 255 for v in range(256))


def signature(raw, width, height):
    """A tiny copy of the picture, in color."""
    cols, rows = SMALL
    out = bytearray()
    for r in range(rows):
        base = ((2 * r + 1) * height // (2 * rows)) * width
        for c in range(cols):
            at = (base + (2 * c + 1) * width // (2 * cols)) * 4
            out += raw[at:at + 3]
    return bytes(out)


def difference(a, b):
    return sum(abs(x - y) for x, y in zip(a, b)) / len(a)


def choose(shots, most=MOST):
    """Pick the shots that differ most from each other. Always includes the newest.

    shots is a list of (time, signature, ...), oldest first."""
    picked = [len(shots) - 1]
    far = [difference(s[1], shots[-1][1]) for s in shots]
    while len(picked) < most:
        best = max(range(len(shots)), key=far.__getitem__)
        if far[best] < SAME:
            break
        picked.append(best)
        far = [min(f, difference(s[1], shots[best][1])) for f, s in zip(far, shots)]
    return [shots[i] for i in sorted(picked)]


class Reel:
    """Collects candidates between looks."""

    def __init__(self, cairo, width, height):
        self.cairo, self.width, self.height = cairo, width, height
        # Candidates are stored at the size used when two sit side by side.
        fit = min(1.0, (WIDE - GAP) / 2 / width, WIDE * 0.45 / height)
        self.size = max(1, round(width * fit)), max(1, round(height * fit))
        self.shots = []
        self.last = None        # signature of the newest still Claude was given

    def add(self, now, raw, steady=None):
        """steady is the same picture without our own windows blanked out."""
        self.shots.append((now, signature(steady or raw, self.width, self.height),
                           self._scaled(raw, (self.width, self.height), self.size)))
        if len(self.shots) > KEPT:
            # A long wait: thin out the older half and keep the span.
            half = KEPT // 2
            self.shots = self.shots[:half:2] + self.shots[half:]

    def moved(self):
        """Has anything happened that the last look did not show?"""
        return bool(self.shots) and (
            self.last is None or any(difference(s[1], self.last) >= SAME for s in self.shots))

    def drop(self):
        """Skip this stretch without showing it."""
        if self.shots:
            self.last = self.shots[-1][1]
        self.shots = []

    def cut(self, latest, shots=None):
        """Returns (times, pixels, width, height) and starts a new reel."""
        shots = shots or choose(self.shots)
        self.last = shots[-1][1]
        self.shots = []
        times = [s[0] for s in shots]
        if len(shots) == 1:
            fit = min(1.0, WIDE / self.width, WIDE * 0.75 / self.height)
            size = max(1, round(self.width * fit)), max(1, round(self.height * fit))
            raw = latest if fit == 1.0 else self._scaled(latest, (self.width, self.height), size)
            return times, raw.translate(FEWER), size[0], size[1]
        sheet, width, height = self._sheet([s[2] for s in shots])
        return times, sheet.translate(FEWER), width, height

    def _sheet(self, stills):
        w, h = self.size
        cols = min(len(stills), 2 if len(stills) in (2, 4) else 3)
        fit = min(1.0, (WIDE - GAP * (cols - 1)) / cols / w)
        pw, ph = max(1, int(w * fit)), max(1, int(h * fit))
        rows = -(-len(stills) // cols)
        width, height = cols * pw + (cols - 1) * GAP, rows * ph + (rows - 1) * GAP
        out = bytearray(b"\xff" * (width * height * 4))
        for i, still in enumerate(stills):
            if (pw, ph) != self.size:
                still = self._scaled(still, self.size, (pw, ph))
            left, top = i % cols * (pw + GAP), i // cols * (ph + GAP)
            for y in range(ph):
                at = ((top + y) * width + left) * 4
                out[at:at + pw * 4] = still[y * pw * 4:(y + 1) * pw * 4]
        return bytes(out), width, height

    def _scaled(self, raw, old, new):
        if old == new:
            return bytes(raw)
        cairo = self.cairo
        out = bytearray(new[0] * new[1] * 4)
        source = cairo.image(raw, *old)
        target = cairo.image(out, *new)
        cr = cairo.create(target)
        cairo.scale(cr, new[0] / old[0], new[1] / old[1])
        cairo.set_source_surface(cr, source, 0, 0)
        cairo.paint(cr)
        cairo.destroy(cr)
        cairo.surface_flush(target)
        cairo.surface_destroy(target)
        cairo.surface_destroy(source)
        return bytes(out)
