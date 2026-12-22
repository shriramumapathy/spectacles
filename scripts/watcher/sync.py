"""Put spoken words under the picture that was on screen while they were said.

A strip comes with spans: [from, to, still]. still counts from 1, and is 0 for a
moment that no still in the strip shows. Words come with a time each.
"""

EARLY = 0.15        # seconds by which sound is caught before the speakers play it and its picture shows
SLACK = 0.3         # seconds a word may fall outside the spans it belongs to


def times(at, text, offsets=None, end=None):
    """A time for every word: the measured ones if they fit, or spread evenly."""
    count = len(text.split())
    if offsets and len(offsets) == count:
        return [at + o for o in offsets]
    length = max(0.0, (end or at) - at)
    return [at + length * i / count for i in range(count)]


def where(strips, at):
    """(look, still) on screen at that time, or None. strips are (look, spans), oldest first."""
    for look, spans in reversed(strips):
        if spans and spans[0][0] - SLACK <= at <= spans[-1][1] + SLACK:
            return look, min(spans, key=lambda s: max(s[0] - at, at - s[1], 0))[2]
    return None


def place(text, moments, strips, look=None):
    """The text with a mark wherever the picture changed, such as [still 3]. Another look than the
    given one is named too."""
    out, last = [], None
    for word, at in zip(text.split(), moments):
        now = where(strips, at + EARLY)
        if now and now != last:
            name = f"still {now[1]}" if now[1] else "a shot not in the stills"
            out.append(f"[{name}]" if now[0] == look else f"[look {now[0]}, {name}]")
            last = now
        out.append(word)
    return " ".join(out)
