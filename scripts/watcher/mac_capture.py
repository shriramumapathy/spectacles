"""ScreenCaptureKit: pictures and sound of one display."""

import ctypes as C
import os
import threading
import time

from .objc import (P, Pool, Rect, Time, array_of, bind, block, cls, framework, items, lib_system, make_class, new,
                   release, send, text)

graphics, media, video = framework("CoreGraphics"), framework("CoreMedia"), framework("CoreVideo")
framework("ScreenCaptureKit")
appkit = framework("AppKit")
bind(graphics, {
    "CGMainDisplayID": (C.c_uint32, []), "CGPreflightScreenCaptureAccess": (C.c_bool, []),
    "CGRequestScreenCaptureAccess": (C.c_bool, []), "CGDisplayBounds": (Rect, [C.c_uint32]),
    "CGDisplayCopyDisplayMode": (P, [C.c_uint32]), "CGDisplayModeGetPixelWidth": (C.c_size_t, [P]),
    "CGDisplayModeGetWidth": (C.c_size_t, [P]), "CGDisplayModeRelease": (None, [P]),
})
bind(media, {
    "CMSampleBufferGetImageBuffer": (P, [P]), "CMSampleBufferGetDataBuffer": (P, [P]),
    "CMBlockBufferGetDataLength": (C.c_size_t, [P]),
    "CMBlockBufferCopyDataBytes": (C.c_int32, [P, C.c_size_t, C.c_size_t, P]),
})
bind(video, {
    "CVPixelBufferRetain": (P, [P]), "CVPixelBufferRelease": (None, [P]),
    "CVPixelBufferLockBaseAddress": (C.c_int32, [P, C.c_uint64]),
    "CVPixelBufferUnlockBaseAddress": (C.c_int32, [P, C.c_uint64]),
    "CVPixelBufferGetBaseAddress": (P, [P]), "CVPixelBufferGetBytesPerRow": (C.c_size_t, [P]),
    "CVPixelBufferGetWidth": (C.c_size_t, [P]), "CVPixelBufferGetHeight": (C.c_size_t, [P]),
})
bind(lib_system, {"dispatch_queue_create": (P, [C.c_char_p, P])})
bind(appkit, {"NSApplicationLoad": (C.c_bool, [])})

PICTURE, SOUND = 0, 1
NO_PERMISSION = (
    "macOS has not allowed screen recording yet. In System Settings, open Privacy & Security, then Screen & System "
    "Audio Recording, and switch on the app you run Claude Code in (Terminal, iTerm, VS Code or Claude). Quit that app "
    "and open it again, then try once more.")


class CaptureError(Exception):
    """Something the user can act on."""


def allowed():
    """True if this app may record the screen. The first time, macOS asks the user."""
    return bool(graphics.CGPreflightScreenCaptureAccess() or graphics.CGRequestScreenCaptureAccess())


def scale_of(display):
    """Pixels per point."""
    mode = graphics.CGDisplayCopyDisplayMode(display)
    if not mode:
        return 1.0
    wide, points = graphics.CGDisplayModeGetPixelWidth(mode), graphics.CGDisplayModeGetWidth(mode)
    graphics.CGDisplayModeRelease(mode)
    return wide / points if points else 1.0


_streams = {}           # our output object: the Stream it belongs to
_output = None


def _output_class():
    global _output
    if _output is None:
        def arrived(me, _stream, sample, kind):
            if me in _streams:
                _streams[me].arrived(sample, kind)

        def stopped(me, _stream, _error):
            if me in _streams:
                _streams[me].ended = True
        _output = make_class("SpectaclesOutput", "NSObject", {
            "stream:didOutputSampleBuffer:ofType:": (None, [P, P, C.c_long], b"v@:@^{opaqueCMSampleBuffer=}q", arrived),
            "stream:didStopWithError:": (None, [P, P], b"v@:@@", stopped),
        }, ("SCStreamOutput", "SCStreamDelegate"))
    return _output


def _wait(start, what, seconds=10):
    """Run start(block) and wait for the (thing, error) or (error) its completion handler gets."""
    done, got = threading.Event(), []

    def finished(*args):
        got.extend(send(a, "retain") if a else None for a in args)
        done.set()
    start(finished)
    if not done.wait(seconds):
        raise CaptureError(f"macOS did not answer when asked to {what}.")
    if got[-1]:
        why = text(send(got[-1], "localizedDescription"))
        code = send(got[-1], "code", res=C.c_long)
        raise CaptureError(NO_PERMISSION if code == -3801 else f"macOS refused to {what}: {why}")
    return got[0]


