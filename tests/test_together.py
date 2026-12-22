"""The parts that make watching seamless: the helper's tool, finding and following
the video, loops, captions, questions typed on the frame, and fresh context."""

import base64
import json
import os
import random
import re
import shutil
import subprocess
import sys
import threading
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "scripts"), os.path.join(ROOT, "tests")]

import test_x11  # noqa: E402
from watcher import daemon, film, hearing, snap  # noqa: E402
from watcher.repeats import Memory  # noqa: E402

W, H = 1280, 720


def page(back, box, k, person=None):
    """A screen with a player in it. k is the moment."""
    raw = bytearray(bytes([back, back, back, 255]) * (W * H))
    x, y, w, h = box
    for row in range(h):
        if person is not None:
            line = bytearray(bytes([person, person, person, 255]) * w)
            if row > h // 5:
                half = round(w / 9 * (1 - ((row - h * 0.6) / (h * 0.41)) ** 2) ** 0.5)     # rounded, as people are
                a = w // 2 + k * 9 - half
                line[a * 4:(a + 2 * half) * 4] = bytes([(row * 3 + k * 50) % 200] * 4) * (2 * half)
        else:
            line = bytes(v for c in range(w) for v in [40 + (c * 3 + row + k * 40) % 180] * 4)
        at = ((y + row) * W + x) * 4
        raw[at:at + w * 4] = line
    return bytes(raw)


class FindingTheVideo(unittest.TestCase):
    def find(self, *args, whole=False, **kw):
        return snap.find([page(*args, k, **kw) for k in range(4)], W, H, whole)

    def test_player_on_a_page(self):
        for back in (249, 15):
            for box in ((60, 90, 800, 450), (450, 40, 360, 640)):
                self.assertEqual(self.find(back, box), box)

    def test_player_that_only_moves_in_the_middle(self):
        self.assertEqual(self.find(249, (60, 90, 800, 450), person=120), (60, 90, 800, 450))

    def test_no_guess_without_clear_edges(self):
        self.assertIsNone(self.find(249, (60, 90, 800, 450), person=249))
        self.assertIsNone(snap.find([page(249, (60, 90, 800, 450), 0)] * 4, W, H))

    def test_full_screen(self):
        self.assertEqual(self.find(0, (0, 0, W, H), whole=True), (0, 0, W, H))
        self.assertIsNone(self.find(0, (0, 0, W, H)))

    def test_still_there(self):
        box = (60, 90, 800, 450)
        self.assertTrue(snap.still_there(page(249, box, 9), W, H, box))
        self.assertFalse(snap.still_there(page(249, (300, 200, 500, 300), 9), W, H, box))


def shot(seed):
    rnd = random.Random(seed)
    return bytes(rnd.randrange(256) for _ in range(film.SMALL[0] * film.SMALL[1] * 3))


class Loops(unittest.TestCase):
    def play(self, memory, start, scenes):
        out = []
        for i, scene in enumerate(scenes):
            for tick in range(5):
                at = start + i * 2 + tick * 0.4
                memory.see(at, shot(scene))
                if tick == 2:
                    out.append((at, shot(scene)))
        return out

    def test_second_pass_is_a_repeat(self):
        memory = Memory()
        self.assertFalse(memory.looped(self.play(memory, 0, "abcdefgh")))
        self.assertTrue(memory.looped(self.play(memory, 16.3, "abcd")))

    def test_new_or_shuffled_scenes_are_not(self):
        memory = Memory()
        self.play(memory, 0, "abcdefgh")
        self.assertFalse(memory.looped(self.play(memory, 20, "ijkl")))
        self.assertFalse(memory.looped(self.play(memory, 40, "gbxa")))

    def test_talking_head_is_not_a_loop(self):
        memory = Memory()
        self.assertFalse(memory.looped(self.play(memory, 0, "aaaaaaaa")))
        self.assertFalse(memory.looped(self.play(memory, 20, "abababab")))

    def test_loop_shorter_than_a_strip(self):
        memory = Memory()
        self.assertFalse(memory.looped(self.play(memory, 0, "abcdabcd")[:6]))
        self.assertTrue(memory.looped(self.play(memory, 16, "abcdabcd")[:6]))

    def test_repeated_lines(self):
        memory = Memory()
        self.assertFalse(memory.heard_before(0, "The most significant change is the spoke wheels."))
        self.assertTrue(memory.heard_before(30, "The most significant changes is the spoke wheels"))
        self.assertFalse(memory.heard_before(40, "It also gets adjustable clutch and brake levers"))
        self.assertFalse(memory.heard_before(50, "Yes"))
        self.assertFalse(memory.heard_before(60, "Yes"))
        memory.forget()
        self.assertFalse(memory.heard_before(70, "The most significant change is the spoke wheels."))


