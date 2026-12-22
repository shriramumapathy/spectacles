"""End to end on a private X server. Needs Xvfb, xdotool and cairo."""

import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WATCH = [sys.executable, os.path.join(ROOT, "scripts", "watch.py")]


def pixels(path):
    """Width, height and RGB rows of a PNG written by png.py."""
    with open(path, "rb") as f:
        data = f.read()
    w, h = int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    at = data.index(b"IDAT")
    size = int.from_bytes(data[at - 4:at], "big")
    raw = zlib.decompress(data[at + 4:at + 4 + size])
    return w, h, [raw[y * (w * 3 + 1) + 1:(y + 1) * (w * 3 + 1)] for y in range(h)]


class Harness(unittest.TestCase):
    size = "1280x800"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        read, write = os.pipe()
        self.server = subprocess.Popen(["Xvfb", "-displayfd", str(write), "-screen", "0", self.size + "x24"],
                                       pass_fds=[write], stderr=subprocess.DEVNULL)
        os.close(write)
        self.addCleanup(self.server.wait)
        self.addCleanup(self.server.terminate)
        with os.fdopen(read) as pipe:
            display = ":" + pipe.readline().strip()
        self.env = {k: v for k, v in os.environ.items()
                    if k not in ("WAYLAND_DISPLAY", "XDG_SESSION_TYPE", "CLAUDE_CODE_REMOTE")}
        self.env.update(DISPLAY=display, XDG_RUNTIME_DIR=self.tmp.name, XDG_CACHE_HOME=self.tmp.name + "/cache",
                        XDG_CONFIG_HOME=self.tmp.name + "/config")
        self.addCleanup(self.watch, "stop")
        self.live = os.path.join(self.tmp.name, "spectacles", "live")

    def watch(self, *args):
        return subprocess.run(WATCH + list(args), env=self.env, capture_output=True, text=True, timeout=30).stdout

    def xdo(self, *args):
        subprocess.run(["xdotool"] + [str(a) for a in args], env=self.env, check=True)

    def start(self, *gesture, args=()):
        process = subprocess.Popen(WATCH + ["start", *args], env=self.env, stdout=subprocess.PIPE, text=True)
        time.sleep(1.5)
        for step in gesture:
            self.xdo(*step)
            time.sleep(0.15)
        return process.communicate(timeout=20)[0]

    def drag(self, x1, y1, x2, y2, **kw):
        return self.start(("mousemove", x1, y1), ("mousedown", 1), ("mousemove", (x1 + x2) // 2, y2),
                          ("mousemove", x2, y2), ("mouseup", 1), **kw)

    def listen(self, *flags):
        """The main conversation. With --looks it watches by itself, without a helper."""
        log = open(os.path.join(self.tmp.name, f"events{time.monotonic()}"), "w+")
        process = subprocess.Popen(WATCH + ["events", *flags], env=self.env, stdout=log)
        self.addCleanup(log.close)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)

        def text():
            log.flush()
            with open(log.name) as f:
                return f.read()
        return process, text

    def wait(self, condition, seconds=8):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if condition():
                return True
            time.sleep(0.1)
        return False