class Stream:
    """The newest picture of a display, or its sound."""

    def __init__(self, display=None, sound=None):
        """With sound, a function that takes bytes of 32-bit floats, there are no pictures."""
        appkit.NSApplicationLoad()          # without a connection to the window server, macOS ends us
        self.sound = sound
        self.lock = threading.Lock()
        self.buffer, self.ended, self.hides_us = None, False, False
        self.output = self.stream = None
        if not allowed():
            raise CaptureError(NO_PERMISSION)
        with Pool():
            self._open(display or graphics.CGMainDisplayID())

    def _open(self, display):
        kind = cls("SCShareableContent")
        content = _wait(lambda done: send(
            kind, "getShareableContentExcludingDesktopWindows:onScreenWindowsOnly:completionHandler:", False, False,
            block(done, P, P), res=None, kinds=(C.c_bool, C.c_bool, P)), "list the displays")
        shown = [d for d in items(send(content, "displays")) if send(d, "displayID", res=C.c_uint32) == display]
        if not shown:
            raise CaptureError("macOS did not offer the display your pointer is on.")
        us = [a for a in items(send(content, "applications")) if send(a, "processID", res=C.c_int32) == os.getpid()]
        self.hides_us = bool(us)
        chosen = send(send(cls("SCContentFilter"), "alloc"),
                      "initWithDisplay:excludingApplications:exceptingWindows:", shown[0], array_of(us), array_of([]))
        set_up = new("SCStreamConfiguration")
        scale = scale_of(display)
        wide, high = ((2, 2) if self.sound else
                      (round(send(shown[0], n, res=C.c_long) * scale) for n in ("width", "height")))
        send(set_up, "setWidth:", wide, res=None, kinds=(C.c_size_t,))
        send(set_up, "setHeight:", high, res=None, kinds=(C.c_size_t,))
        send(set_up, "setPixelFormat:", 0x42475241, res=None, kinds=(C.c_uint32,))         # BGRA
        send(set_up, "setMinimumFrameInterval:", Time(1, 1 if self.sound else 12, 1, 0), res=None, kinds=(Time,))
        send(set_up, "setShowsCursor:", False, res=None, kinds=(C.c_bool,))
        send(set_up, "setQueueDepth:", 4, res=None, kinds=(C.c_long,))
        if self.sound:
            send(set_up, "setCapturesAudio:", True, res=None, kinds=(C.c_bool,))
            send(set_up, "setSampleRate:", 16000, res=None, kinds=(C.c_long,))
            send(set_up, "setChannelCount:", 1, res=None, kinds=(C.c_long,))
        self.output = send(send(_output_class(), "alloc"), "init")
        _streams[self.output] = self
        self.stream = send(send(cls("SCStream"), "alloc"), "initWithFilter:configuration:delegate:", chosen, set_up,
                           self.output)
        queue = lib_system.dispatch_queue_create(b"spectacles", None)
        for number in (PICTURE, SOUND) if self.sound else (PICTURE,):
            error = P()
            if not send(self.stream, "addStreamOutput:type:sampleHandlerQueue:error:", self.output, number, queue,
                        C.byref(error), res=C.c_bool, kinds=(P, C.c_long, P, P)):
                raise CaptureError("macOS refused to record the screen: "
                                   + text(send(error, "localizedDescription")))
        _wait(lambda done: send(self.stream, "startCaptureWithCompletionHandler:", block(done, P), res=None),
              "record the screen")
        for thing in (chosen, set_up, content):
            release(thing)

    def arrived(self, sample, kind):
        """On a thread of macOS's own."""
        if kind == SOUND and self.sound:
            data = media.CMSampleBufferGetDataBuffer(sample)
            size = media.CMBlockBufferGetDataLength(data) if data else 0
            if size:
                out = C.create_string_buffer(size)
                if media.CMBlockBufferCopyDataBytes(data, 0, size, out) == 0:
                    self.sound(out.raw)
        elif kind == PICTURE and not self.sound:
            image = media.CMSampleBufferGetImageBuffer(sample)
            if image:                   # there is none when nothing changed
                with self.lock:
                    old, self.buffer = self.buffer, video.CVPixelBufferRetain(image)
                if old:
                    video.CVPixelBufferRelease(old)

    def wait(self, seconds=8):
        """For the first picture."""
        end = time.monotonic() + seconds
        while not self.buffer and not self.ended and time.monotonic() < end:
            time.sleep(0.02)
        return bool(self.buffer)

    def read(self, rect=None):
        """(BGRX bytes, width, height) of a rectangle in pixels, or of everything. Black beyond the edges."""
        with self.lock:
            image = self.buffer and video.CVPixelBufferRetain(self.buffer)
        if not image:
            return None
        try:
            if video.CVPixelBufferLockBaseAddress(image, 1):
                return None
            wide, high = video.CVPixelBufferGetWidth(image), video.CVPixelBufferGetHeight(image)
            base, stride = video.CVPixelBufferGetBaseAddress(image), video.CVPixelBufferGetBytesPerRow(image)
            x, y, w, h = rect or (0, 0, wide, high)
            left, right = max(0, x), min(wide, x + w)
            rows = []
            for row in range(y, y + h):
                if 0 <= row < high and left < right:
                    rows.append(bytes((left - x) * 4) + C.string_at(base + row * stride + left * 4, (right - left) * 4)
                                + bytes((x + w - right) * 4))
                else:
                    rows.append(bytes(w * 4))
            video.CVPixelBufferUnlockBaseAddress(image, 1)
            return b"".join(rows), w, h
        finally:
            video.CVPixelBufferRelease(image)

    def close(self):
        stream, self.stream = self.stream, None
        if stream:
            try:
                _wait(lambda done: send(stream, "stopCaptureWithCompletionHandler:", block(done, P), res=None),
                      "stop recording", 3)
            except CaptureError:
                pass                    # it had stopped already
            release(stream)
        _streams.pop(self.output, None)
        with self.lock:
            old, self.buffer = self.buffer, None
        if old:
            video.CVPixelBufferRelease(old)
