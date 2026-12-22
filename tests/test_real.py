"""A real watch on Windows or macOS: real mouse and keyboard input, real captures.
It moves the pointer, so don't touch the computer meanwhile. Linux has test_x11.py."""

import ctypes
import os
import re
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.dont_write_bytecode = True

from watcher import desk, ui  # noqa: E402

WATCH = os.path.join(ROOT, "scripts", "watch.py")
KEYS = {"h": (0x48, 4), "i": (0x49, 34), "\n": (0x0D, 36)}        # Windows, macOS


class Hands:
    """Moves the pointer and presses keys, as the user would."""

    def __init__(self):
        if sys.platform == "win32":
            self.user = ctypes.WinDLL("user32")
            return
        from watcher.objc import P, Point, bind, framework
        self.Point, self.cg, self.cf = Point, framework("CoreGraphics"), framework("CoreFoundation")
        bind(self.cg, {"CGEventCreateMouseEvent": (P, [P, ctypes.c_uint32, Point, ctypes.c_uint32]),
                       "CGEventCreateKeyboardEvent": (P, [P, ctypes.c_uint16, ctypes.c_bool]),
                       "CGEventPost": (None, [ctypes.c_uint32, P])})
        bind(self.cf, {"CFRelease": (None, [P])})
        self.down = False

    def post(self, event):
        self.cg.CGEventPost(0, event)
        self.cf.CFRelease(event)

    def move(self, x, y):
        self.where = x, y
        if sys.platform == "win32":
            self.user.SetCursorPos(x, y)
        else:
            self.post(self.cg.CGEventCreateMouseEvent(None, 6 if self.down else 5, self.Point(x, y), 0))
        time.sleep(0.15)

    def button(self, down):
        if sys.platform == "win32":
            self.user.mouse_event(2 if down else 4, 0, 0, 0, 0)
        else:
            self.down = down
            self.post(self.cg.CGEventCreateMouseEvent(None, 1 if down else 2, self.Point(*self.where), 0))
        time.sleep(0.15)

    def key(self, character):
        for down in (True, False):
            if sys.platform == "win32":
                self.user.keybd_event(KEYS[character][0], 0, 0 if down else 2, 0)
            else:
                self.post(self.cg.CGEventCreateKeyboardEvent(None, KEYS[character][1], down))
            time.sleep(0.03)


def png_size(path):
    with open(path, "rb") as file:
        head = file.read()
    assert head[:8] == b"\x89PNG\r\n\x1a\n"
    data, at = b"", 8
    while at < len(head):
        size, kind = struct.unpack(">I4s", head[at:at + 8])
        data += head[at + 8:at + 8 + size] if kind == b"IDAT" else b""
        at += 12 + size
    assert zlib.decompress(data)
    return struct.unpack(">II", head[16:24])


@unittest.skipUnless(sys.platform in ("win32", "darwin"), "Windows and macOS only")
class Real(unittest.TestCase):
    def setUp(self):
        if sys.platform == "darwin":
            from watcher import mac_capture
            if not mac_capture.graphics.CGPreflightScreenCaptureAccess():
                self.skipTest("this process may not record the screen")
        self.hands = Hands()

    def turn(self, dp, frame, seconds):
        out, end = [], time.monotonic() + seconds
        while time.monotonic() < end:
            out += [r for r in (frame.handle(e) for e in dp.events()) if r]
            dp.wait(0.03)
        return out

    def frame(self):
        module = desk.system()
        dp, canvas = module.Display(), module.Canvas()
        if sys.platform == "darwin":
            source = module.MacSource(dp)
            self.addCleanup(source.close)
            grab = source.look_at
        else:
            grab = dp.grab_pixels
        frame = ui.Frame(dp, canvas, (150, 200, 400, 200), "quiet")
        self.addCleanup(frame.close)
        frame.update(state="live", looks=1)
        self.turn(dp, frame, 1.0)
        return dp, frame, grab

    def test_frame_stays_out_of_pictures(self):
        dp, frame, grab = self.frame()
        self.assertTrue(dp.unseen)
        x, y, w, h = frame.tab_rect
        picture = grab((x, y, w, h))
        lime = sum(picture[i + 1] > 225 and picture[i + 2] > 180 and picture[i] < 90 for i in range(0, len(picture), 4))
        self.assertLess(lime, 20, "our own tab is in the picture")

    def test_question_typed_on_the_frame(self):
        dp, frame, _grab = self.frame()
        x, y, _w, h = frame.tab_rect
        left, right, _ = next(b for b in frame.buttons if b[2] == "ask")
        self.hands.move(int(x + (left + right) / 2) - 3, y + h // 2)
        self.turn(dp, frame, 0.3)
        self.hands.move(int(x + (left + right) / 2), y + h // 2)
        self.hands.button(True)
        self.hands.button(False)
        self.turn(dp, frame, 0.6)
        self.assertTrue(frame.ask.rect, "the click on Ask did not arrive")
        for character in "hi\n":
            self.hands.key(character)
        self.assertIn(("ask", "hi"), self.turn(dp, frame, 1.0))

    def test_whole_watch(self):
        with tempfile.TemporaryDirectory() as folder:
            env = dict(os.environ, LOCALAPPDATA=folder, XDG_RUNTIME_DIR=folder, XDG_CACHE_HOME=folder,
                       XDG_CONFIG_HOME=folder)

            def run(*words):
                return subprocess.run([sys.executable, WATCH, *words], env=env, stdout=subprocess.PIPE,
                                      stderr=subprocess.STDOUT, timeout=60).stdout.decode()
            start = subprocess.Popen([sys.executable, WATCH, "start", "--mode", "narrate"], env=env,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            self.addCleanup(start.stdout.close)
            try:
                time.sleep(6)
                self.hands.move(150, 200)
                self.hands.button(True)
                for x, y in ((200, 240), (350, 350), (550, 500)):
                    self.hands.move(x, y)
                self.hands.button(False)
                said = start.communicate(timeout=40)[0].decode()
                self.assertIn("READY", said)
                size = re.search(r"(\d+)x(\d+) box", said)
                self.assertTrue(size, said)
                events = subprocess.Popen([sys.executable, WATCH, "events", "--looks"], env=env,
                                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                time.sleep(4)
                self.assertIn("paused", run("pause") + run("status"))
                run("resume")
                look = run("look")
                picture = re.search(r"(\S.*\.png)", look.split(": ", 1)[-1])
                self.assertTrue(picture, look)
                self.assertGreater(min(png_size(picture.group(1))), 100)
                self.assertIn("Stopped", run("stop"))
                heard = events.communicate(timeout=20)[0].decode()
                self.assertIn("look 1", heard)
                self.assertFalse(os.path.exists(picture.group(1)))
            finally:
                run("stop")
                if start.poll() is None:
                    start.kill()
                    start.wait()

    def test_sound(self):
        from watcher.ears import computer_sound
        from watcher.hearing import HearingError
        try:
            sound = computer_sound()
        except HearingError as error:
            self.skipTest(str(error))
        began = time.monotonic()
        self.assertEqual({len(sound.read()) for _ in range(10)}, {1600})
        sound.close()
        self.assertTrue(0.7 < time.monotonic() - began < 2)


if __name__ == "__main__":
    unittest.main()