@unittest.skipUnless(shutil.which("Xvfb") and shutil.which("xdotool"), "needs Xvfb and xdotool")
class Desktop(Harness):
    def test_box_is_exact_and_excludes_the_frame(self):
        self.assertIn("300x200", self.drag(200, 150, 500, 350))
        self.assertFalse(os.listdir(self.live), "captured before Claude was listening")
        _, text = self.listen("--looks")
        self.assertTrue(self.wait(lambda: "look 1" in text()))
        w, h, rows = pixels(re.search(r"Read (\S+)", text()).group(1))
        self.assertEqual((w, h), (300, 200))
        self.assertEqual(set(b"".join(rows)), {0}, "the tape leaked into the picture")
        self.assertIn("Stopped after 1 look", self.watch("stop"))
        self.assertTrue(self.wait(lambda: "ended: stopped" in text()))
        self.assertFalse(os.path.exists(self.live))

    def test_escape_cancels_and_enter_does_nothing(self):
        out = self.start(("key", "Return"), ("key", "Escape"))
        self.assertIn("CANCELLED", out)
        self.assertIn("Nothing is being watched", self.watch("status"))

    def test_tiny_box_is_not_accepted(self):
        out = self.start(("mousemove", 100, 100), ("mousedown", 1), ("mousemove", 120, 110), ("mouseup", 1),
                         ("key", "Escape"))
        self.assertIn("CANCELLED", out)

    def test_whole_screen_does_not_watch_itself(self):
        self.assertIn(self.size, self.start(("key", "ctrl+a")))
        _, text = self.listen("--looks")
        self.assertTrue(self.wait(lambda: "look 1" in text()))
        _, _, rows = pixels(re.search(r"Read (\S+)", text()).group(1))
        self.assertEqual(set(b"".join(rows)), {0}, "our own controls are in the picture")
        self.watch("pause")
        self.watch("resume")
        self.watch("look")
        time.sleep(7)
        self.assertNotIn("look 2", text())

    def test_buttons_on_the_frame(self):
        self.drag(200, 200, 700, 500)
        _, text = self.listen("--looks")
        self.wait(lambda: "look 1" in text())
        # The tab sits above the box, 444 wide, with Pause then Stop at its right end.
        left = 200 - 6
        self.xdo("mousemove", left + 444 - 89, 200 - 6 - 15, "click", 1)
        self.assertTrue(self.wait(lambda: "paused by the user" in text()))
        self.assertIn("nothing to see", self.watch("look"))
        self.xdo("mousemove", left + 444 - 28, 200 - 6 - 15, "click", 1)
        self.assertTrue(self.wait(lambda: "ended: stopped by the user, on the frame" in text()))

    def test_claude_can_drop_off_and_come_back(self):
        self.drag(200, 200, 700, 500)
        first, text = self.listen("--looks")
        self.wait(lambda: "look 1" in text())
        first.kill()
        self.assertTrue(self.wait(lambda: self.watch("status").startswith("waiting")))
        _, again = self.listen("--looks")
        self.assertTrue(self.wait(lambda: self.watch("status").startswith("live")))
        time.sleep(1)
        self.assertEqual(again(), "", "nothing changed, so there is nothing to say")

    def test_new_box_replaces_the_old_and_cancel_keeps_it(self):
        self.drag(200, 200, 700, 500)
        old, text = self.listen("--looks")
        self.wait(lambda: "look 1" in text())
        self.assertIn("CANCELLED", self.start(("key", "Escape")))
        self.assertTrue(self.watch("status").startswith("live"))
        self.assertIn("READY", self.drag(300, 300, 600, 600))
        self.assertTrue(self.wait(lambda: "replaced by a new box" in text()))
        self.assertIn("300x300", self.watch("status"))

    def test_cleans_up_when_killed_and_when_the_display_dies(self):
        self.drag(200, 200, 700, 500)
        _, text = self.listen("--looks")
        self.wait(lambda: "look 1" in text())
        self.server.send_signal(signal.SIGTERM)
        self.assertTrue(self.wait(lambda: "ended: the display went away" in text()))
        self.assertTrue(self.wait(lambda: not os.path.exists(self.live)))

    def test_interval_mode_reports_even_when_still(self):
        self.drag(200, 200, 700, 500, args=("--mode", "interval", "--every", "5"))
        _, text = self.listen("--looks")
        self.wait(lambda: "look 1" in text())
        path = re.search(r"Read (\S+)", text()).group(1)
        subprocess.run([sys.executable, os.path.join(ROOT, "hooks", "allow.py")], env=self.env, text=True,
                       input='{"tool_name":"Read","tool_input":{"file_path":"%s"}}' % path, stdout=subprocess.DEVNULL)
        self.assertTrue(self.wait(lambda: "look skipped" in text(), 9))


if __name__ == "__main__":
    unittest.main()