class Motion(unittest.TestCase):
    def test_film_is_noticed_and_let_go(self):
        watcher = daemon.Watcher("quiet", 30)
        watcher.detector, watcher.reel = mock.Mock(share=0.5), mock.Mock()
        for i in range(30):
            watcher._notice_motion(i * 0.4)
        self.assertTrue(watcher.rolling)
        watcher.detector.share = 0.0
        for i in range(30, 60):
            watcher._notice_motion(i * 0.4)
        self.assertTrue(watcher.rolling, "a quiet scene ended the film")
        for i in range(60, 100):
            watcher._notice_motion(i * 0.4)
        self.assertFalse(watcher.rolling)

    def test_typing_is_not_film(self):
        watcher = daemon.Watcher("quiet", 30)
        watcher.reel = mock.Mock()
        for i in range(60):
            watcher.detector = mock.Mock(share=0.02 if i % 3 else 0.6)
            watcher._notice_motion(i * 0.4)
        self.assertFalse(watcher.rolling)


class Tool:
    """Talks to the tool server the way Claude Code does."""

    def __init__(self, env):
        self.process = subprocess.Popen(test_x11.WATCH + ["_tools"], env=env, stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, text=True)
        self.number = 0
        self.ask("initialize", protocolVersion="2025-06-18", capabilities={}, clientInfo={})

    def send(self, method, **params):
        self.number += 1
        self.process.stdin.write(json.dumps(
            {"jsonrpc": "2.0", "id": self.number, "method": method, "params": params}) + "\n")
        self.process.stdin.flush()

    def answer(self):
        return json.loads(self.process.stdout.readline())["result"]

    def ask(self, method, **params):
        self.send(method, **params)
        return self.answer()

    def next(self, remark=None):
        self.send("tools/call", name="next", arguments={"remark": remark} if remark else {})

    def got(self):
        """(text, pictures) of the answer to next."""
        content = self.answer()["content"]
        return ("\n".join(c["text"] for c in content if c["type"] == "text"),
                [base64.b64decode(c["data"]) for c in content if c["type"] == "image"])

    def close(self):
        self.process.kill()
        self.process.wait()
        self.process.stdin.close()
        self.process.stdout.close()


@unittest.skipUnless(shutil.which("Xvfb") and shutil.which("xdotool") and shutil.which("xsetroot"),
                     "needs Xvfb, xdotool and xsetroot")
