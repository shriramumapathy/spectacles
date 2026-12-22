"""Turn a stretch of video into one picture: a few stills, in order.

Stills are chosen one per scene and then where the picture differs most, so a
car chase gets the most and a talking head gets one or two. The quickest moment
inside a scene can get a burst of its own: stills a fraction of a second apart.
"""

import time

SMALL = (24, 14)        # samples per still, for telling scenes apart
MOST = 6                # stills in one picture
KEPT = 100              # candidates held between looks
WIDE = 1536             # width of the finished picture
CUT = 14.0              # difference between neighbours that means a new scene
SAME = 5.0              # average difference (0 to 255) below which two stills are alike
GAP = 4
STIR = 25.0             # change in the liveliest corner of the picture that counts as fast action
STANDOUT = 1.5          # times livelier than the rest of the strip, to be worth a burst
BURST, BURST_SPAN = 4, 0.9      # stills in a burst, and the seconds it covers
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


def stir(a, b):
    """How much the liveliest few spots changed. Sees a small thing fly across a calm picture."""
    spots = sorted((abs(a[i] - b[i]) + abs(a[i + 1] - b[i + 1]) + abs(a[i + 2] - b[i + 2])
                    for i in range(0, len(a) - 2, 3)), reverse=True)[:8]
    return sum(spots) / 3 / max(1, len(spots))


