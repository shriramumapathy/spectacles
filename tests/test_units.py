import io
import json
import os
import struct
import sys
import tempfile
import unittest
import zlib
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "scripts"), os.path.join(ROOT, "hooks")]

import allow  # noqa: E402
from watcher import cli, png, runtime  # noqa: E402
from watcher.detect import Change, Detector, describe  # noqa: E402

W, H = 640, 480


def canvas(*marks, w=W, h=H):
    """A grey picture with (x, y, w, h, shade) rectangles."""
    raw = bytearray(b"\x80" * (w * h * 4))
    for x, y, mw, mh, shade in marks:
        for row in range(y, y + mh):
            raw[(row * w + x) * 4:(row * w + x + mw) * 4] = bytes([shade]) * (mw * 4)
    return bytes(raw)


def play(detector, picture, start, end, step=0.4):
    """Feed picture(t) frames; return the times a look was taken."""
    looks, t = [], start
    while t < end:
        detector.feed(t, picture(t))
        if detector.ready(t):
            detector.take(t)
            looks.append(round(t, 1))
        t += step
    return looks


class Detection(unittest.TestCase):
    def test_looks_once_then_stays_quiet(self):
        self.assertEqual(play(Detector(W, H), lambda t: canvas(), 0, 60), [0])

    def test_small_change_is_seen_after_it_settles(self):
        d = Detector(W, H)
        looks = play(d, lambda t: canvas((300, 200, 10, 10, 0)) if t >= 10 else canvas(), 0, 30)
        self.assertEqual(len(looks), 2)
        self.assertTrue(10.8 <= looks[1] <= 12)

    def test_blinking_cursor_is_ignored(self):
        def blink(t):
            return canvas((40, 40, 8, 16, 0)) if int(t / 0.55) % 2 else canvas()
        self.assertEqual(play(Detector(W, H), blink, 0, 120), [0])

    def test_cursor_that_stops_blinking_is_ignored(self):
        def blink(t):
            return canvas((40, 40, 8, 16, 0)) if t > 20 or int(t / 0.55) % 2 else canvas()
        self.assertEqual(play(Detector(W, H), blink, 0, 60), [0])

    def test_change_next_to_blinking_cursor_is_seen(self):
        def both(t):
            marks = [(40, 40, 8, 16, 0)] if int(t / 0.55) % 2 else []
            return canvas(*marks, *([(400, 300, 60, 20, 0)] if t > 20 else []))
        self.assertEqual(len(play(Detector(W, H), both, 0, 60)), 2)

    def test_ticking_clock_is_ignored(self):
        looks = play(Detector(W, H), lambda t: canvas((600, 8, 20, 12, int(t) % 251)), 0, 120)
        self.assertLessEqual(len(looks), 1)

    def test_status_that_goes_back_is_seen_both_times(self):
        d = Detector(W, H)
        looks = play(d, lambda t: canvas((9, 9, 9, 9, 0)) if 20 < t < 40 else canvas(), 0, 60)
        self.assertEqual(len(looks), 3)

    def test_nonstop_motion_is_sampled(self):
        looks = play(Detector(W, H), lambda t: canvas((0, 0, W, H, int(t * 10) % 256)), 0, 100)
        self.assertTrue(4 <= len(looks) <= 6, looks)

    def test_gap_is_respected(self):
        d = Detector(W, H, gap=5)
        looks = play(d, lambda t: canvas((0, 0, 100, 100, int(t / 2) * 9 % 256)), 0, 60)
        self.assertTrue(all(b - a >= 5 for a, b in zip(looks, looks[1:])), looks)

    def test_odd_sizes(self):
        d = Detector(50, 49)
        d.feed(0, canvas(w=50, h=49))
        d.take(0)
        d.feed(1, canvas((49, 48, 1, 1, 0), w=50, h=49))
        self.assertEqual(d.take(1).box, (32, 32, 18, 17))

    def test_descriptions(self):
        self.assertEqual(describe(None, W, H), "no visible change")
        self.assertIn("top right", describe(Change((600, 0, 32, 32), 0.01), W, H))
        self.assertIn("across the box", describe(Change((0, 0, W, H), 1), W, H))
        self.assertIn("middle", describe(Change((300, 220, 32, 32), 0.01), W, H))


class Images(unittest.TestCase):
    def test_png_round_trip(self):
        raw = bytes([10, 20, 30, 0, 40, 50, 60, 0])  # two BGRX pixels
        data = png.encode(raw, 2, 1)
        self.assertEqual(struct.unpack(">II", data[16:24]), (2, 1))
        at = data.index(b"IDAT")
        size = struct.unpack(">I", data[at - 4:at])[0]
        self.assertEqual(zlib.decompress(data[at + 4:at + 4 + size]), bytes([0, 30, 20, 10, 60, 50, 40]))

    def test_crop(self):
        raw = b"".join(bytes([n] * 4) for n in range(12))  # 4 by 3
        self.assertEqual(png.crop(raw, 4, (1, 1, 2, 2)), b"".join(bytes([n] * 4) for n in (5, 6, 9, 10)))


