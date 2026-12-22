"""Where pixels come from. Each source offers still(), choose(box, bounds),
grab() and closed(). Add a platform by adding a source."""

import os
import secrets
import sys
import time

from . import png, ui


class SourceError(Exception):
    """Something the user can act on."""


class ScreenSource:
    """Reads the box straight from the desktop, on X11 and Windows."""

    monitor = None      # set when the desktop shares just one monitor, and arranges our windows itself
    area = None         # the part of the desktop the picker covers, if that is not all of it

    def __init__(self, display):
        self.dp = display
        self.box = None

    def still(self):
        w, h = self.dp.size()
        raw = self.dp.grab_pixels((0, 0, w, h))
        if raw is None:
            raise SourceError("The desktop refused a screenshot.")
        return raw, w, h

    def choose(self, box, _bounds):
        self.box = box
        return box[2], box[3]

    def look_at(self, rect):
        """Pixels of any part of the screen, for finding the video again. Never shown to Claude."""
        return self.dp.grab_pixels(rect)

    def grab(self):
        return self.dp.grab_pixels(self.box)

    def closed(self):
        return False

    def close(self):
        pass


class PortalSource:
    """Reads one monitor through the Wayland desktop portal and PipeWire.

    The desktop shows its own share prompt first, so the user agrees twice:
    once to share the monitor with this program, once to the box Claude sees.
    """

    area = None
    BUS = "org.freedesktop.portal.Desktop"
    PATH = "/org/freedesktop/portal/desktop"
    CAST = "org.freedesktop.portal.ScreenCast"

    def __init__(self, display):
        import gi
        gi.require_version("Gst", "1.0")
        gi.require_version("GstApp", "1.0")
        from gi.repository import Gio, GLib, Gst, GstApp  # noqa: F401
        self.Gio, self.GLib, self.Gst = Gio, GLib, Gst
        Gst.init(None)
        if not Gst.ElementFactory.find("pipewiresrc"):
            raise SourceError("GStreamer's PipeWire plugin is missing. Install it with your package "
                              "manager (Debian and Ubuntu: gstreamer1.0-pipewire).")
        self.dp = display
        self.rect = None
        self.ended = False
        self.latest = None
        self.pipeline = None
        self.session = None
        try:
            self.bus = Gio.bus_get_sync(Gio.BusType.SESSION)
            self._open()
        except GLib.Error as error:
            raise SourceError(f"Your desktop's screen sharing service did not answer ({error.message}). "
                              "Check that xdg-desktop-portal and the backend for your desktop are "
                              "installed.") from error

    def _call(self, method, signature, args, options, timeout):
        """Portal calls answer through a signal on a request object."""
        GLib = self.GLib
        token = "w" + secrets.token_hex(8)
        sender = self.bus.get_unique_name()[1:].replace(".", "_")
        path = f"{self.PATH}/request/{sender}/{token}"
        answer = []
        sub = self.bus.signal_subscribe(self.BUS, "org.freedesktop.portal.Request", "Response", path, None,
                                        self.Gio.DBusSignalFlags.NONE,
                                        lambda *a: answer.append(a[5].unpack()))
        options = dict(options, handle_token=GLib.Variant("s", token))
        self.bus.call_sync(self.BUS, self.PATH, self.CAST, method,
                           GLib.Variant(signature, tuple(args) + (options,)), None,
                           self.Gio.DBusCallFlags.NONE, 10000, None)
        deadline = time.monotonic() + timeout
        context = GLib.MainContext.default()
        while not answer and time.monotonic() < deadline:
            context.iteration(False)
            time.sleep(0.02)
        self.bus.signal_unsubscribe(sub)
        if not answer:
            raise SourceError("The desktop's share prompt was not answered in time.")
        code, results = answer[0]
        if code == 1:
            raise Cancelled()
        if code:
            raise SourceError("The desktop closed its share prompt without sharing.")
        return results

    def _open(self):
        V = self.GLib.Variant
        got = self._call("CreateSession", "(a{sv})", (),
                         {"session_handle_token": V("s", "s" + secrets.token_hex(8))}, 15)
        self.session = got["session_handle"]
        self.bus.signal_subscribe(self.BUS, "org.freedesktop.portal.Session", "Closed", self.session, None,
                                  self.Gio.DBusSignalFlags.NONE, lambda *_: self._end())
        self._call("SelectSources", "(oa{sv})", (self.session,),
                   {"types": V("u", 1), "multiple": V("b", False), "cursor_mode": V("u", 1)}, 15)
        got = self._call("Start", "(osa{sv})", (self.session, ""), {}, 150)
        node, props = got["streams"][0]
        self.position, self.logical = props.get("position", (0, 0)), props.get("size")
        reply, fds = self.bus.call_with_unix_fd_list_sync(
            self.BUS, self.PATH, self.CAST, "OpenPipeWireRemote", V("(oa{sv})", (self.session, {})),
            None, self.Gio.DBusCallFlags.NONE, 10000, None, None)
        fd = fds.get(reply.unpack()[0])
        self.pipeline = self.Gst.parse_launch(
            f"pipewiresrc fd={fd} path={node} do-timestamp=true always-copy=true ! videoconvert ! "
            "video/x-raw,format=BGRx ! appsink name=out max-buffers=1 drop=true sync=false")
        self.sink = self.pipeline.get_by_name("out")
        self.pipeline.set_state(self.Gst.State.PLAYING)
        deadline = time.monotonic() + 15
        while self.latest is None and not self.ended and time.monotonic() < deadline:
            self._pump()
            time.sleep(0.03)
        if self.latest is None:
            raise SourceError("The desktop agreed to share, but no picture arrived.")

    def _end(self):
        self.ended = True

    def _pump(self):
        context = self.GLib.MainContext.default()
        while context.pending():
            context.iteration(False)
        message = self.pipeline.get_bus().pop_filtered(self.Gst.MessageType.ERROR | self.Gst.MessageType.EOS)
        if message:
            self.ended = True
        while True:
            sample = self.sink.try_pull_sample(0)
            if not sample:
                return
            shape = sample.get_caps().get_structure(0)
            buffer = sample.get_buffer()
            self.latest = (buffer.extract_dup(0, buffer.get_size()), shape.get_value("width"),
                           shape.get_value("height"))

    @property
    def monitor(self):
        """The shared monitor in XWayland coordinates."""
        monitors = self.dp.monitors()
        if len(monitors) == 1 or not self.logical:
            return monitors[0]
        # The portal speaks logical pixels and XWayland may not, so compare
        # sizes and positions after bringing both to the same scale.
        px, py = self.position
        lw, lh = self.logical
        return min(monitors, key=lambda m: abs(m[0] * lw / m[2] - px) + abs(m[1] * lh / m[3] - py)
                   + abs(m[2] / m[3] - lw / lh) * 1000)

    def still(self):
        self._pump()
        return self.latest

    def choose(self, box, bounds):
        """Map a box in XWayland coordinates onto the shared picture."""
        _raw, w, h = self.latest
        fx, fy = w / bounds[2], h / bounds[3]
        left, top = round((box[0] - bounds[0]) * fx), round((box[1] - bounds[1]) * fy)
        self.scale = (fx, fy)
        self.rect = ui.clamp((left, top, round(box[2] * fx), round(box[3] * fy)), (0, 0, w, h))
        self.shape = (w, h)
        # Pictures still in the pipe may show the picker itself, so let them go
        # by. Closing the picker makes the desktop send a fresh one.
        settled = time.monotonic() + 0.5
        while time.monotonic() < settled:
            self._pump()
            time.sleep(0.03)
        return self.rect[2], self.rect[3]

    def grab(self):
        self._pump()
        raw, w, h = self.latest
        if (w, h) != self.shape:
            # The monitor changed resolution, so the box no longer means anything.
            self.ended = True
            return None
        return png.crop(raw, w, self.rect)

    def closed(self):
        return self.ended

    def close(self):
        if self.pipeline:
            self.pipeline.set_state(self.Gst.State.NULL)
        if self.session:
            try:
                self.bus.call_sync(self.BUS, self.session, "org.freedesktop.portal.Session", "Close", None,
                                   None, self.Gio.DBusCallFlags.NONE, 2000, None)
            except self.GLib.Error:
                pass


class Cancelled(Exception):
    """The user backed out."""


def is_wayland():
    return sys.platform.startswith("linux") and bool(
        os.environ.get("WAYLAND_DISPLAY") or os.environ.get("XDG_SESSION_TYPE") == "wayland")


def open_source(display):
    if sys.platform == "darwin":
        from .mac import MacSource
        return MacSource(display)
    return PortalSource(display) if is_wayland() else ScreenSource(display)
