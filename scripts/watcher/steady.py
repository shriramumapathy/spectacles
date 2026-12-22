"""Sound that arrives in packets, handed on by the clock."""

import array
import threading
import time

LAG = 0.06              # seconds a chunk may be late before silence takes its place


class Steady:
    """read() returns the next tenth of a second, also while nothing plays, when some systems send nothing."""

    def __init__(self, rate, chunk):
        self.rate, self.chunk = rate, chunk
        self.lock = threading.Lock()
        self.reset()

    def reset(self):
        self.held, self.due = array.array("h"), time.monotonic()

    def fetch(self):
        """For systems that have to be asked. Adds what is there with put()."""

    def put(self, samples):
        with self.lock:
            self.held.extend(samples)

    def read(self):
        self.due += self.chunk / self.rate
        while True:
            self.fetch()
            with self.lock:
                if len(self.held) < self.chunk and time.monotonic() > self.due + LAG:
                    self.held.extend([0] * (self.chunk - len(self.held)))
                if len(self.held) >= self.chunk:
                    out, self.held = self.held[:self.chunk], self.held[self.chunk:]
                    break
            time.sleep(0.01)
        # The computer slept, or sound came early: start the clock again from here.
        if abs(self.due - time.monotonic()) > 1:
            self.due = time.monotonic()
        return out
