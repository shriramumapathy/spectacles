"""The watcher process: owns the box, takes the frames, talks to Claude.

Normally two parties are connected. The main conversation listens for remarks
on one line. A helper agent asks for the next thing worth seeing, over and over,
and hands back a remark when it has one. In direct mode there is no helper, and
the main conversation gets every look itself.
"""

import difflib
import json
import os
import re
import select
import shutil
import signal
import socket
import subprocess
import sys
import textwrap
import time
from collections import deque

from . import SLUG, film, hearing, personas, png, runtime, settings, snap, sync, ui
from .detect import Detector, describe
from .film import Reel
from .record import Record
from .repeats import Memory
from .sources import Cancelled, SourceError, open_source
from .xlib import Cairo, Display, Missing

TICK = 0.4
QUICK_TICK = 0.12   # while something moves fast
SCENES, SCENES_SPAN = 4, 30.0      # whole-box changes in that many seconds, with someone talking, are film too
FILM_TICK = 0.25    # a little faster for film, so that quick cuts are seen
KEEP_FRAMES = 12
LONELY = 300        # seconds without Claude before the watcher gives up
UNSEEN = 60         # direct mode: seconds before sending another frame if the last went unopened
GONE = 90           # seconds a helper may think before it counts as gone
PATIENCE = 1200     # seconds a helper waits before it is told there is nothing new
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
STRIP_EVERY = {"quiet": 20.0, "narrate": 15.0}  # when motion turns another mode into film
# How closely to look at film. pace: times the usual gap. stills: most in a strip, and in one
# with many cuts. rush: least seconds between strips when the cuts come fast.
DETAIL = {
    "low": {"pace": 2.0, "stills": (4, 6), "rush": None},
    "normal": {"pace": 1.0, "stills": (6, 9), "rush": 6.0},
    "high": {"pace": 0.5, "stills": (9, 9), "rush": 3.0},
}
MANY_CUTS = 6
CALM = 20           # seconds without motion before film counts as over
SHUT = 2            # seconds a listener gets to confirm that the sound is shut
FINISH = 45         # most seconds to work out sound that was already heard
LATE = 12           # seconds after which a line is marked as old
TALKATIVE = 45      # seconds after a remark in which a persona without a pace is reminded of it
HOLD = 8.0          # most seconds a strip waits for the words that belong to it
STRIPS = 40         # strips remembered, to say what was on screen when a late line was said
URGENT = 6.0            # seconds per strip just after the user asked for something
URGENT_FOR = 60.0
HEARD_EVERY = 15        # seconds between batches of speech when there is no picture to go with it
LINE = 380              # longest line sent to the chat
REMARK = 700            # longest remark

# Film is motion over a good part of the box, most of the time.
MOTION_SHARE, MOTION_SPAN, MOTION_ON, MOTION_OFF = 0.12, 8.0, 0.6, 0.15


