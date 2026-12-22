"""The watcher process: owns the box, takes the frames, talks to Claude."""

import json
import os
import select
import shutil
import signal
import socket
import subprocess
import sys
import time

from . import SLUG, hearing, png, runtime, ui
from .detect import Detector, describe
from .film import Reel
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
    "video": {"settle": 0.0, "gap": 0.0, "busy": 0.0},
}
EVERY = {"interval": 30.0, "video": 15.0}
HEARD_EVERY = 15        # seconds between batches of speech when there is no picture to go with it
LINE = 380              # longest line sent to the chat


class Watcher:
    def __init__(self, mode, every, sound=False):
        self.mode, self.every, self.sound = mode, every, sound
        self.ears = None            # the listening process, only while Claude may hear
        self.ears_buffer = b""
        self.heard = []             # (time, words)
        self.noises = []            # names, in order, once each
        self.last_heard = 0.0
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
        self.frame = ui.Frame(self.display, self.cairo, self.box, self.mode, self.sound)
        self.detector = self._detector()
        self.reel = Reel(self.cairo, self.width, self.height)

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
            if self.ears:
                fds.append(self.ears.stdout)
            ready, _, _ = select.select(fds, [], [], max(0.0, next_tick - time.monotonic()))
            for event in self.display.events():
                action = self.frame.handle(event)
                if action == "stop":
                    self.stop("stopped by the user, on the frame")
                elif action == "toggle":
                    self._pause(not self.paused, "by the user, on the frame")
            for sock in ready:
                if self.ears and sock is self.ears.stdout:
                    self._listen()
                elif sock is self.server:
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
        if self.mode == "video":
            return self._film(now, raw)
        if now - self.last_heard >= HEARD_EVERY:
            self._tell_heard(now)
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

    def _film(self, now, raw):
        """Video: gather stills, then hand over a strip with what was said."""
        self.detector.prev = None
        self.reel.add(time.time(), raw)
        if self.last_interval is None:
            self.last_interval = now
            return self._strip(now, raw)
        if now - self.last_interval < self.every or (self.unseen and now - self.unseen[1] < UNSEEN):
            return
        self.last_interval = now
        if self.reel.moved():
            self._strip(now, raw)
        else:
            self.reel.shots.clear()     # paused, or a still picture
            self._tell_heard(now)

    def _strip(self, now, raw):
        first = self.reel.last is None
        times, pixels, width, height = self.reel.cut(raw)
        self.looks += 1
        path = self._save(f"{self.looks:04d}.png", pixels, width, height)
        self._prune()
        self.unseen = (self.looks, now)
        self.frame.update(looks=self.looks)
        if first:
            what = "first look at the video"
        elif len(times) == 1:
            what = "video, 1 still, the picture barely moved"
        else:
            stamps = ", ".join(self._clock(t)[3:] for t in times)
            what = f"video, {len(times)} stills in reading order, taken at {stamps} (minutes:seconds)"
        self._tell_heard(now)
        self._say(f"look {self.looks} ({self._clock()}): {what}. Read {path}")

    # hearing

    def _tune(self):
        """Run the listening process exactly when Claude may hear."""
        want = bool(self.sound and self.listener and not self.paused and self.running)
        if want and not self.ears:
            self.ears_buffer = b""
            self.ears = subprocess.Popen(
                [hearing.python() or sys.executable, os.path.abspath(sys.argv[0]), "_listen"],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE)
            os.set_blocking(self.ears.stdout.fileno(), False)
        elif not want and self.ears:
            self.ears.kill()
            self.ears.wait()
            self.ears.stdin.close()
            self.ears.stdout.close()
            self.ears = None

    def _listen(self):
        data = self.ears.stdout.read(65536)
        if data is None:
            return
        if not data:
            return self._deaf("the listening process quit")
        self.ears_buffer += data
        *lines, self.ears_buffer = self.ears_buffer.split(b"\n")
        for line in lines:
            try:
                note = json.loads(line)
            except ValueError:
                continue
            kind = note.get("kind")
            if kind == "said":
                self.heard.append((note["at"], note["text"]))
            elif kind == "sounds":
                self.noises += [n for n in note["names"] if n not in self.noises]
            elif kind == "skipped":
                self.heard.append((time.time(), "(some speech was skipped: this computer could not keep up)"))
            elif kind == "failed":
                return self._deaf(note.get("why", "unknown reason"))

    def _deaf(self, why):
        self.sound = False
        self._tune()
        self.frame.set_sound(False)
        self._say(f"hearing stopped: {why} Watching goes on without sound.")

    def _tell_heard(self, now):
        """Send what was said since last time, in lines short enough to arrive whole."""
        self.last_heard = now
        heard, self.heard = self.heard, []
        noises, self.noises = self.noises, []
        line = ""
        for at, words in heard:
            piece = f"{self._clock(at)[3:]} \u201c{words}\u201d"
            if line and len(line) + len(piece) > LINE:
                self._say(f"heard: {line}")
                line = ""
            line += (" " if line else "") + piece
        if line:
            self._say(f"heard: {line}")
        if noises:
            self._say(f"sounds: {', '.join(noises[:6])}")

    def _grab(self):
        raw = self.source.grab()
        hidden = self.frame.covered(exact=self.mode == "video")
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
    def _clock(at=None):
        return time.strftime("%H:%M:%S", time.localtime(at))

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
        self._prune()
        self.unseen = None if asked else (self.looks, now)
        self.frame.update(looks=self.looks)
        if not asked:
            self._say(text)
        return text

    def _prune(self):
        while len(self.kept) > KEEP_FRAMES:
            old = self.kept.pop(0)
            if os.path.exists(old):
                os.unlink(old)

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
        self.frame.set_sound(self.sound)
        self.frame.update(state=state, mode=self.mode)
        if state != ui.Frame.LIVE:
            self.heard, self.noises, self.reel.shots = [], [], []
        self._tune()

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
            if request.get("sound") is not None:
                self.sound = bool(request["sound"])
            if mode in MODES:
                self.every = request.get("every") or (self.every if mode == self.mode else EVERY.get(mode, self.every))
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
                "sound": self.sound, "looks": self.looks, "width": self.width, "height": self.height}

    # teardown

    def _display_lost(self):
        """Xlib ends the process after this, so clean up right here."""
        self._cleanup("the display went away")
        os._exit(1)

    def _cleanup(self, reason):
        self.running = False
        self._tune()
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


def serve(mode, every, sound, tell):
    """Run a watcher. tell(dict) reports once: ready, cancelled or error."""
    watcher = Watcher(mode, every, sound)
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
