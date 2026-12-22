"""Video strips and hearing. The last test plays real speech, and needs
PulseAudio, the installed speech engine and SPECTACLES_SPEECH pointing at
test_wavs/0.wav from the English speech model."""

import hashlib
import io
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "scripts"), os.path.join(ROOT, "tests")]

import test_x11  # noqa: E402
from watcher import cli, daemon, film, hearing  # noqa: E402
from watcher.desk import Missing
from watcher.xlib import Canvas as Cairo  # noqa: E402

try:
    CAIRO = Cairo()
except Missing:
    CAIRO = None


def flat(shade, w=640, h=360):
    return bytes([shade, shade, shade, 255]) * (w * h)


@unittest.skipUnless(CAIRO, "needs cairo")
class Strips(unittest.TestCase):
    def reel(self, shades, w=640, h=360):
        reel = film.Reel(CAIRO, w, h)
        for at, shade in enumerate(shades):
            reel.add(at, flat(shade, w, h))
        return reel

    def test_each_scene_once_in_order(self):
        reel = self.reel([10] * 5 + [120] * 5 + [240] * 5)
        times, raw, w, h = reel.cut(flat(240))
        self.assertEqual(len(times), 3)
        self.assertEqual(times, sorted(times))
        self.assertEqual(len(raw), w * h * 4)
        shades = [raw[(h // 2 * w + w * (2 * i + 1) // 6) * 4] for i in range(3)]
        self.assertEqual([round(s / 10) for s in shades], [1, 12, 24])

    def test_still_scene_gives_one_full_picture(self):
        times, raw, w, h = self.reel([80] * 9).cut(flat(80))
        self.assertEqual((len(times), w, h), (1, 640, 360))

    def test_never_more_than_six(self):
        times, _, w, _ = self.reel(range(0, 250, 10)).cut(flat(240))
        self.assertEqual(len(times), film.MOST)
        self.assertLessEqual(w, film.WIDE)

    def test_paused_video_is_not_news(self):
        reel = self.reel([80] * 3)
        reel.cut(flat(80))
        reel.add(9, flat(80))
        self.assertFalse(reel.moved())
        reel.add(10, flat(200))
        self.assertTrue(reel.moved())

    def test_long_wait_keeps_the_span_and_bounds_memory(self):
        reel = self.reel([i % 250 for i in range(200)], 64, 36)
        self.assertLessEqual(len(reel.shots), film.KEPT)
        self.assertLess(reel.shots[0][0], 20)

    def test_odd_shapes(self):
        for w, h in ((49, 900), (3000, 48), (1, 1), (333, 777)):
            for shades in ([5, 200], [5, 100, 200], [9]):
                times, raw, sw, sh = self.reel(shades, w, h).cut(flat(shades[-1], w, h))
                self.assertEqual(len(raw), sw * sh * 4)
                self.assertLessEqual(sw, film.WIDE)


class Installer(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def test_wrong_file_is_refused(self):
        with mock.patch("urllib.request.urlopen", return_value=io.BytesIO(b"other")):
            with self.assertRaisesRegex(hearing.HearingError, "not the file"):
                hearing._fetch("https://x/y", hashlib.sha256(b"right").hexdigest(), self.tmp + "/f")

    def test_unpack_takes_named_files_only(self):
        archive = self.tmp + "/a"
        with tarfile.open(archive, "w:bz2") as tar:
            for name in ("m/../../evil", "/m/tokens.txt", "m/deep/tokens.txt", "m/extra", "m/tokens.txt"):
                info = tarfile.TarInfo(name)
                info.size = len(name)
                tar.addfile(info, io.BytesIO(name.encode()))
        hearing._unpack(archive, ["tokens.txt"], self.tmp + "/out")
        self.assertEqual(os.listdir(self.tmp + "/out"), ["tokens.txt"])
        with open(self.tmp + "/out/tokens.txt") as f:
            self.assertEqual(f.read(), "m/tokens.txt")
        with self.assertRaisesRegex(hearing.HearingError, "missing"):
            hearing._unpack(archive, ["gone"], self.tmp + "/out2")

    def test_sound_without_the_engine_starts_nothing(self):
        with mock.patch.dict(os.environ, {"XDG_DATA_HOME": self.tmp, "DISPLAY": ":0", "CLAUDE_CODE_REMOTE": ""}), \
                mock.patch("subprocess.Popen") as popen, mock.patch("sys.stdout", io.StringIO()) as out:
            self.assertEqual(cli.main(["set", "--sound", "on"]), 0)
            self.assertIn("SOUND NEEDS SETUP", cli.about_hearing(True))
            self.assertIn("never been offered", cli.about_hearing(False))
            self.assertIn("knows about it", cli.about_hearing(False))
        self.assertEqual(out.getvalue().count("NEEDS SETUP"), 1)
        popen.assert_not_called()


class Telling(unittest.TestCase):
    def test_long_speech_arrives_in_short_lines(self):
        watcher = daemon.Watcher("video", 15, True)
        watcher.heard = [(i, "word " * 20, False, "A", None, []) for i in range(20)]
        watcher.noises = [(0, "music"), (5, "laughter")]
        said = watcher._heard_lines(0)
        self.assertEqual(said[-1], "sounds: music from 00:00, laughter from 00:05")
        self.assertTrue(all(len(line) < 500 for line in said))
        self.assertEqual(sum(line.count("\u201c") for line in said), 20)
        self.assertFalse(watcher.heard or watcher.noises)


@unittest.skipUnless(shutil.which("Xvfb") and shutil.which("xdotool") and shutil.which("xsetroot"),
                     "needs Xvfb, xdotool and xsetroot")
class VideoDesktop(test_x11.Harness):
    def paint(self, color):
        subprocess.run(["xsetroot", "-solid", color], env=self.env, check=True)

    def open_latest(self, text):
        """Do what the hook does when Claude opens a picture."""
        path = re.findall(r"Read (\S+)", text)[-1]
        return subprocess.run([sys.executable, os.path.join(ROOT, "hooks", "allow.py")], env=self.env, text=True,
                              input='{"tool_name":"Read","tool_input":{"file_path":"%s"}}' % path,
                              stdout=subprocess.PIPE).stdout

    def test_strip_and_folding_tab(self):
        self.assertIn("every 5s", self.start(("key", "ctrl+a"), args=("--mode", "video", "--every", "5")))
        _, text = self.listen("--looks")
        self.wait(lambda: "look 1" in text())
        self.assertIn('"allow"', self.open_latest(text()))
        for color in ("#ff0000", "#00ff00", "#0000ff"):
            self.paint(color)
            time.sleep(1.3)
        self.assertTrue(self.wait(lambda: "look 2" in text()))
        line = text().splitlines()[-1]
        w, h, rows = test_x11.pixels(re.search(r"Read (\S+)", line).group(1))
        self.assertLessEqual(w, film.WIDE)
        # Shrinking can round a full channel down to 254.
        rows = [row.replace(b"\xfe", b"\xff") for row in rows]
        seen = {rows[h // 4][x * 3:x * 3 + 3] for x in range(w)} | {rows[h * 3 // 4][x * 3:x * 3 + 3] for x in range(w)}
        self.assertTrue({b"\xff\0\0", b"\0\xff\0", b"\0\0\xff"} <= seen, seen)
        # The tab has folded, and the pointer brings it back.
        ours = subprocess.run(["xdotool", "search", "--name", "Spectacles"], env=self.env, text=True,
                              capture_output=True).stdout.split()

        def widths():
            return {int(w) for win in ours for w in re.findall(r"Geometry: (\d+)x", subprocess.run(
                ["xdotool", "getwindowgeometry", win], env=self.env, text=True, capture_output=True).stdout)}
        self.assertTrue(self.wait(lambda: 38 in widths()), (widths(), self.watch("status"), subprocess.run(
            ["xdotool", "getmouselocation"], env=self.env, text=True, capture_output=True).stdout))
        self.xdo("mousemove", 1270, 10)
        self.assertTrue(self.wait(lambda: 444 in widths()), widths())
        self.xdo("mousemove", 1280 - 30, 15, "click", 1)
        self.assertTrue(self.wait(lambda: "ended: stopped by the user" in text()))

    @unittest.skipUnless(os.environ.get("SPECTACLES_SPEECH") and shutil.which("pulseaudio"),
                         "needs PulseAudio and SPECTACLES_SPEECH")
    def test_hears_speech_and_goes_deaf_when_paused(self):
        self.env["HOME"] = self.tmp.name
        self.env["XDG_DATA_HOME"] = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
        sound = subprocess.Popen(["pulseaudio", "-n", "--daemonize=no", "--exit-idle-time=-1", "-L",
                                  "module-null-sink sink_name=spk", "-L", "module-native-protocol-unix"],
                                 env=self.env, stderr=subprocess.DEVNULL)
        self.addCleanup(sound.wait)
        self.addCleanup(sound.terminate)
        self.drag(200, 200, 700, 500, args=("--mode", "video", "--every", "5", "--sound"))

        def ears_open():
            out = subprocess.run(["pactl", "list", "short", "source-outputs"], env=self.env, text=True,
                                 capture_output=True).stdout
            return bool(out.strip())
        self.assertTrue(self.wait(lambda: "loading" not in self.watch("status"), 30))
        self.assertFalse(ears_open(), "listening before Claude was")
        _, text = self.listen("--looks")
        self.assertTrue(self.wait(ears_open, 20))
        self.assertTrue(self.wait(lambda: "Read " in text()))
        self.open_latest(text())
        subprocess.run(["paplay", os.environ["SPECTACLES_SPEECH"]], env=self.env, check=True)
        self.assertTrue(self.wait(lambda: "heard:" in text(), 15), text())
        self.assertIn("nightfall", text())      # the engine's own sample recording
        self.watch("pause")
        self.assertTrue(self.wait(lambda: not ears_open(), 3))
        time.sleep(1)
        self.assertFalse(ears_open())
        self.watch("resume")
        self.assertTrue(self.wait(ears_open, 2), "the model was not kept")
        self.assertNotIn("loading", self.watch("status"))
        self.watch("set", "--sound", "off")
        self.assertTrue(self.wait(lambda: not ears_open(), 3))
        self.assertNotIn("with sound", self.watch("status"))
        self.watch("set", "--sound", "on")
        self.assertTrue(self.wait(ears_open, 20))
        sound.terminate()
        self.assertTrue(self.wait(lambda: "hearing stopped" in text()))
        self.assertTrue(self.watch("status").startswith("live"))

    @unittest.skipUnless(os.environ.get("SPECTACLES_SPEECH") and shutil.which("pulseaudio") and hearing.can_tell_voices(),
                         "needs PulseAudio, the speech engine and its voices add-on, and SPECTACLES_SPEECH")
    def test_add_on_counts_at_once_and_stop_keeps_the_last_words(self):
        self.env["HOME"] = self.tmp.name
        have = hearing.folder()
        mine = os.path.join(self.tmp.name, "data", "spectacles", "hearing")
        os.makedirs(mine)
        for name in os.listdir(have):
            if name != "speakers":
                os.symlink(os.path.realpath(os.path.join(have, name)), os.path.join(mine, name))
        self.env["XDG_DATA_HOME"] = os.path.join(self.tmp.name, "data")
        sound = subprocess.Popen(["pulseaudio", "-n", "--daemonize=no", "--exit-idle-time=-1", "-L",
                                  "module-null-sink sink_name=spk", "-L", "module-native-protocol-unix"],
                                 env=self.env, stderr=subprocess.DEVNULL)
        self.addCleanup(sound.wait)
        self.addCleanup(sound.terminate)
        time.sleep(1)
        play = ["paplay", os.environ["SPECTACLES_SPEECH"]]
        self.watch("settings", "voices", "on")
        self.drag(200, 200, 900, 600, args=["--mode", "video", "--sound"])
        self.listen("--looks")
        time.sleep(8)
        subprocess.run(play, env=self.env, check=True)
        self.assertTrue(self.wait(lambda: "heard: " in self.watch("record"), 15))
        os.symlink(os.path.realpath(os.path.join(have, "speakers")), os.path.join(mine, "speakers"))
        self.watch("hearing", "install")
        time.sleep(9)
        player = subprocess.Popen(play, env=self.env)
        time.sleep(4.5)                         # in the middle of the sentence
        self.watch("stop")
        player.wait()
        out = self.watch("record")
        self.assertRegex(out, "heard voice A: ", out)
        self.assertLess(out.index("heard voice A: "), out.index("--- stopped"))

if __name__ == "__main__":
    unittest.main()
