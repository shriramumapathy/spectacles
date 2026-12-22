"""Notice when a video has looped, so Claude is not shown the same thing twice."""

import difflib
import re
from collections import deque

from .film import difference

ALIKE = 9.0             # average difference below which two moments are the same
DRIFT = 0.9             # seconds of slack between the two passes
APART = 4.0             # a repeat must be at least this much later
FEWEST = 3              # different pictures needed before calling it a loop
REMEMBER = 2400         # moments, ten minutes or more


def _words(text):
    return re.findall(r"\w+", text.lower())


class Memory:
    def __init__(self):
        self.moments = deque(maxlen=REMEMBER)
        self.lines = deque(maxlen=400)

    def forget(self):
        self.moments.clear()
        self.lines.clear()

    @staticmethod
    def _small(signature):
        return signature[::7]

    def see(self, at, signature):
        self.moments.append((at, self._small(signature)))

    def looped(self, shots):
        """Were all these shots seen before, in the same order and at the same pace?"""
        # A talking head matches itself at any time, so only a strip with some variety counts.
        different = []
        for shot in shots:
            if all(difference(shot[1], other) >= ALIKE for other in different):
                different.append(shot[1])
        if len(different) < FEWEST:
            return False
        matches = []
        for shot in shots:
            small = self._small(shot[1])
            matches.append([shot[0] - at for at, old in self.moments
                            if shot[0] - at >= APART and difference(small, old) < ALIKE])
        needed = max(FEWEST, -(-len(shots) * 4 // 5))
        for offset in {round(o, 1) for found in matches for o in found}:
            if offset >= APART and sum(any(abs(o - offset) <= DRIFT for o in f) for f in matches) >= needed:
                return True
        return False

    def heard_before(self, at, text):
        """Remember a line, and say whether it was said before."""
        words = _words(text)
        before = len(words) >= 4 and any(
            at - then > APART and difflib.SequenceMatcher(None, words, old).ratio() >= 0.8
            for then, old in self.lines)
        self.lines.append((at, words))
        return before