class Together(test_x11.Harness):
    def paint(self, color):
        subprocess.run(["xsetroot", "-solid", color], env=self.env, check=True)

    def begin(self, *args):
        self.drag(200, 200, 900, 600, args=args)
        _, text = self.listen()
        tool = Tool(self.env)
        self.addCleanup(tool.close)
        return tool, text

    def hook(self, name, **call):
        return subprocess.run([sys.executable, os.path.join(ROOT, "hooks", name)], env=self.env, text=True,
                              input=json.dumps(call), capture_output=True).stdout

    def test_helper_sees_and_speaks(self):
        tool, text = self.begin()
        self.assertEqual([t["name"] for t in tool.ask("tools/list")["tools"]], ["next"])
        time.sleep(1)
        self.assertFalse(os.listdir(self.live), "captured before anyone was watching")
        self.assertTrue(self.watch("status").startswith("waiting"))
        tool.next()
        words, pictures = tool.got()
        self.assertIn("first look", words)
        self.assertEqual(pictures[0][:4], b"\x89PNG")
        tool.next("The build failed: exit code 2.")
        self.assertTrue(self.wait(lambda: "remark (" in text()))
        self.assertIn("The build failed: exit code 2.", text())
        self.assertNotIn("look 1", text())
        self.watch("brief", "count the red things")
        self.assertIn("from the user: count the red things", tool.got()[0])
        tool.next()
        self.watch("stop")
        self.assertIn("Watching has ended", tool.got()[0])
        tool.next()
        self.assertIn("Watching has ended", tool.got()[0])

    def test_typed_question_and_answer_on_the_frame(self):
        tool, text = self.begin()
        tool.next()
        tool.got()
        tool.next()
        self.hook("allow.py", tool_name="Monitor", session_id="mine",
                  tool_input={"command": f"python3 {ROOT}/scripts/watch.py events"})
        self.xdo("mousemove", 200 - 6 + 444 - 4 - 48 - 4 - 66 - 4 - 24, 200 - 6 - 15, "click", 1)
        time.sleep(0.4)
        self.xdo("type", "--delay", "40", "what's this é?")
        self.xdo("key", "Return")
        self.assertTrue(self.wait(lambda: "asked on the frame" in text()), text())
        self.assertIn("what's this é?", text())
        self.assertTrue(os.path.exists(re.search(r"right now: (\S+)", text()).group(1)))
        self.assertTrue(self.wait(lambda: self.count_windows() == 6))     # four strips, the tab and the caption
        self.hook("keep_up.py", hook_event_name="Stop", session_id="mine", last_assistant_message="A **blank** wall.")
        self.assertEqual(self.count_windows(), 6)     # the caption stays up, now with the answer

    def count_windows(self):
        return len(subprocess.run(["xdotool", "search", "--onlyvisible", "--name", "Spectacles"], env=self.env,
                                  text=True, capture_output=True).stdout.split())

    def test_context_only_for_the_watching_session(self):
        tool, _ = self.begin()
        self.hook("allow.py", tool_name="Monitor", session_id="mine",
                  tool_input={"command": f"python3 {ROOT}/scripts/watch.py events"})
        tool.next()
        tool.got()
        tool.next()
        ask = dict(hook_event_name="UserPromptSubmit", prompt="what is this?")
        path = re.search(r"right now: (\S+)", self.hook("keep_up.py", session_id="mine", **ask)).group(1)
        self.assertIn('"allow"', self.hook("allow.py", tool_name="Read", tool_input={"file_path": path}))
        self.assertEqual(self.hook("keep_up.py", session_id="other", **ask), "")
        self.assertEqual(self.hook("keep_up.py", session_id="mine", hook_event_name="UserPromptSubmit",
                                   prompt="<task-notification>done"), "")
        self.watch("pause")
        self.assertNotIn("right now:", self.hook("keep_up.py", session_id="mine", **ask))

    def test_motion_becomes_film_and_a_loop_goes_quiet(self):
        tool, _ = self.begin()
        tool.next()
        tool.got()
        colors = ["#ff0000", "#00ff00", "#0000ff", "#ffff00", "#ff00ff", "#00ffff", "#ffffff", "#804000",
                  "#008040", "#400080", "#c0c0c0", "#303030"]
        tool.next()
        stop = time.monotonic() + 46

        def play():
            while time.monotonic() < stop:
                for color in colors:
                    self.paint(color)
                    time.sleep(0.6)
        player = threading.Thread(target=play)
        player.start()
        said = []
        reader = threading.Thread(target=lambda: self.read_all(tool, said), daemon=True)
        reader.start()
        player.join()
        self.watch("stop")
        reader.join(5)
        self.assertTrue(any(" stills in reading order" in s for s in said), said)
        self.assertTrue(any("has looped" in s for s in said), said)
        self.assertLessEqual(sum("has looped" in s for s in said), 2)

    @staticmethod
    def read_all(tool, said):
        while True:
            words, _ = tool.got()
            said.append(words)
            if "ended" in words:
                return
            tool.next()

    def test_record_settings_and_the_end_of_the_session(self):
        folder = self.env["XDG_CACHE_HOME"] + "/spectacles/record"
        tool, _ = self.begin()
        self.hook("allow.py", tool_name="Monitor", session_id="mine",
                  tool_input={"command": f"python3 {ROOT}/scripts/watch.py events"})
        tool.next()
        self.assertIn("note: Sound is off.", tool.got()[0])
        tool.next("A plain wall.")
        time.sleep(0.5)
        out = self.watch("record")
        self.assertIn("Claude said: A plain wall.", out)
        self.assertTrue(os.path.exists(re.search(r"(\S+\.png)", out).group(1)))
        self.watch("settings", "record", "off")
        self.assertFalse(os.path.exists(folder))
        self.watch("brief", "look again")
        tool.got()
        self.assertFalse(os.path.exists(folder), "kept a record after it was turned off")
        self.watch("settings", "record", "session")
        tool.next("Still a wall.")
        self.assertTrue(self.wait(lambda: "Still a wall." in self.watch("record")))
        self.hook("keep_up.py", hook_event_name="SessionEnd", session_id="other", reason="clear")
        self.assertTrue(os.path.exists(folder))
        self.hook("keep_up.py", hook_event_name="SessionEnd", session_id="mine", reason="prompt_input_exit")
        self.assertTrue(self.wait(lambda: not self.watch("status").startswith("live")))
        time.sleep(0.5)
        self.assertFalse(os.path.exists(folder), "the record outlived the session")

    def test_missing_helper_is_reported(self):
        tool, text = self.begin()
        tool.next()
        tool.got()
        tool.next()
        time.sleep(0.5)
        tool.close()
        self.assertTrue(self.wait(lambda: "helper missing" in text(), 6))
        self.assertTrue(self.watch("status").startswith("waiting"))

    def test_stopping_mid_download_leaves_nothing(self):
        self.env["XDG_DATA_HOME"] = self.tmp.name
        import socket
        stuck = socket.create_server(("127.0.0.1", 0))      # answers nothing
        self.addCleanup(stuck.close)
        self.env["HTTPS_PROXY"] = self.env["https_proxy"] = f"http://127.0.0.1:{stuck.getsockname()[1]}"
        _, text = self.begin()
        self.watch("hearing", "install")
        folder = os.path.join(self.tmp.name, "spectacles", "hearing")
        self.assertTrue(self.wait(lambda: os.path.isdir(folder) and os.listdir(folder)))
        self.watch("stop")
        self.assertTrue(self.wait(lambda: "download was cut short" in text()), text())
        self.assertEqual(os.listdir(folder), [])

    def test_background_download_reports_failure(self):
        self.env["XDG_DATA_HOME"] = self.tmp.name
        self.env["HTTPS_PROXY"] = self.env["https_proxy"] = "http://127.0.0.1:9"
        tool, text = self.begin()
        self.assertIn("in the background", self.watch("hearing", "install"))
        self.assertTrue(self.wait(lambda: "hearing setup failed" in text()), text())
        self.assertFalse(hearing.ready() and self.watch("status").count("with sound"))


