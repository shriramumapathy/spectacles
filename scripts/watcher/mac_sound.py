"""What the speakers are playing on macOS 13 and later, through ScreenCaptureKit. Never the microphone."""

import array

from .hearing import HearingError
from .steady import Steady


class MacSound(Steady):
    def __init__(self, rate, chunk):
        super().__init__(rate, chunk)
        self.stream = None
        from . import objc
        if objc.version() < (13, 0):
            raise HearingError("Hearing needs macOS 13 or later. Watching without sound still works.")
        self.open()

    def open(self):
        """Reopened after a long silence, which here means nothing is wrong, so keep a stream that is fine."""
        if self.stream and not self.stream.ended:
            return
        self.close()
        from .mac_capture import CaptureError, Stream
        try:
            self.stream = Stream(sound=self._arrived)
        except CaptureError as error:
            raise HearingError(str(error)) from error
        self.reset()

    def _arrived(self, data):
        floats = array.array("f", data)
        self.put([max(-32768, min(32767, int(s * 32768))) for s in floats])

    def fetch(self):
        if self.stream.ended:
            self.open()

    def close(self):
        if self.stream:
            self.stream.close()
            self.stream = None