class Permission(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patch = mock.patch.dict(os.environ, XDG_RUNTIME_DIR=self.tmp.name)
        patch.start()
        self.addCleanup(patch.stop)
        runtime.reset_frames()

    def read(self, path):
        return allow.verdict({"tool_name": "Read", "tool_input": {"file_path": path}})

    def run_command(self, command, tool="Bash"):
        return allow.verdict({"tool_name": tool, "tool_input": {"command": command}})

    def test_own_frames_only(self):
        live = runtime.frames()
        self.assertTrue(self.read(live + "/0001.png"))
        self.assertTrue(self.read(live + "/0001-close.png"))
        if os.name == "posix":          # on Windows, links need an administrator
            os.symlink("/etc/passwd", live + "/0002.png")
            self.assertIsNone(self.read(live + "/0002.png"))
        for path in (live + "/../control", live + "/../live/0001.png",
                     "/home/me/live/0001.png", live + "/notes.png", "", live):
            self.assertIsNone(self.read(path), path)

    def test_own_follow_up_commands_only(self):
        s = f'python3 "{allow.SCRIPT}"'
        for good in (f"{s} events", f"{s} events --looks", f"{s} record", f"{s} record --from 11:54:03 --to 11:55",
                     f"{s} settings", f"{s} settings detail high speech default", f"{s} settings model opus", f"{s} brief 'list 5 differences; $x'", f"{s} stop", f"{s} set --mode interval --every 60s",
                     f"{s} set --mode video --sound off", f"{s} usage", f"{s} history", f"{s} history 2", f"{s} settings usage off", f"{s} personas", f"{s} set --persona heckler", f"{s} settings persona editor chat on", f"{s} settings custom 'Talk like a pirate; $x'"):
            self.assertTrue(self.run_command(good), good)
        self.assertTrue(self.run_command(f"{s} events", "Monitor"))
        for bad in (f"{s} start --mode quiet", f"{s} brief 'a' 'b'; id", f"{s} brief 'a'$(id)", f"{s} brief \"$(id)\"",
                    f"{s} brief 'a\nb'", f"{s} settings record week", f"{s} settings record month", f"{s} settings titles on", f"{s} record --from $(id)", f"{s} stop; rm -rf ~", f"{s} stop && id", f"{s} stop\nid",
                    f"{s} set --every $(id)", f"{s} settings speech /tmp/model", f"{s} settings custom 'a' record week", f"{s} set --persona 'a b'", f"{s} usage; id", f"{s} history $(id)", f"{s} set --mode `id`", "python3 evil.py stop",
                    f"X=1 {s} stop", f"{s} stop > ~/.bashrc", f"{s} _serve quiet 1 1",
                    f"{s} set --sound on", f"{s} hearing install english", f"{s} hearing remove", f"{s} _listen"):
            self.assertIsNone(self.run_command(bad), bad)

    def test_bad_input_gives_no_opinion(self):
        for text in ("", "[", "{}", '{"tool_name": "Read"}'):
            with mock.patch("sys.stdin", io.StringIO(text)), mock.patch("sys.stdout", io.StringIO()) as out:
                allow.main()
                self.assertEqual(out.getvalue(), "")


class Explanations(unittest.TestCase):
    def check(self, env, platform="linux"):
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(sys, "platform", platform):
            return cli.cannot_watch()

    def test_reasons(self):
        self.assertIn("cloud session", self.check({"CLAUDE_CODE_REMOTE": "true", "DISPLAY": ":0"}))
        self.assertIn("SSH", self.check({"SSH_CONNECTION": "x"}))
        self.assertIn("XWayland", self.check({"WAYLAND_DISPLAY": "wayland-0"}))
        self.assertIn("Windows", self.check({"WSL_DISTRO_NAME": "Ubuntu"}))
        self.assertIn("macOS", self.check({}, "freebsd14"))
        self.assertIsNone(self.check({"DISPLAY": ":0"}))

    def test_intervals(self):
        self.assertEqual((cli.seconds("30"), cli.seconds("45s"), cli.seconds("2m")), (30, 45, 120))
        for bad in ("1", "2h", "soon", "", "nan"):
            with self.assertRaises(Exception, msg=bad):
                cli.seconds(bad)


class Packaging(unittest.TestCase):
    def test_versions_and_names_agree(self):
        import watcher
        with open(os.path.join(ROOT, ".claude-plugin", "plugin.json")) as f:
            manifest = json.load(f)
        with open(os.path.join(ROOT, ".claude-plugin", "marketplace.json")) as f:
            market = json.load(f)
        self.assertEqual(manifest["version"], watcher.__version__)
        self.assertEqual({manifest["name"], market["name"], market["plugins"][0]["name"]}, {watcher.SLUG})


if __name__ == "__main__":
    unittest.main()