@unittest.skipUnless(all(shutil.which(p) for p in ("Xvfb", "xdotool", "openbox", "wmctrl", "ffplay", "xsetroot")),
                     "needs Xvfb, xdotool, openbox, wmctrl, ffplay and xsetroot")
class Following(test_x11.Harness):
    def setUp(self):
        super().setUp()
        wm = subprocess.Popen(["openbox"], env=self.env, stderr=subprocess.DEVNULL)
        self.addCleanup(wm.wait)
        self.addCleanup(wm.terminate)
        subprocess.run(["xsetroot", "-solid", "#808080"], env=self.env, check=True)
        self.film = subprocess.Popen(
            ["ffplay", "-an", "-loglevel", "quiet", "-window_title", "film", "-left", "150", "-top", "120",
             "-f", "lavfi", "testsrc2=size=480x270:rate=15"], env=self.env)
        self.addCleanup(self.film.wait)
        self.addCleanup(self.film.kill)
        self.wait(lambda: "film" in self.wm("-l"))
        time.sleep(1)

    def wm(self, *args):
        return subprocess.run(["wmctrl", *args], env=self.env, text=True, capture_output=True).stdout

    def test_finds_the_video_again_when_the_page_scrolls(self):
        self.film.kill()
        page = ("color=0xfafafa:size=900x600:rate=15[page];testsrc2=size=480x270:rate=15[video];"
                "[page][video]overlay=x=120:y='if(lt(t,14),200,90)'")
        player = subprocess.Popen(["ffplay", "-an", "-loglevel", "quiet", "-window_title", "page", "-left", "100",
                                   "-top", "80", "-f", "lavfi", page], env=self.env)
        self.addCleanup(player.wait)
        self.addCleanup(player.kill)
        self.wait(lambda: "page" in self.wm("-l"))
        time.sleep(1)
        origin = subprocess.run(["xdotool", "search", "--name", "^page$", "getwindowgeometry"], env=self.env,
                                text=True, capture_output=True).stdout
        x, y = map(int, re.search(r"Position: (-?\d+),(-?\d+)", origin).groups())
        self.assertIn("480x270 box", self.start(("mousemove", x + 300, y + 330), ("click", 1)))
        self.listen("--looks")
        end = time.monotonic() + 24
        first, tops = None, set()
        while time.monotonic() < end:
            time.sleep(1)
            self.assertIn("480x270", self.watch("status"), "the box changed size by itself")
            tape = [w for w in self.frame_windows() if w[2] == 480 + 12 and w[3] == 6]
            tops.add(min(w[1] for w in tape) + 6 if tape else None)
            first = first or min(t for t in tops if t)
        self.assertEqual(tops - {None}, {first, first - 110})

    def frame_windows(self):
        """(x, y, w, h) of every window of ours."""
        ids = subprocess.run(["xdotool", "search", "--onlyvisible", "--name", "Spectacles"], env=self.env,
                             text=True, capture_output=True).stdout.split()
        out = []
        for win in ids:
            shape = subprocess.run(["xdotool", "getwindowgeometry", "--shell", win], env=self.env, text=True,
                                   capture_output=True).stdout
            found = dict(line.split("=") for line in shape.split() if "=" in line)
            if "WIDTH" in found:
                out.append(tuple(int(found[k]) for k in ("X", "Y", "WIDTH", "HEIGHT")))
        return out

    def snapshot(self):
        out = self.watch("look")
        found = re.search(r"right now: (\S+)", out)
        return test_x11.pixels(found.group(1)) if found else None

    def test_one_click_picks_the_video_and_sticks_to_it(self):
        out = self.start(("mousemove", 400, 260), ("click", 1))
        self.assertIn("follows the", out)
        self.assertRegex(out, r"4[78]\dx2[67]\d")
        _, text = self.listen("--looks")
        self.assertTrue(self.wait(lambda: self.watch("status").startswith("live")))
        time.sleep(1)
        w, h, rows = self.snapshot()
        gray = b"\x80\x80\x80"
        self.assertNotEqual(rows[h // 2][:3], gray)
        self.wm("-r", "film", "-e", "0,500,350,-1,-1")
        time.sleep(1.5)
        w2, h2, rows = self.snapshot()
        self.assertEqual((w, h), (w2, h2))
        for x, y in ((3, 3), (w - 4, h - 4), (w // 2, 3), (3, h // 2)):
            self.assertNotEqual(rows[y][x * 3:x * 3 + 3], gray, "the box did not follow the window")
        # Something on top of it: nothing may be seen.
        cover = subprocess.Popen(["ffplay", "-an", "-loglevel", "quiet", "-window_title", "cover", "-left", "450",
                                  "-top", "300", "-f", "lavfi", "color=red:size=700x450"], env=self.env)
        self.addCleanup(cover.wait)
        self.addCleanup(cover.kill)
        self.assertTrue(self.wait(lambda: self.watch("status").startswith("away")), self.watch("status"))
        self.assertIsNone(self.snapshot())
        cover.kill()
        self.assertTrue(self.wait(lambda: self.watch("status").startswith("live")))
        self.film.kill()
        self.assertTrue(self.wait(lambda: "the window was closed" in text()))

    def test_a_new_title_means_a_new_video(self):
        self.start(("mousemove", 400, 260), ("click", 1))
        self.listen()
        tool = Tool(self.env)
        self.addCleanup(tool.close)
        said = []
        reader = threading.Thread(target=Together.read_all, args=(tool, said), daemon=True)
        tool.next()
        reader.start()
        self.assertTrue(self.wait(lambda: "window title: \u201cfilm\u201d" in "\n".join(said), 20), said)
        self.wm("-r", "film", "-N", "(9+) \u25b6 The Second Film")
        self.assertTrue(self.wait(lambda: "another video: \u201cThe Second Film\u201d" in "\n".join(said), 25), said)
        self.assertIn("window title: The Second Film", self.watch("record"))
        self.assertNotIn("Third", self.watch("settings", "titles", "off"))
        self.wm("-r", "film", "-N", "Third")
        time.sleep(3)
        self.assertNotIn("Third", self.watch("record"))
        self.watch("stop")
        reader.join(5)


if __name__ == "__main__":
    unittest.main()