def burst(shots):
    """The fastest moment inside one scene, as a few shots close together. Empty if none stands out."""
    steps = [0.0] + [0.0 if difference(b[1], a[1]) >= CUT else stir(b[1], a[1]) for a, b in zip(shots, shots[1:])]
    usual = sorted(steps)[len(steps) // 2] if steps else 0
    best, found = 0.0, []
    for part in scenes(shots):
        for first in range(len(part)):
            run = [i for i in part[first:] if shots[i][0] - shots[part[first]][0] <= BURST_SPAN]
            if len(run) < BURST:
                continue
            moved = [steps[i] for i in run[1:]]
            score = sum(moved) / len(moved)
            if max(moved) >= STIR and score >= STANDOUT * usual and score > best:
                best, found = score, run
    return [shots[found[round(i * (len(found) - 1) / (BURST - 1))]] for i in range(BURST)] if found else []


def spans(shots, picked):
    """What each moment of a stretch looked like: [from, to, number of the still that shows it, or 0]."""
    out, number = [], {id(shot): i + 1 for i, shot in enumerate(picked)}
    for part in scenes(shots):
        mine = [shots[i] for i in part if id(shots[i]) in number]
        same = mine or [p for p in picked if difference(p[1], shots[part[len(part) // 2]][1]) < CUT]
        for i in part:
            at = shots[i][0]
            still = number[id(min(same, key=lambda s: abs(s[0] - at)))] if same else 0
            if out and out[-1][2] == still:
                out[-1][1] = at
            else:
                if out:                 # it changed somewhere between two shots
                    out[-1][1] = at = (out[-1][1] + at) / 2
                out.append([at, shots[i][0], still])
    return out


def scenes(shots):
    """Split shots wherever the picture jumps. Returns lists of positions."""
    out = [[0]] if shots else []
    for i in range(1, len(shots)):
        if difference(shots[i][1], shots[i - 1][1]) >= CUT:
            out.append([i])
        else:
            out[-1].append(i)
    return out


def choose(shots, most=MOST):
    """Pick the shots that tell the story: one from every scene, spread over the whole
    stretch, then more from wherever the picture still differs.

    shots is a list of (time, signature, ...), oldest first."""
    if not shots:
        return []
    parts = scenes(shots)
    if len(parts) > most:
        # Too many cuts for one picture: the longest scene from each equal share of the time.
        share = len(parts) / most
        parts = [max(parts[int(i * share):max(int(i * share) + 1, int((i + 1) * share))], key=len)
                 for i in range(most)]
    picked = [part[len(part) // 2] for part in parts]
    picked[-1] = parts[-1][-1]
    fresh = [picked[0]]
    for i in picked[1:]:        # a cut back to the same picture needs no second still, unless time has passed
        if all(difference(shots[i][1], shots[j][1]) >= SAME for j in fresh):
            fresh.append(i)
    picked = fresh
    far = [min(difference(s[1], shots[j][1]) for j in picked) for s in shots]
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
        self.quick = False      # something moves fast right now
        self.last = None        # signature of the newest still Claude was given

    def add(self, now, raw, steady=None):
        """steady is the same picture without our own windows blanked out."""
        self.shots.append((now, signature(steady or raw, self.width, self.height),
                           self._scaled(raw, (self.width, self.height), self.size)))
        self.quick = False
        if len(self.shots) > 1:
            new, old = self.shots[-1][1], self.shots[-2][1]
            self.quick = difference(new, old) < CUT and stir(new, old) >= STIR
        if len(self.shots) > KEPT:
            # A long wait: thin out the older half and keep the span.
            half = KEPT // 2
            self.shots = self.shots[:half:2] + self.shots[half:]

    @property
    def cuts(self):
        """Scene changes since the last look."""
        return max(0, len(scenes(self.shots)) - 1)

    def until(self, end):
        """The shots up to that time."""
        return [s for s in self.shots if s[0] <= end]

    def moved(self):
        """Has anything happened that the last look did not show?"""
        return bool(self.shots) and (
            self.last is None or any(difference(s[1], self.last) >= SAME for s in self.shots))

    def drop(self):
        """Skip this stretch without showing it."""
        if self.shots:
            self.last = self.shots[-1][1]
        self.shots = []

    def cut(self, latest, shots=None, end=None):
        """Returns (times, pixels, width, height) and starts a new reel. What came after end stays for the next."""
        shots = shots or choose(self.shots)
        whole = self.until(end) if end else self.shots
        self.last = (whole or shots)[-1][1]
        self.shots = self.shots[len(whole):]
        times = [s[0] for s in shots]
        newest = signature(latest, self.width, self.height)
        if len(shots) == 1 and (not end or difference(newest, shots[0][1]) < SAME):
            fit = min(1.0, WIDE / self.width, WIDE * 0.75 / self.height)
            size = max(1, round(self.width * fit)), max(1, round(self.height * fit))
            raw = latest if fit == 1.0 else self._scaled(latest, (self.width, self.height), size)
            return times, raw.translate(FEWER), size[0], size[1]
        sheet, width, height = self._sheet([s[2] for s in shots], [self._stamp(t) for t in times])
        return times, sheet.translate(FEWER), width, height

    def burst(self, shots):
        """A row of stills close together: (times, pixels, width, height)."""
        times = [s[0] for s in shots]
        names = [self._stamp(t) + f".{int(t * 10) % 10}" for t in times]
        sheet, width, height = self._sheet([s[2] for s in shots], names, len(shots) if self.size[0] < 2 * self.size[1]
                                           else 2)
        return times, sheet.translate(FEWER), width, height

    @staticmethod
    def _stamp(at):
        return time.strftime("%M:%S", time.localtime(at))

    def _sheet(self, stills, names=(), cols=None):
        w, h = self.size
        cols = cols or min(len(stills), 2 if len(stills) in (2, 4) else 3)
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
        if min(pw, ph) >= 90:
            self._name(out, width, height, [(i % cols * (pw + GAP), i // cols * (ph + GAP), f"{i + 1}  {name}")
                                            for i, name in enumerate(names)], max(12, ph / 20))
        return bytes(out), width, height

    def _name(self, out, width, height, names, size):
        """The number and time in the corner of each still, so that words can be matched to it."""
        cairo = self.cairo
        target = cairo.image(out, width, height)
        cr = cairo.create(target)
        cairo.font(cr, size, True)
        for x, y, text in names:
            cairo.set_source_rgba(cr, 0, 0, 0, 0.75)
            cairo.rectangle(cr, x, y, cairo.text_width(cr, text) + size, size * 1.5)
            cairo.fill(cr)
            cairo.text(cr, x + size / 2, y + size * 1.12, text, (1, 1, 1))
        cairo.destroy(cr)
        cairo.surface_flush(target)
        cairo.surface_destroy(target)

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