class Watcher:
    def __init__(self, mode, every, sound=False, language="", persona=""):
        self.mode, self.every, self.sound = mode, every, sound      # every is None unless the user asked
        self.settings = settings.load()
        self.persona = persona          # for this watch only, before the setting
        self.record = None              # opened with the first thing worth keeping
        self.title, self.title_since, self.title_next = "", 0.0, ("", 0)
        self.title_checked = 0.0
        self.news = []                  # facts for the helper from the program itself
        self.greeted = False
        self.moved_at = 0.0             # when film last moved
        self.language = language        # for this watch only, before the setting
        self.transcript = None          # where Claude Code keeps count of its tokens
        self.hears = False              # the listener was told to open the sound
        self.ears_loaded = False
        self.shut_by = None             # when a listener told to shut the sound must have done so
        self.finishing = []             # [process, buffer, deadline]: listeners working out what they already heard
        self.hasty = False              # the session is over, so nobody needs the last words
        self.waiting_for_ears = False
        self.running, self.paused = True, False
        self.looks = 0
        self.frame = self.source = self.server = None
        self.reason = "stopped"
        self.clients = []
        self.kept = []
        # who is connected
        self.listener = None            # the main conversation
        self.direct = False             # the main conversation gets the looks itself
        self.helper = None              # a helper waiting for something to see
        self.helper_since = 0.0
        self.helper_left = None         # when the helper last went off to think
        self.helper_due = None          # when to ask the main conversation for a helper
        self.owner = None               # the session that is watching
        self.lonely_since = time.monotonic()
        self.unsaid = []                # remarks made while nobody was listening
        # pictures
        self.unseen = None              # direct mode: (look number, time sent)
        self.last_sent = None
        self.steady = None
        self.rolling = False            # the box holds film
        self.scenes = deque(maxlen=SCENES)      # when the whole box last changed
        self.talked = 0.0               # when someone was last heard speaking
        self.motion = deque()
        self.memory = Memory()
        self.loop_told = False
        self.urgent = 0.0
        # following a window
        self.kind, self.target, self.target_rect = "drag", None, None
        self.away = False
        self.search, self.lost, self.misses, self.checked = None, None, 0, 0.0
        # sound
        self.ears = None                # the listening process, only while Claude may hear
        self.ears_buffer = b""
        self.heard = []                 # (time, words, said before, voice, piece, time of each word)
        self.worked_out = 0.0           # everything said up to here has been passed on
        self.strips = deque(maxlen=STRIPS)      # (look, what was on screen when)
        self.voice_of = {}              # piece: its letter, when that changed later
        self.letters_used = 0
        self.noises = []                # (time, name), once each
        self.last_heard = 0.0
        self.log = deque(maxlen=200)    # (time, words, voice, piece), for answering questions
        self.setup, self.setup_buffer = None, b""
        # words
        self.briefs = []                # messages for the helper
        self.remarks = deque(maxlen=30)
        self.awaiting = False           # a question typed on the frame has no answer yet

    # setup

    def open(self):
        """Ask the user for a box. Raises Cancelled or SourceError."""
        self.display = Display(on_lost=self._display_lost)
        self.cairo = Cairo()
        self.source = open_source(self.display)
        still, video = self._spot_video()
        picker = ui.Picker(self.display, self.cairo, still, self.source.monitor, video)
        picked = picker.run(cancelled=self.source.closed)
        if not picked:
            raise Cancelled()
        self.box, bounds = picked
        self.kind = picker.kind
        self.width, self.height = self.source.choose(self.box, bounds)
        if min(self.width, self.height) < 1:
            raise SourceError("That box is empty.")
        self._pick_target()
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
        self.frame = ui.Frame(self.display, self.cairo, self.box, self.mode, self.sound,
                              managed=self.source.monitor is not None)
        self._fit()

    def _spot_video(self):
        """A still for the picker, and where a video seems to be playing."""
        stills = []
        for number in range(4):
            if number:
                time.sleep(0.22)
            raw, width, height = self.source.still()
            stills.append(raw)
        try:
            whole = any(rect == (0, 0, width, height) for _win, rect in self.display.windows()[:1])
            video = snap.find(stills, width, height, whole)
        except (IndexError, ValueError):
            video = None
        return (stills[-1], width, height), video

    def _fit(self):
        """Fresh change detection for a new size."""
        self.detector = Detector(self.width, self.height, **MODES[self.mode])
        self.reel = Reel(self.cairo, self.width, self.height)
        self.steady = None

    # following the window the box belongs to

    def _pick_target(self):
        if self.source.monitor is not None or self.kind not in ("window", "video"):
            return
        x, y, w, h = self.box
        found = self._on_top(x + w // 2, y + h // 2)
        if found:
            self.target, self.target_rect = found

    def _on_top(self, x, y):
        for win, rect in self.display.windows():
            if rect[0] <= x < rect[0] + rect[2] and rect[1] <= y < rect[1] + rect[3]:
                return win, rect
        return None

    def _follow(self, now):
        """Keep the box on its window. Returns False while there is nothing safe to see."""
        if not self.target:
            return True
        if not self.display.attributes(self.target):
            self.stop("the window was closed")
            return False
        old, rect = self.target_rect, self.display.rect(self.target)
        if rect and rect != old:
            self.target_rect = rect
            if rect[2:] == old[2:]:
                self._move((self.box[0] + rect[0] - old[0], self.box[1] + rect[1] - old[1]) + self.box[2:])
            elif self.kind == "window":
                self._move(rect)
            else:
                self.lost, self.search = now, []        # the player has a new size
        x, y, w, h = self.box
        top = self._on_top(x + w // 2, y + h // 2)
        self._set_away(not top or top[0] != self.target)
        if self.away:
            return False
        if self.kind == "video":
            self._keep_video(now)
        return self.lost is None

    def _keep_video(self, now):
        """Find the player again after it moved inside its window."""
        area = ui.clamp(self.target_rect, (0, 0) + self.display.size())
        if self.search is None:
            if now - self.checked < 3:
                return
            self.checked = now
            raw = self._window_pixels(area)
            box = (self.box[0] - area[0], self.box[1] - area[1]) + self.box[2:]
            whole = box == (0, 0) + area[2:]
            if raw is None or whole or snap.still_there(raw, area[2], area[3], box):
                self.misses = 0
                return
            self.misses += 1
            if self.misses < 2:
                return
            self.search = []
        raw = self._window_pixels(area)
        if raw is None or (self.search and len(raw) != len(self.search[0])):
            self.search = []
            return
        self.search.append(raw)
        if len(self.search) < 4:
            return
        filled = any(area == m for m in self.display.monitors())
        found = snap.find(self.search, area[2], area[3], whole=filled)
        if found:
            self.lost, self.search, self.misses = None, None, 0
            self._move((found[0] + area[0], found[1] + area[1]) + found[2:])
        elif self.lost is None:
            self.search, self.misses, self.checked = None, 0, now + 10      # a dark scene, most likely
        else:
            self.search = []
            if now - self.lost > 8:
                self.lost = now
                self.frame.say("I lost sight of the video. Press play, or run /spectacles:on to choose again.")

    def _window_pixels(self, area):
        """The window without our frame on it, in memory only."""
        raw = self.source.look_at(area)
        ax, ay, w, h = area
        if raw is None or len(raw) != w * h * 4:
            return None
        rects = [(x - ax, y - ay, rw, rh) for x, y, rw, rh in self.frame.shown()]
        return snap.paint_out(raw, w, h, rects, (self.box[0] - ax, self.box[1] - ay) + self.box[2:])

    def _move(self, box):
        box = ui.clamp(box, (0, 0) + self.display.size())
        if box == self.box:
            return
        if min(box[2:]) < ui.MIN_SIDE:
            self._set_away(True)
            return
        resized = box[2:] != self.box[2:]
        self.box = box
        self.width, self.height = self.source.choose(box, None)
        self.frame.place(box)
        self.steady = None
        if resized:
            self._fit()

    def _set_away(self, away):
        if away != self.away:
            self.away = away
            self._show()

    # main loop

    def run(self):
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(sig, lambda *_: self.stop("stopped"))
        next_tick = 0.0
        while self.running:
            now = time.monotonic()
            if now >= next_tick:
                if self.finishing:
                    self._finish()
                if self.shut_by and now > self.shut_by:
                    self._drop_ears()       # it never confirmed, so make sure
                self._tick(now)
                took = time.monotonic() - now
                pace = TICK
                if (self.rolling or self.mode == "video") and took < 0.08:
                    pace = QUICK_TICK if self.reel.quick and took < 0.05 else FILM_TICK
                next_tick = now + pace
            fds = [self.display.fd, self.server] + self.clients
            fds += [f for f in (self.listener, self.helper, self.ears and self.ears.stdout,
                                self.setup and self.setup.stdout) if f]
            fds += [last[0].stdout for last in self.finishing]
            ready, _, _ = select.select(fds, [], [], max(0.0, next_tick - time.monotonic()))
            for event in self.display.events():
                self._act(self.frame.handle(event))
            for sock in ready:
                if self.ears and sock is self.ears.stdout:
                    self._listen()
                elif any(sock is last[0].stdout for last in self.finishing):
                    self._finish()
                elif self.setup and sock is self.setup.stdout:
                    self._progress()
                elif sock is self.server:
                    client, _ = self.server.accept()
                    client.settimeout(2)
                    self.clients.append(client)
                elif sock is self.listener:
                    if not self._alive(sock):
                        self._lose_listener()
                elif sock is self.helper:
                    if not self._alive(sock):
                        self._lose_helper()
                elif sock in self.clients:
                    self.clients.remove(sock)
                    self._serve(sock)

    def _act(self, action):
        if action == "stop":
            self.stop("stopped by the user, on the frame")
        elif action == "toggle":
            self._pause(not self.paused, "by the user, on the frame")
        elif action:
            self._asked(action[1])

    def _tick(self, now):
        self.frame.keep_on_top(now)
        if self.source.closed():
            return self.stop("your desktop ended the screen share")
        if not self.listener:
            if now - self.lonely_since > LONELY:
                self.stop("Claude stopped listening")
            return
        self._mind_helper(now)
        if not self.running or not self._watching():
            return
        if self.helper and self.briefs and self.paused:
            return self._hand(now, [])
        if self.paused:
            return
        if not self._follow(now):
            if self.away and self._free(now) and now - self.last_heard >= HEARD_EVERY:
                self._hand_heard(now)
            return
        got = self._grab()
        if got is None:
            return
        raw, steady = got
        self._read_title(now)
        if self.mode != "video":
            self.detector.feed(now, steady)
            self._notice_motion(now)
        if self.mode == "video" or self.rolling:
            at = time.time()
            self.reel.add(at, raw, steady)
            self.memory.see(at, self.reel.shots[-1][1])
            if self._free(now):
                self._film(now, raw)
        elif self._free(now):
            self._stills(now, raw)

    def _notice_motion(self, now):
        """Film gets strips of stills, whatever the mode."""
        if self.kind == "video":        # the user picked a player, so it is film even when paused
            self.rolling = True
            return
        if self.detector.share >= 0.5:      # a cut, or the next slide of a talk
            self.scenes.append(now)
            if len(self.scenes) == SCENES and now - self.scenes[0] <= SCENES_SPAN and self.talked \
                    and time.time() - self.talked <= SCENES_SPAN:
                self._roll(now)
        self.motion.append((now, self.detector.share >= MOTION_SHARE))
        while self.motion[0][0] < now - MOTION_SPAN:
            self.motion.popleft()
        if now - self.motion[0][0] < MOTION_SPAN * 0.8:
            return
        moving = sum(m for _, m in self.motion) / len(self.motion)
        if not self.rolling and moving >= MOTION_ON:
            self._roll(now)
        elif self.rolling:
            if moving > MOTION_OFF:
                self.moved_at = now
            elif now - self.moved_at >= CALM:       # a quiet scene is still film
                self.rolling = False

    def _roll(self, now):
        self.moved_at = now
        if not self.rolling:
            self.rolling = True
            self.reel.drop()
            self.reel.last = None

    def _free(self, now):
        """Is Claude ready for something new?"""
        if self.direct:
            return not self.unseen or now - self.unseen[1] >= UNSEEN
        return self.helper is not None

    def _period(self, now):
        detail = DETAIL[self.settings["detail"]]
        period = self.every or (EVERY.get(self.mode) or STRIP_EVERY[self.mode]) * detail["pace"]
        if self.reel.cuts >= MANY_CUTS and detail["rush"] and not self.every:
            period = min(period, detail["rush"])
        keen = personas.look(self._persona())
        if keen and not self.every:
            period = min(period, keen)
        return min(period, URGENT) if now < self.urgent else period

    def _read_title(self, now):
        """A new title on the window the user picked usually means another video."""
        if not self.target or self.settings["titles"] != "on" or now - self.title_checked < 0.8:
            return
        self.title_checked = now
        title = self.display.title(self.target)
        seen = self.title_next[1] + 1 if title == self.title_next[0] else 1
        self.title_next = (title, seen)
        if not title or title == self.title or seen < 2:       # it has to stay for a moment
            return
        first, self.title, self.title_since = not self.title, title, time.time()
        if first:
            self.news.append(f"window title: \u201c{title}\u201d")
        elif self.rolling or self.mode == "video":
            self.news.append(f"The window title changed, so this may be another video: \u201c{title}\u201d")
            self.memory.forget()
            self.loop_told = False
            if self.ears:
                self._order("new")
        else:
            return
        self._keep("title", text=title)

    def _persona(self):
        return self.persona or self.settings["persona"]

    def _in_chat(self, important):
        """Whether a remark also goes to the chat, where each one makes Claude read everything again."""
        if self.settings["chat"] != "auto":
            return self.settings["chat"] == "on"
        return important or not (self.rolling or self.mode == "video")

    def _known(self):
        """Up to when a strip may show pictures: as far as the words are known, so the two stay together."""
        if not (self.sound and self.hears and self.ears_loaded) or self.briefs:
            return float("inf")
        return max(self.worked_out, time.time() - HOLD)

    def _keep(self, kind, **data):
        """Add to the timeline."""
        if self.record is None:
            self.record = Record(self.owner, self.settings["record"], self.transcript)
            self.record.add("start", at=min(data.get("at") or time.time(), time.time()) - 0.01, text=f"{self.mode} mode, {'with' if self.sound else 'without'} sound")
        self.record.add(kind, **data)

    def _stills(self, now, raw):
        """Something that mostly holds still: look when it changes."""
        if self.mode == "interval":
            if self.last_sent is None or now - self.last_sent >= (self.every or EVERY["interval"]) or self.briefs:
                if self.looks and not self.detector.differs():
                    self.last_sent = now
                    self._hand(now, [f"look skipped ({self._clock()}): the box is exactly as it was at "
                                     f"look {self.looks}"])
                else:
                    self._look(now, raw)
        elif self.briefs or self.detector.ready(now):
            self._look(now, raw)
        elif self.heard and now - self.last_heard >= HEARD_EVERY:
            self._hand_heard(now)
        elif self.helper and now - self.helper_since > PATIENCE:
            self._hand(now, ["Nothing new so far. Keep going."])

    def _film(self, now, raw):
        """Film: hand over a strip of stills with what was said."""
        first = self.reel.last is None
        if not first and not self.briefs and now - self.last_sent < self._period(now):
            return
        if not first and not self.briefs and not self.reel.moved():
            self.reel.shots.clear()     # paused, or a still picture
            self.last_sent = now
            return self._hand_heard(now)
        end = float("inf") if first else self._known()
        reel = self.reel.until(end)
        if not reel or (end != float("inf") and reel[-1][0] - reel[0][0] < min(3.0, self._period(now) / 2)):
            return                      # the words for these pictures are still being worked out
        few, many = DETAIL[self.settings["detail"]]["stills"]
        begun, ended = reel[0][0], reel[-1][0]
        shots = film.choose(reel, many if self.reel.cuts >= MANY_CUTS else few)
        fresh = any(not h[2] for h in self.heard if h[0] <= end)      # new words need their pictures
        if not self.briefs and not fresh and self.memory.looped(shots):
            self.reel.shots = self.reel.shots[len(reel):]
            self.reel.last = reel[-1][1]
            self.last_sent = now
            lines = self._heard_lines(now, fresh_only=True)
            if lines or not self.loop_told:
                self.loop_told = True
                self._keep("note", text="the video started over, and repeated pictures are left out")
                self._hand(now, lines + ["The video has looped. Repeats are left out until something new comes."])
            return
        self.loop_told = False
        fast = film.burst(reel) if self.settings["detail"] != "low" else []
        spans = film.spans(reel, shots)
        times, pixels, width, height = self.reel.cut(raw, shots, None if end == float("inf") else end)
        self.looks += 1
        self.strips.append((self.looks, spans))
        self.last_sent = now
        if self.mode != "video":
            self.detector.take(now)
        path = self._save(f"{self.looks:04d}.png", pixels, width, height)
        if first:
            what = "first look at the video"
        elif len(times) == 1:
            what = "video, 1 still, the picture barely moved"
        else:
            stamps = ", ".join(self._clock(t)[3:] for t in times)
            what = (f"video from {self._clock(begun)[3:]} to {self._clock(ended)[3:]}, {len(times)} stills in reading "
                    f"order, taken at {stamps} (minutes:seconds)")
        paths = [path]
        self._keep("stills", at=times[0], times=times, look=self.looks, picture=path, spans=spans)
        if fast:
            moments = [shot[0] for shot in fast]
            paths.append(self._burst(self.looks, fast))
            what += (f". The second picture is a burst: {len(moments)} stills of the fastest moment, from "
                     f"{self._clock(moments[0])[3:]} on, {(moments[-1] - moments[0]) / (len(moments) - 1):.1f}s apart")
        self._prune()
        self.frame.update(looks=self.looks)
        self._hand(now, self._heard_lines(now, until=end) + [f"look {self.looks} ({self._clock()}): {what}"], paths)

    def _burst(self, look, fast):
        """Save the fastest moment as a picture of its own."""
        moments, pixels, width, height = self.reel.burst(fast)
        path = self._save(f"{look:04d}-burst.png", pixels, width, height)
        self._keep("stills", at=moments[0], times=moments, look=look, picture=path, burst=True)
        return path

    # looks

    def _grab(self):
        """The box as (picture, steady). Our own windows are black in the picture, so
        Claude never comments on them. In steady, which is only used to notice change,
        they show what was there before, so they never look like news."""
        raw = self.source.grab()
        if raw is None or len(raw) != self.width * self.height * 4:
            return None
        hidden = self.frame.covered()
        if not hidden:
            self.steady = raw
            return raw, raw
        fx, fy = self.width / self.box[2], self.height / self.box[3]
        out, steady = bytearray(raw), bytearray(raw)
        old = self.steady
        for part in hidden:
            x, y, w, h = ui.clamp((round(part[0] * fx), round(part[1] * fy),
                                   round(part[2] * fx) + 1, round(part[3] * fy) + 1),
                                  (0, 0, self.width, self.height))
            for row in range(y, y + h):
                a = (row * self.width + x) * 4
                b = a + w * 4
                out[a:b] = bytes(w * 4)
                steady[a:b] = old[a:b] if old else bytes(w * 4)
        self.steady = bytes(steady)
        return bytes(out), self.steady

    @staticmethod
    def _clock(at=None):
        return time.strftime("%H:%M:%S", time.localtime(at))

    def _save(self, name, raw, width, height):
        path = os.path.join(runtime.frames(), name)
        with open(path, "wb") as file:
            file.write(png.encode(raw, width, height))
        if path not in self.kept:
            self.kept.append(path)
        return path

    def _prune(self):
        while len(self.kept) > KEEP_FRAMES:
            old = self.kept.pop(0)
            if os.path.exists(old):
                os.unlink(old)

    def _look(self, now, raw):
        first = self.detector.last_sent is None
        change = self.detector.take(now)
        self.looks += 1
        self.last_sent = now
        paths = [self._save(f"{self.looks:04d}.png", raw, self.width, self.height)]
        what = "first look" if first else describe(change, self.width, self.height)
        if change and max(self.width, self.height) > ZOOM_EDGE:
            x, y, w, h = change.box
            if w * h <= self.width * self.height / 4:
                pad = 48
                box = ui.clamp((x - pad, y - pad, w + 2 * pad, h + 2 * pad), (0, 0, self.width, self.height))
                paths.append(self._save(f"{self.looks:04d}-close.png", png.crop(raw, self.width, box),
                                        box[2], box[3]))
        self._keep("stills", times=[time.time()], look=self.looks, picture=paths[0])
        self._prune()
        self.frame.update(looks=self.looks)
        self._hand(now, self._heard_lines(now) + [f"look {self.looks} ({self._clock()}): {what}"], paths)

    def _snapshot(self):
        """A picture of this moment for answering the user. It does not count as a look."""
        if self.paused or self.away or self.lost or not self._watching():
            return None
        got = self._grab()
        return got and self._save(f"{self.looks:04d}-now.png", got[0], self.width, self.height)

    # handing things to whoever is watching

    def _hand(self, now, lines, pictures=()):
        briefs, self.briefs = self.briefs, []
        news, self.news = self.news, []
        about = []
        if not self.greeted:
            self.greeted = True
            about = textwrap.wrap(personas.brief(self._persona(), self.settings["custom"]), LINE if self.direct else 9999)
            if not self.direct:
                news.insert(0, f"Sound is {'on' if self.sound else 'off'}.")
        if self.remarks and not self.direct and (self.rolling or self.mode == "video"):
            since, pace = time.time() - self.remarks[-1][0], personas.pace(self._persona())
            if since < (pace or TALKATIVE):
                news.append(f"You last spoke {since:.0f}s ago." + (
                    f" At your pace, the next remark comes after {self._clock(self.remarks[-1][0] + pace)[3:]}, unless "
                    "it can't wait." if pace else ""))
        lines = (about + [f"from the user: {b}" for b in briefs] + [f"note: {n}" for n in news] + list(lines))
        if self.direct:
            if pictures:
                self.unseen = (self.looks, now)
                lines[-1] += f". Read {pictures[0]}"
                if len(pictures) > 1 and "-burst" in pictures[1]:
                    lines[-1] += f" and {pictures[1]}"
                elif len(pictures) > 1:
                    lines[-1] += f" or, for just the changed part at full detail, {pictures[1]}"
            for line in lines:
                self._say(line)
            return
        helper, self.helper, self.helper_left = self.helper, None, now
        try:
            helper.sendall(json.dumps({"ok": True, "lines": lines, "pictures": list(pictures)}).encode() + b"\n")
        except OSError:
            pass
        helper.close()

    def _hand_heard(self, now):
        lines = self._heard_lines(now, fresh_only=True)
        if lines or self.briefs or (self.news and self.helper):
            self._hand(now, lines)

    def _heard_lines(self, now, fresh_only=False, until=float("inf")):
        """What was said since last time, in lines short enough to arrive whole."""
        self.last_heard = now
        heard, self.heard = ([h for h in self.heard if h[0] <= until], [h for h in self.heard if h[0] > until])
        look = self.strips[-1][0] if self.strips else None
        noises, self.noises = self.noises, []
        lines, line = [], ""
        for at, words, before, voice, piece_id, moments in heard:
            if before and fresh_only:
                continue
            words = sync.place(words, moments, self.strips, look)
            piece = self._quote(at, words, self.voice_of.get(piece_id, voice))
            late = time.time() - at
            if late > LATE:
                piece += f" (said {late:.0f}s ago)"
            if line and len(line) + len(piece) > LINE:
                lines.append(f"heard: {line}")
                line = ""
            line += (" " if line else "") + piece
        if line:
            lines.append(f"heard: {line}")
        if noises and (lines or not fresh_only):
            lines.append(f"sounds: {', '.join(f'{name} from {self._clock(at)[3:]}' for at, name in noises[:6])}")
        return lines

    def _quote(self, at, words, voice):
        return f"{self._clock(at)[3:]} {'voice ' + voice + ' ' if voice else ''}\u201c{words}\u201d"

    # who is connected

    def _watching(self):
        """Is someone there to look at the pictures?"""
        return bool(self.listener and (self.direct or self.helper or self.helper_left is not None))

    def _mind_helper(self, now):
        if self.direct or self.helper:
            return
        if self.helper_left is not None and now - self.helper_left > GONE:
            self._lose_helper()
        elif self.helper_due and now > self.helper_due:
            self.helper_due = now + 300
            self._say("helper missing: nobody is watching. Start the watcher agent again")

    def _lose_helper(self):
        if self.helper:
            self.helper.close()
        self.helper = self.helper_left = None
        self.greeted = False
        self.helper_due = time.monotonic() + 3
        self._show()

    def _lose_listener(self):
        if self.listener:
            self.listener.close()
        self.listener = None
        self.lonely_since = time.monotonic()
        self._show()

    def _say(self, text):
        """One line to the main conversation."""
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

    def _remark(self, text, important=False):
        """The helper has something to say."""
        text = " ".join(text.split())[:REMARK]
        if not text:
            return
        self.remarks.append((time.time(), text))
        self._keep("remark", text=text)
        self.frame.say(text)
        line = f"remark ({self._clock()}): {text}"
        if self._in_chat(important) and not self._say(line):
            self.unsaid = (self.unsaid + [line])[-5:]

    def _asked(self, question):
        """The user typed on the frame."""
        self._keep("asked", text=question)
        lines = [f"asked on the frame: \u201c{question}\u201d"] + self._context()
        if self.listener and all(self._say(line) for line in lines):
            self.awaiting = True
            self.frame.say("Asking Claude…", 60)
        else:
            self.frame.say("Claude isn't listening right now. Ask in the chat.")

    def _reply(self, text):
        """Claude finished a turn. If the user asked on the frame, show the answer there."""
        text = re.sub(r"[*_`#>]+", "", " ".join(text.split()))
        relayed = any(difflib.SequenceMatcher(None, text[:200], r[:200]).ratio() > 0.6
                      for _, r in list(self.remarks)[-3:])
        if self.awaiting and text and not relayed:
            self.awaiting = False
            self.frame.say(text)

    def _context(self):
        """What someone answering the user right now should know."""
        if self.paused:
            return ["Watching is paused, so there is no fresh picture."]
        lines = []
        path = self._snapshot()
        if path:
            lines.append(f"The box right now: {path}")
        if self.title:
            lines.append(f"Window title since {self._clock(self.title_since)}: \u201c{self.title}\u201d")
        since = time.time() - 90
        said, size = [], 0
        for at, words, voice, piece_id in reversed(self.log):
            size += len(words) + 10
            if at < since or size > 1800:
                break
            said.append(self._quote(at, words, self.voice_of.get(piece_id, voice)))
        if said:
            lines.append("Heard in the last minute or so: " + " ".join(reversed(said)))
        elif not self.sound:
            lines.append("Sound is off, so nothing was heard.")
        lately = [f"{self._clock(at)[3:]} \u201c{text}\u201d" for at, text in list(self.remarks)[-3:]
                  if time.time() - at < 180]
        if lately and not self._in_chat(False):
            lines.append("Your helper's latest remarks, shown beside the box only: " + " ".join(lately))
        if self.record and self.record.on:
            lines.append("For anything earlier, or in detail, the record command prints the whole timeline.")
        # They may be replaying something on purpose, so nothing counts as a repeat any more.
        self.memory.forget()
        self.loop_told = False
        return lines

    def _show(self):
        state = (ui.Frame.PAUSED if self.paused else ui.Frame.WAITING if not self._watching()
                 else ui.Frame.AWAY if self.away else ui.Frame.LIVE)
        self.frame.set_sound(self.sound)
        self.frame.update(state=state, mode=self.mode)
        if state in (ui.Frame.PAUSED, ui.Frame.WAITING):
            self.heard, self.noises, self.reel.shots, self.worked_out = [], [], [], 0.0
        self._tune()

    def _pause(self, paused, who):
        if paused != self.paused:
            self.paused = paused
            self._show()
            if self.direct:
                self._say(f"{'paused' if paused else 'resumed'} {who}")

    def stop(self, reason):
        self.running = False
        self.reason = reason

    # hearing

    def _child(self, command):
        process = subprocess.Popen([hearing.python() or sys.executable, os.path.abspath(sys.argv[0])] + command,
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        os.set_blocking(process.stdout.fileno(), False)
        return process

    @staticmethod
    def _end(process):
        process.kill()
        process.wait()
        process.stdin.close()
        process.stdout.close()

    def _tune(self):
        """Keep a listener loaded while sound is on. It opens the sound exactly when Claude may hear."""
        need = bool(self.sound and self.running)
        hear = bool(need and self._watching() and not self.paused)
        if need and not self.ears:
            self.ears_buffer = b""
            self.ears = self._child(["_listen", str(self.letters_used), self.language or "-"])
            self.hears = self.ears_loaded = False
            self.shut_by = None
        if not need and self.ears:
            self._let_finish()
        elif self.ears and hear != self.hears:
            self.hears = hear
            self.shut_by = None if hear else time.monotonic() + SHUT
            self._order("listen" if hear else "hold")

    def _order(self, words):
        try:
            self.ears.stdin.write(words.encode() + b"\n")
            self.ears.stdin.flush()
        except OSError:
            pass                    # it is gone, which shows when it is read

    def _drop_ears(self):
        ears, self.ears, self.shut_by = self.ears, None, None
        if ears:
            self._end(ears)
        self._tune()

    def _let_finish(self):
        """Stop listening at once, but let the listener work out what it already heard."""
        ears, self.ears, self.shut_by = self.ears, None, None
        try:
            if not self.hears or self.hasty:
                raise OSError
            ears.stdin.write(b"done\n")
            ears.stdin.flush()
            self.finishing.append([ears, self.ears_buffer, time.monotonic() + FINISH])
        except OSError:
            self._end(ears)

    def _finish(self):
        """Read what the finishing listeners have to say."""
        for last in list(self.finishing):
            notes, last[1] = self._notes(last[0], last[1])
            for note in notes or []:
                self._note(note)
            if notes is None or any(n.get("kind") in ("finished", "failed") for n in notes) \
                    or time.monotonic() > last[2]:
                self.finishing.remove(last)
                self._end(last[0])

    @staticmethod
    def _notes(process, buffer):
        """JSON lines from one of our own processes: (notes, rest) or (None, _) at the end."""
        data = process.stdout.read(65536)
        if data is None:
            return [], buffer
        if not data:
            return None, b""
        *lines, rest = (buffer + data).split(b"\n")
        notes = []
        for line in lines:
            try:
                notes.append(json.loads(line))
            except ValueError:
                pass
        return notes, rest

    def _listen(self):
        notes, self.ears_buffer = self._notes(self.ears, self.ears_buffer)
        if notes is None:
            return self._deaf("the listening process quit.")
        for note in notes:
            if note.get("kind") == "failed":
                return self._deaf(note.get("why", "unknown reason."))
            self._note(note)

    def _note(self, note):
        """Something a listener reports."""
        kind = note.get("kind")
        if kind == "said":
            at, text, voice = note["at"], note["text"], note.get("voice", "")
            piece = note.get("id")
            self._count_letters(voice)
            self.log.append((at, text, voice, piece))
            self.talked = time.time()
            moments = sync.times(at, text, note.get("times"), note.get("to"))
            self._keep("heard", at=at, text=text, voice=voice, times=[round(m - at, 2) for m in moments],
                       **({"id": piece} if piece else {}))
            self.heard.append((at, text, self.memory.heard_before(at, text), voice, piece, moments))
        elif kind == "upto":
            self.worked_out = max(self.worked_out, note["at"])
        elif kind == "voices":
            self._new_letters(note["ids"])
        elif kind == "deaf":
            if not self.hears:
                self.shut_by = None
        elif kind in ("loaded", "listening"):
            self.ears_loaded = self.ears_loaded or kind == "loaded"
            if self.waiting_for_ears and self.hears and self.ears_loaded:
                self.waiting_for_ears = False
                self.news.append("Sound is on now, so you also get what is said.")
        elif kind == "sounds":
            self._keep("sounds", at=note["at"], text=", ".join(note["names"]))
            known = [name for _at, name in self.noises]
            self.noises += [(note["at"], n) for n in note["names"] if n not in known]
        elif kind == "skipped":
            words = "(some speech was skipped: this computer could not keep up)"
            self._keep("heard", text=words)
            self.heard.append((time.time(), words, False, "", None, []))

    def _count_letters(self, voice):
        number = 0
        for char in voice.rstrip("?"):
            number = number * 26 + ord(char) - 64
        self.letters_used = max(self.letters_used, number)

    def _new_letters(self, changed):
        """More speech showed that some earlier lines were another voice."""
        waiting = {h[4] for h in self.heard}
        told = [f"{self._clock(at)[3:]} is {'voice ' + changed[piece] if changed[piece] else 'an unknown voice'}"
                for at, _words, voice, piece in self.log
                if piece in changed and piece not in waiting
                and self.voice_of.get(piece, voice).rstrip("?") != changed[piece].rstrip("?")]
        for voice in changed.values():
            self._count_letters(voice)
        self.voice_of.update(changed)
        self._keep("voices", ids=changed)
        if told:
            self.news.append("Voice letters corrected, now that more was heard: " + ", ".join(told[-8:]) + ".")

    def _deaf(self, why):
        self.sound = False
        self._tune()
        self.frame.set_sound(False)
        self.news.append("Sound is off now.")
        self._say(f"hearing stopped: {why} Watching goes on without sound.")

    def _install(self, language):
        """Fetch the speech engine while watching goes on."""
        if not self.setup:
            self.setup, self.setup_buffer = self._child(["_fetch", language]), b""
            self.frame.set_note("Getting sound")

    def _progress(self):
        notes, self.setup_buffer = self._notes(self.setup, self.setup_buffer)
        if notes is None:
            notes = [{"kind": "failed", "why": "The download quit."}]
        for note in notes:
            if note.get("kind") == "progress":
                self.frame.set_note(f"Sound {note['percent']}%")
                continue
            self._end(self.setup)
            self.setup = None
            self.frame.set_note("")
            if note.get("kind") == "done":
                self.sound = self.waiting_for_ears = True
                if self.ears:               # start again, with what was just added
                    self._let_finish()
                    self._tune()
                self._show()
                self._say("hearing ready: sound is set up and on")
            else:
                self._say(f"hearing setup failed: {note.get('why')} Watching goes on without sound.")
            return

    # requests

    def _serve(self, sock):
        try:
            data = b""
            while not data.endswith(b"\n") and len(data) < 65536:
                part = sock.recv(65536)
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
        do, now = request.get("do"), time.monotonic()
        if do == "events":
            old, self.listener = self.listener, sock
            if old:
                old.close()
            self.direct = bool(request.get("looks"))
            self.unseen = None
            if not self.direct and not self._watching():
                self.helper_due = now + 120
            unsaid, self.unsaid = self.unsaid, []
            for line in unsaid:
                self._say(line)
            self._show()
            return None
        if do == "next":
            if self.helper:
                self.helper.close()
            self.helper, self.helper_since, self.helper_left, self.helper_due = sock, now, now, None
            if request.get("first"):
                self.greeted = False        # a new helper, which has not been told anything yet
            self._remark(request.get("remark") or "", bool(request.get("important")))
            self._show()
            return None
        if do == "settings":
            return self._new_settings()
        if do == "owner":
            if self.owner != request.get("session"):
                self.record = None
            self.owner = request.get("session")
            self.transcript = request.get("transcript") or self.transcript
            return {"ok": True}
        if do == "seen":
            if self.unseen and request.get("look", 0) >= self.unseen[0]:
                self.unseen = None
            return {"ok": True}
        if do == "context":
            if not self.owner or request.get("session") != self.owner or not self.listener:
                return {"ok": False}
            return {"ok": True, "lines": self._context()}
        if do == "reply":
            if self.owner and request.get("session") == self.owner:
                self._reply(request.get("text") or "")
            return {"ok": True}
        if do == "brief":
            if self.direct:
                return {"ok": False, "error": "There is no helper. You are watching yourself."}
            self.briefs.append(" ".join((request.get("text") or "").split())[:1500])
            self.urgent = now + URGENT_FOR
            self.memory.forget()
            return {"ok": True, "done": "Passed on to the watcher."}
        if do == "forget":
            self.record = None
            return {"ok": True}
        if do == "bye":         # the Claude session ended
            if request.get("session") and request["session"] == self.owner:
                self.hasty = True
                self.stop("the Claude session ended")
            return {"ok": True}
        if do == "stop":
            self.stop(request.get("reason") or "stopped")
            return {"ok": True, "looks": self.looks}
        if do in ("pause", "resume"):
            self._pause(do == "pause", "from the chat")
            return self._status()
        if do == "install":
            self._install(request["language"])
            return {"ok": True, "done": "Downloading in the background. Watching goes on, and sound turns on by "
                                        "itself when it is ready."}
        if do == "set":
            return self._set(request)
        if do == "look":
            path = self._snapshot()
            if not path:
                return {"ok": False, "error": "There is nothing to see right now. Watching is paused, hidden "
                                              "or not connected."}
            return {"ok": True, "text": f"The box right now: {path}"}
        return self._status()

    def _set(self, request):
        mode = request.get("mode") or self.mode
        if request.get("sound") is not None and bool(request["sound"]) != self.sound:
            self.sound = self.waiting_for_ears = bool(request["sound"])
            if not self.sound:
                self.news.append("Sound is off now.")
        if request.get("language") and request["language"] != self.language:
            self.language = request["language"]
            if self.ears:
                self._order(f"change {self.language}")
        if request.get("persona") and request["persona"] != self._persona():
            self.persona = request["persona"]
            self._new_persona()
        if mode in MODES:
            self.every = request.get("every") or (self.every if mode == self.mode else None)
            self.last_sent = None if mode == "interval" else self.last_sent
            if mode != self.mode:
                self.mode = mode
                self.rolling = False
                self.motion.clear()
                self.reel.last = None
                self.detector.prev = None
                for key, value in MODES[mode].items():
                    setattr(self.detector, key, value)
                if not self.direct:
                    self.briefs.append(f"Switch to {mode} mode.")
            self._show()
        return self._status()

    def _new_persona(self):
        self.greeted = False            # the next look brings the new instructions
        self.news.append("The user changed your persona. Start with it now.")

    def _new_settings(self):
        old, self.settings = self.settings, settings.load()
        if any(old[k] != self.settings[k] for k in ("persona", "custom")):
            self.persona = ""
            self._new_persona()
        if old["record"] != self.settings["record"]:
            self.record = None
        if any(old[k] != self.settings[k] for k in ("speech", "language")):
            self.language = ""              # the latest wish counts
        if old["voices"] != self.settings["voices"] and self.ears:
            self._let_finish()              # that takes another model
            self._tune()
        elif any(old[k] != self.settings[k] for k in ("mixups", "speech", "language")) and self.ears:
            self._order("change -")
        return {"ok": True}

    def _status(self):
        return {"ok": True, "state": self.frame.state, "mode": self.mode, "persona": self._persona(), "every": self.every or EVERY.get(self.mode, 0) * (
                    DETAIL[self.settings["detail"]]["pace"] if self.mode == "video" else 1),
                "sound": self.sound, "loading": bool(self.ears and not self.ears_loaded), "looks": self.looks, "width": self.width, "height": self.height}

    # teardown

    def _display_lost(self):
        """Xlib ends the process after this, so clean up right here."""
        self._cleanup("the display went away")
        os._exit(1)

    def _keep_the_rest(self):
        """What came after the last strip goes on record, though Claude never got it live."""
        if self.paused or not self.reel or not self.record.on or not self.reel.moved():
            return
        try:
            shots = film.choose(self.reel.shots, DETAIL[self.settings["detail"]]["stills"][1])
            spans = film.spans(self.reel.shots, shots)
            fast = film.burst(self.reel.shots) if self.settings["detail"] != "low" else []
            times, pixels, width, height = self.reel.cut(self.steady, shots)
            path = self._save("last.png", pixels, width, height)
            self.record.add("stills", at=times[0], times=times, look=self.looks + 1, picture=path, spans=spans)
            if fast:
                self._burst(self.looks + 1, fast)
        except (OSError, TypeError):
            pass

    def _cleanup(self, reason):
        self.running = False
        self._tune()
        if self.record:
            self._keep_the_rest()
            if self.finishing:
                self.record.finishing(True)
        if self.setup:
            self.setup.terminate()
            try:
                self.setup.wait(3)
            except subprocess.TimeoutExpired:
                pass
            self._end(self.setup)
            self.setup = None
            reason += " (the sound download was cut short, so it starts over next time)"
        if self.listener:
            self._say(f"ended: {reason}, after {self.looks} look{'' if self.looks == 1 else 's'}"
                      + (". Token breakdown wanted" if self.record and self.record.on and self.settings["usage"] == "on"
                         else ""))
        if self.server:
            self.server.close()
            shutil.rmtree(runtime.frames(), ignore_errors=True)
            try:
                os.unlink(runtime.socket_path())
            except OSError:
                pass
        # Nothing is captured any more. What was heard just before the end still counts.
        while self.finishing:
            select.select([last[0].stdout for last in self.finishing], [], [], 1.0)
            self._finish()
        if self.record:
            self.record.add("stop", text=reason)
            self.record.finishing(False)
        if self.helper:
            try:
                self.helper.sendall(json.dumps({"ok": True, "ended": reason,
                                                "lines": self._heard_lines(0.0)}).encode() + b"\n")
            except OSError:
                pass
            self.helper.close()
            self.helper = None

    def close(self):
        if self.frame:
            self.frame.close()
        if self.source:
            self.source.close()
        self._cleanup(self.reason)


def serve(mode, every, sound, language, persona, tell):
    """Run a watcher. tell(dict) reports once: ready, cancelled or error."""
    watcher = Watcher(mode, every, sound, language, persona)
    told = False
    try:
        watcher._tune()        # load the speech models while the user picks a box
        watcher.open()
        tell({"ready": True, "width": watcher.width, "height": watcher.height,
              "every": watcher._status()["every"],
              "follows": f" The box follows the {watcher.kind}." if watcher.target else ""})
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
