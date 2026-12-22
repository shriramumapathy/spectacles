"""The watcher process: owns the box, takes the frames, talks to Claude."""

import json
import os
import select
import shutil
import signal
import socket
import time

from . import SLUG, png, runtime, ui
from .detect import Detector, describe
from .sources import Cancelled, SourceError, open_source
from .xlib import Cairo, Display, Missing

TICK = 0.4
KEEP_FRAMES = 12
LONELY = 300        # seconds without Claude before the watcher gives up
UNSEEN = 60         # seconds before sending another frame if the last went unopened
ZOOM_EDGE = 1500    # longer boxes also get a close-up of what changed

# settle: calm needed before a look. gap: least time between looks.
# busy: how often to look at something that never holds still.
MODES = {
    "quiet": {"settle": 0.8, "gap": 5.0, "busy": 20.0},
    "narrate": {"settle": 0.8, "gap": 8.0, "busy": 12.0},
    "interval": {"settle": 0.0, "gap": 0.0, "busy": 0.0},
}


class Watcher:
    def __init__(self, mode, every):
        self.mode, self.every = mode, every
        self.running, self.paused = True, False
        self.looks = 0
        self.frame = self.source = self.server = None
        self.listener = None
        self.lonely_since = time.monotonic()
        self.unseen = None          # (look number, time sent)
        self.last_interval = None
        self.reason = "stopped"
        self.clients = []
        self.kept = []

    # setup

    def open(self):
        """Ask the user for a box. Raises Cancelled or SourceError."""
        self.display = Display(on_lost=self._display_lost)
        self.cairo = Cairo()
        self.source = open_source(self.display)
        still = self.source.still()
        monitor = self.source.monitor
        picked = ui.Picker(self.display, self.cairo, still, monitor).run(cancelled=self.source.closed)
        if not picked:
            raise Cancelled()
        self.box, bounds = picked
        self.width, self.height = self.source.choose(self.box, bounds)
        if min(self.width, self.height) < 1:
            raise SourceError("That box is empty.")
        # One box at a time: a new one replaces the old.
        if runtime.ask(do="stop", reason="replaced by a new box"):
            for _ in range(50):
                if not os.path.exists(runtime.socket_path()):
                    break
                time.sleep(0.05)
        runtime.reset_frames()
        path = runtime.socket_path()
        if os.path.exists(path):
            os.unlink(path)
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.server.bind(path)
        os.chmod(path, 0o600)
        self.server.listen(8)
        self.frame = ui.Frame(self.display, self.cairo, self.box, self.mode)
        self.detector = self._detector()

    def _detector(self):
        return Detector(self.width, self.height, **MODES[self.mode])

    # main loop

    def run(self):
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(sig, lambda *_: self.stop("stopped"))
        next_tick = 0.0
        while self.running:
            now = time.monotonic()
            if now >= next_tick:
                next_tick = now + TICK
                self._tick(now)
            fds = [self.display.fd, self.server] + self.clients + ([self.listener] if self.listener else [])
            ready, _, _ = select.select(fds, [], [], max(0.0, next_tick - time.monotonic()))
            for event in self.display.events():
                action = self.frame.handle(event)
                if action == "stop":
                    self.stop("stopped by the user, on the frame")
                elif action == "toggle":
                    self._pause(not self.paused, "by the user, on the frame")
            for sock in ready:
                if sock is self.server:
                    client, _ = self.server.accept()
                    client.settimeout(2)
                    self.clients.append(client)
                elif sock is self.listener:
                    if not self._alive(sock):
                        self._lose_listener()
                elif sock in self.clients:
                    self.clients.remove(sock)
                    self._serve(sock)

    def _tick(self, now):
        self.frame.keep_on_top(now)
        if self.source.closed():
            return self.stop("your desktop ended the screen share")
        if not self.listener:
            if now - self.lonely_since > LONELY:
                self.stop("Claude stopped listening")
            return
        if self.paused:
            return
        raw = self._grab()
        if raw is None:
            return
        self.detector.feed(now, raw)
        if self.unseen and now - self.unseen[1] < UNSEEN:
            return
        if self.mode == "interval":
            if self.last_interval is None or now - self.last_interval >= self.every:
                self.last_interval = now
                if self.looks and not self.detector.differs():
                    self._say(f"look skipped ({self._clock()}): the box is exactly as it was at look {self.looks}")
                else:
                    self._look(now, raw)
        elif self.detector.ready(now):
            self._look(now, raw)

    def _grab(self):
        raw = self.source.grab()
        hidden = self.frame.covered()
        if raw is None or not hidden:
            return raw
        # Blank our own controls so Claude never comments on them.
        fx, fy = self.width / self.box[2], self.height / self.box[3]
        x, y, w, h = ui.clamp((round(hidden[0] * fx), round(hidden[1] * fy),
                               round(hidden[2] * fx) + 1, round(hidden[3] * fy) + 1),
                              (0, 0, self.width, self.height))
        out = bytearray(raw)
        for row in range(y, y + h):
            start = (row * self.width + x) * 4
            out[start:start + w * 4] = bytes(w * 4)
        return bytes(out)

    # looks

    @staticmethod
    def _clock():
        return time.strftime("%H:%M:%S")

    def _save(self, name, raw, width, height):
        path = os.path.join(runtime.frames(), name)
        with open(path, "wb") as file:
            file.write(png.encode(raw, width, height))
        self.kept.append(path)
        return path

    def _look(self, now, raw, asked=False):
        first = self.detector.last_sent is None
        change = self.detector.take(now)
        self.looks += 1
        path = self._save(f"{self.looks:04d}.png", raw, self.width, self.height)
        what = "first look" if first else describe(change, self.width, self.height)
        text = f"look {self.looks} ({self._clock()}): {what}. Read {path}"
        if change and max(self.width, self.height) > ZOOM_EDGE:
            x, y, w, h = change.box
            if w * h <= self.width * self.height / 4:
                pad = 48
                box = ui.clamp((x - pad, y - pad, w + 2 * pad, h + 2 * pad), (0, 0, self.width, self.height))
                zoom = self._save(f"{self.looks:04d}-close.png", png.crop(raw, self.width, box), box[2], box[3])
                text += f" or, for just the changed part at full detail, {zoom}"
        while len(self.kept) > KEEP_FRAMES:
            old = self.kept.pop(0)
            if os.path.exists(old):
                os.unlink(old)
        self.unseen = None if asked else (self.looks, now)
        self.frame.update(looks=self.looks)
        if not asked:
            self._say(text)
        return text

    # talking to Claude

    def _say(self, text):
        if not self.listener:
            return False
        try:
            self.listener.sendall(f"[{SLUG}] {text}\n".encode())
            return True
        except OSError:
            self._lose_listener()
            return False

    @staticmethod
    def _alive(sock):
        try:
            return bool(sock.recv(64))
        except OSError:
            return False

    def _lose_listener(self):
        if self.listener:
            self.listener.close()
        self.listener = None
        self.lonely_since = time.monotonic()
        self._show()

    def _show(self):
        state = ui.Frame.PAUSED if self.paused else ui.Frame.LIVE if self.listener else ui.Frame.WAITING
        self.frame.update(state=state, mode=self.mode)

    def _pause(self, paused, who):
        if paused != self.paused:
            self.paused = paused
            self._show()
            self._say(f"{'paused' if paused else 'resumed'} {who}")

    def stop(self, reason):
        self.running = False
        self.reason = reason

    def _serve(self, sock):
        try:
            data = b""
            while not data.endswith(b"\n") and len(data) < 4096:
                part = sock.recv(4096)
                if not part:
                    break
                data += part
            request = json.loads(data)
            reply = self._answer(request, sock)
            if reply is not None:
                sock.sendall(json.dumps(reply).encode() + b"\n")
                sock.close()
        except (OSError, ValueError):
            sock.close()

    def _answer(self, request, sock):
        do = request.get("do")
        if do == "events":
            old, self.listener = self.listener, sock
            if old:
                old.close()
            self.unseen = None
            self._show()
            return None
        if do == "seen":
            if self.unseen and request.get("look", 0) >= self.unseen[0]:
                self.unseen = None
            return {"ok": True}
        if do == "stop":
            self.stop(request.get("reason") or "stopped")
            return {"ok": True, "looks": self.looks}
        if do in ("pause", "resume"):
            self._pause(do == "pause", "from the chat")
            return self._status()
        if do == "set":
            mode = request.get("mode") or self.mode
            if mode in MODES:
                self.every = request.get("every") or self.every
                self.last_interval = None
                if mode != self.mode:
                    self.mode = mode
                    for key, value in MODES[mode].items():
                        setattr(self.detector, key, value)
                self._show()
            return self._status()
        if do == "look":
            if self.paused:
                return {"ok": False, "error": "Paused by the user, so there is nothing to see."}
            raw = self._grab()
            if raw is None:
                return {"ok": False, "error": "The screen could not be read just now."}
            now = time.monotonic()
            self.detector.feed(now, raw)
            return {"ok": True, "text": self._look(now, raw, asked=True)}
        return self._status()

    def _status(self):
        return {"ok": True, "state": self.frame.state, "mode": self.mode, "every": self.every,
                "looks": self.looks, "width": self.width, "height": self.height}

    # teardown

    def _display_lost(self):
        """Xlib ends the process after this, so clean up right here."""
        self._cleanup("the display went away")
        os._exit(1)

    def _cleanup(self, reason):
        if self.listener:
            self._say(f"ended: {reason}, after {self.looks} look{'' if self.looks == 1 else 's'}")
        if self.server:
            self.server.close()
            shutil.rmtree(runtime.frames(), ignore_errors=True)
            try:
                os.unlink(runtime.socket_path())
            except OSError:
                pass

    def close(self):
        if self.frame:
            self.frame.close()
        if self.source:
            self.source.close()
        self._cleanup(self.reason)


def serve(mode, every, tell):
    """Run a watcher. tell(dict) reports once: ready, cancelled or error."""
    watcher = Watcher(mode, every)
    told = False
    try:
        watcher.open()
        tell({"ready": True, "width": watcher.width, "height": watcher.height})
        told = True
        watcher.run()
    except Cancelled:
        tell({"cancelled": True})
    except (SourceError, Missing, PermissionError) as error:
        if told:
            watcher.reason = str(error)
        else:
            tell({"error": str(error)})
    except Exception as error:
        watcher.reason = f"internal error: {error}"
        if not told:
            tell({"error": f"Unexpected problem: {error!r}"})
        raise
    finally:
        watcher.close()
